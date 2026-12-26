"""Commutes between workers and jobs, by road. The only way to route a worker's home.

Used by the recommendations for workers (ranking.py), if ``ROAD_MATCHING_ENABLED``. Callers name a user, jobs
and workers; the locations are read here and never accepted from outside. Every
commute needs the worker's current permission (profiles/commute_consent.py).

The permission, the owner, the locations and the way of travelling are checked three
times: before the lookup, in the transaction that allows a request to be sent, and
in the transaction that accepts the result, also one from the cache. A request that
was sent cannot be called back; its result is then thrown away.

For an employer the home is rounded much more, before anything is looked up. These
results are for internal use only. A rounded home is not anonymous, and several
distances together can still tell roughly where somebody lives. What employers may
see has to be decided and tested when this is built into matching.
"""

import logging
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from enum import StrEnum

from django.conf import settings
from django.db import Error, connection, transaction
from django.db.models import F, Q

from accounts.models import User
from jobs.models import JobPost
from profiles.commute_consent import POLICY_VERSION
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile

from . import route_service
from .geoapify_routing import Coordinates, RouteStatus, TravelMode
from .models import CommuteUse, EmployerCommuteLabel, RoutingRevision

logger = logging.getLogger(__name__)

Context = CommuteUse.Context

# Degrees. 0.001 is about 100 metres and 0.01 about 1 kilometre in Nepal. The place
# of a job is not private; it is rounded so that more lookups share a result.
HOME_GRID = {Context.WORKER: Decimal("0.001"), Context.EMPLOYER: Decimal("0.01")}
JOB_GRID = Decimal("0.001")


class CommuteStatus(StrEnum):
    """Why there is no commute, besides the reasons in ``RouteStatus``."""

    # An unknown, closed or foreign job, or an unknown worker. Not told apart.
    NOT_ALLOWED = "not_allowed"
    NO_CONSENT = "no_consent"
    NO_LOCATION = "no_location"
    MODE_UNSPECIFIED = "mode_unspecified"
    MODE_UNSUPPORTED = "mode_unsupported"
    CHANGED = "changed"  # during the lookup; asking again may work


@dataclass(frozen=True, slots=True)
class _Basis:
    """Everything that a commute depends on. Equal only if nothing has changed.

    ``home`` and ``workplace`` are rounded, so they do not show every change. ``places``
    does: a keyed fingerprint of both exact places, only for this worker and job.
    """

    context: Context
    user_id: int
    worker_id: int
    job_id: int
    consent_id: int
    worker_revision: int
    job_revision: int
    mode: TravelMode
    home: Coordinates
    workplace: Coordinates
    places: str

    @property
    def fingerprint(self):
        return route_service._fingerprint("basis", self.places, *map(str, (
            self.context.value, self.user_id, self.consent_id, self.worker_revision, self.job_revision,
            self.mode.value, self.key,
        )))

    @property
    def key(self):
        pair = route_service._rounded(self.home), route_service._rounded(self.workplace)
        return route_service._pair_key(pair, self.mode, self.context.value)


@dataclass(frozen=True, slots=True)
class Commute:
    """From the home of a worker to a job. Numbers are given only with status ``OK``.

    ``NO_ROUTE`` is an answer too. With any other status nothing is known, and that
    must never count against the worker.
    """

    worker_id: int
    job_id: int
    status: RouteStatus | CommuteStatus
    distance_metres: float | None = None
    duration_seconds: float | None = None
    snapped_metres: float | None = None  # as in RouteResult
    from_cache: bool = False
    basis: _Basis | None = field(default=None, repr=False)


def worker_commutes(user, job_ids, *, transport=None):
    """The commutes of this worker to active jobs, in the given order."""

    worker_id = WorkerProfile.objects.filter(user_id=user.pk).values_list("pk", flat=True).first()
    return _commutes(Context.WORKER, user, [(worker_id, job_id) for job_id in job_ids], transport)


def employer_commutes(user, job_id, worker_ids, *, transport=None):
    """The commutes of these workers to an active job of this verified employer.

    The caller must pass only workers whom this employer may see for the job anyway.
    Homes are rounded to about 1 km. Workers who travel in different ways need one
    request for each way, so at most four, each within the usual limits.
    """

    return _commutes(Context.EMPLOYER, user, [(worker_id, job_id) for worker_id in worker_ids], transport)


def is_current(commute):
    """Whether a commute may still be used. Ask again before showing a kept one."""

    if commute.basis is None:
        return False
    basis = commute.basis
    pair = basis.worker_id, basis.job_id
    return _bases(basis.context, basis.user_id, [pair])[pair] == basis


def recheck(commutes):
    """Why each of these commutes of one user may no longer be used, ``None`` if it may.

    For several commutes at once, just before they are shown.
    """

    if not commutes:
        return []
    basis = commutes[0].basis
    pairs = [(commute.worker_id, commute.job_id) for commute in commutes]
    try:
        current = _bases(basis.context, basis.user_id, pairs)
    except Error as error:
        logger.warning("Commutes could not be checked: %s", type(error).__name__)
        return [RouteStatus.UNAVAILABLE] * len(commutes)
    return [
        None if current[pair] == commute.basis
        else CommuteStatus.CHANGED if isinstance(current[pair], _Basis) else current[pair]
        for pair, commute in zip(pairs, commutes)
    ]


def invalidate(*, worker_id=None, job_id=None):
    """End all stored commutes of a worker or a job, and count a new revision.

    Part of the transaction that makes the change. Measurements that nobody else uses
    are deleted after it; without that, they expire like all others.
    """

    subject = {"worker_id": worker_id} if job_id is None else {"job_id": job_id}
    with transaction.atomic():
        RoutingRevision.objects.get_or_create(**subject)
        RoutingRevision.objects.filter(**subject).update(revision=F("revision") + 1)
        _end_uses(subject)


def forget(instance):
    """End all stored commutes of a worker or a job that is being deleted.

    Without a new revision: Django has already chosen the rows that it will delete.
    """

    with transaction.atomic():
        # Until the deletion is complete, no new commute can be stored.
        list(type(instance)._base_manager.select_for_update().filter(pk=instance.pk).values_list("pk"))
        if isinstance(instance, WorkerProfile):
            EmployerCommuteLabel.objects.filter(worker=instance).delete()
        _end_uses({"worker_id" if isinstance(instance, WorkerProfile) else "job_id": instance.pk})


def _end_uses(subject):
    uses = CommuteUse.objects.filter(**subject)
    keys = set(uses.values_list("key", flat=True))
    uses.delete()
    if keys:
        transaction.on_commit(lambda: _drop_unused(keys))


def prune_uses(limit=1000):
    """Delete at most ``limit`` links that are older than any measurement can be."""

    oldest = route_service._now() - timedelta(seconds=settings.ROUTE_SERVICE["ROUTE_TTL_SECONDS"])
    with transaction.atomic():
        chosen = CommuteUse.objects.select_for_update(skip_locked=True).filter(created_at__lte=oldest)
        ids = list(chosen.order_by("created_at").values_list("pk", flat=True)[:limit])
        return CommuteUse.objects.filter(pk__in=ids).delete()[0]


def _commutes(context, user, pairs, transport):
    known = {}
    try:
        bases = _bases(context, user.pk, pairs)
    except Error as error:
        logger.warning("Commutes could not be checked: %s", type(error).__name__)
        bases = dict.fromkeys(pairs, RouteStatus.UNAVAILABLE)

    by_mode = {}
    for pair, basis in bases.items():
        if isinstance(basis, _Basis):
            by_mode.setdefault(basis.mode, {})[pair] = basis
        else:
            known[pair] = Commute(*pair, basis)
    for mode, group in by_mode.items():
        known.update(_look_up(context, user.pk, mode, group, transport))
    return [known[pair] for pair in pairs]


def _look_up(context, user_id, mode, bases, transport):
    pairs = list(bases)
    # One side is always a single point.
    homes = list(dict.fromkeys(basis.home for basis in bases.values()))
    places = list(dict.fromkeys(basis.workplace for basis in bases.values()))
    result = route_service.guarded_matrix(
        homes, places, mode, transport=transport, scope=context.value,
        check=lambda: _locked_bases(context, user_id, pairs) == bases,
    )
    row_of = {home: row for row, home in enumerate(homes)}
    column_of = {place: column for column, place in enumerate(places)}
    found = {}
    for pair, basis in bases.items():
        route = result.routes[row_of[basis.home]][column_of[basis.workplace]] if result.routes else None
        found[pair] = Commute(*pair, result.status) if route is None else Commute(
            *pair, route.status, route.distance_metres, route.duration_seconds, route.snapped_metres,
            route.from_cache, basis,
        )
    return _accept(context, user_id, bases, found)


def _accept(context, user_id, bases, found):
    """Keep only results whose basis is still the same, and store what they use."""

    pairs, accepted, uses = list(bases), {}, []
    try:
        with transaction.atomic(durable=True):
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(f"SET LOCAL lock_timeout = {route_service.LOCK_TIMEOUT_MILLISECONDS}")
            # A later change waits, and then finds the link stored here.
            current = _locked_bases(context, user_id, pairs)
            now = route_service._now()
            for pair, commute in found.items():
                if current[pair] != bases[pair]:
                    changed = isinstance(current[pair], _Basis)
                    accepted[pair] = Commute(*pair, CommuteStatus.CHANGED if changed else current[pair])
                    # Only a link of this very basis. A newer lookup may have stored its own.
                    CommuteUse.objects.filter(
                        worker_id=pair[0], job_id=pair[1], context=context, basis=bases[pair].fingerprint,
                    ).delete()
                    continue
                answered = commute.status in (RouteStatus.OK, RouteStatus.NO_ROUTE)
                accepted[pair] = commute if answered else replace(commute, basis=None)
                if answered:
                    uses.append(_use(bases[pair], now))
            CommuteUse.objects.bulk_create(
                uses, update_conflicts=True, unique_fields=["worker", "job", "context"],
                update_fields=["consent", "worker_revision", "job_revision", "mode", "key", "basis", "created_at"],
            )
    except Error as error:
        logger.warning("Commutes could not be accepted: %s", type(error).__name__)
        accepted = {pair: Commute(*pair, RouteStatus.UNAVAILABLE) for pair in pairs}
        uses = []
    # Looked up for somebody who may no longer use it, and perhaps for nobody else.
    answered = any(commute.status in (RouteStatus.OK, RouteStatus.NO_ROUTE) for commute in found.values())
    unused = {basis.key for basis in bases.values()} - {use.key for use in uses}
    if answered and unused:
        _drop_unused(unused)
    return accepted


def _use(basis, now):
    return CommuteUse(
        worker_id=basis.worker_id, job_id=basis.job_id, context=basis.context, consent_id=basis.consent_id,
        worker_revision=basis.worker_revision, job_revision=basis.job_revision, mode=basis.mode.value,
        key=basis.key, basis=basis.fingerprint, created_at=now,
    )


def _drop_unused(keys):
    try:
        route_service.drop_unused(keys)
    except Error as error:
        logger.warning("Unused routes were not deleted: %s", type(error).__name__)


def _locked_bases(context, user_id, pairs):
    """The current bases. The locked rows stay as they are until the transaction ends.

    Waits for a change that is being made. Everybody locks in this order: workers,
    their permissions, jobs, the profiles of the employers, all accounts together, and only
    then the gate of route_service.py. Rows of one kind are locked in the order of their
    IDs. A withdrawal and every save of a worker or job lock that row first as well.
    """

    workers, jobs = {pair[0] for pair in pairs}, {pair[1] for pair in pairs}
    rows = [
        WorkerProfile.objects.filter(pk__in=workers),
        CommuteConsent.objects.filter(worker_id__in=workers, withdrawn_at=None),
        JobPost.objects.filter(pk__in=jobs),
    ]
    if context is Context.EMPLOYER:
        # Only the employer who asks: jobs of others are refused anyway.
        employers = EmployerProfile.objects.filter(user_id=user_id)
    else:
        employers = EmployerProfile.objects.filter(pk__in=JobPost.objects.filter(pk__in=jobs).values("employer_id"))
    rows.append(employers)
    # The workers and jobs are locked by then, so that these are still their accounts.
    accounts = WorkerProfile.objects.filter(pk__in=workers).values("user_id")
    rows.append(User.objects.filter(
        Q(pk=user_id) | Q(pk__in=accounts) | Q(pk__in=employers.values("user_id"))))
    for chosen in rows:
        # no_key: applications to these jobs, for example, need not wait.
        list(chosen.select_for_update(no_key=True).order_by("pk").values_list("pk"))
    return _bases(context, user_id, pairs)


def _bases(context, user_id, pairs):
    """The current basis of each pair, or the reason why there is none."""

    worker_ids = {worker_id for worker_id, _ in pairs}
    job_ids = {job_id for _, job_id in pairs}
    workers = {
        row["pk"]: row for row in WorkerProfile.objects.filter(
            pk__in=worker_ids, user__is_active=True, user__role=User.Role.WORKER,
        ).values("pk", "user_id", "latitude", "longitude", "transport_preference", "routingrevision__revision")
    }
    jobs = {
        row["pk"]: row for row in JobPost.objects.filter(
            pk__in=job_ids, status=JobPost.Status.ACTIVE,
        ).values("pk", "employer__user_id", "employer__user__is_active", "employer__user__role",
                 "employer__verification_status", "latitude", "longitude", "routingrevision__revision")
    }
    consents = dict(CommuteConsent.objects.filter(
        worker_id__in=worker_ids, withdrawn_at=None, policy_version=POLICY_VERSION,
    ).values_list("worker_id", "pk"))
    return {
        pair: _basis(context, user_id, workers.get(pair[0]), jobs.get(pair[1]), consents.get(pair[0]))
        for pair in pairs
    }


def _basis(context, user_id, worker, job, consent_id):
    if worker is None or job is None:
        return CommuteStatus.NOT_ALLOWED
    if context is Context.WORKER:
        allowed = worker["user_id"] == user_id
    else:
        allowed = job["employer__user_id"] == user_id
    # The same rules as jobs.services.is_accepting_employer.
    allowed = (
        allowed
        and job["employer__user__is_active"]
        and job["employer__user__role"] == User.Role.EMPLOYER
        and job["employer__verification_status"] == EmployerProfile.VerificationStatus.VERIFIED
    )
    if not allowed:
        return CommuteStatus.NOT_ALLOWED
    if consent_id is None:
        return CommuteStatus.NO_CONSENT
    preference = worker["transport_preference"]
    if preference == WorkerProfile.TransportPreference.UNSPECIFIED:
        return CommuteStatus.MODE_UNSPECIFIED
    if preference not in list(TravelMode):
        return CommuteStatus.MODE_UNSUPPORTED
    home, workplace = _on_grid(worker, HOME_GRID[context]), _on_grid(job, JOB_GRID)
    if home is None or workplace is None:
        return CommuteStatus.NO_LOCATION
    return _Basis(
        context, user_id, worker["pk"], job["pk"], consent_id,
        worker["routingrevision__revision"] or 0, job["routingrevision__revision"] or 0,
        TravelMode(preference), home, workplace,
        route_service._fingerprint(
            "places", context.value, str(worker["pk"]), *_exact(worker), str(job["pk"]), *_exact(job)),
    )


def _exact(row):
    """A place as it is stored, always written in the same way."""

    return [f"{row[name] + 0:.6f}" for name in ("latitude", "longitude")]


def _on_grid(row, grid):
    latitude, longitude = row["latitude"], row["longitude"]
    if latitude is None or longitude is None or abs(latitude) > 90 or abs(longitude) > 180:
        return None
    return Coordinates(*(float(value.quantize(grid, ROUND_HALF_EVEN)) for value in (latitude, longitude)))
