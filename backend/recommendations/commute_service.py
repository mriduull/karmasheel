"""Commutes between workers and jobs, by road. The only way to route a worker's home.

Used by the recommendations for workers (ranking.py), if ``ROAD_MATCHING_ENABLED``. Callers name a user, jobs
and workers; the locations are read here and never accepted from outside. Every
commute needs the worker's current permission (profiles/commute_consent.py).

The permission, the owner, the locations and the way of travelling are checked three
times: before the lookup, in the transaction that allows a request to be sent, and
in the transaction that accepts the result, also one from the cache. For a ranking,
everything else that it uses is compared as well (``WorkerPlan``). A request that
was sent cannot be called back; its result is then thrown away.

For an employer the home is rounded much more, before anything is looked up. These
results are for internal use only. A rounded home is not anonymous, and several
distances together can still tell roughly where somebody lives. What employers may
see has to be decided and tested when this is built into matching.
"""

import logging
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from enum import StrEnum

from django.conf import settings
from django.db import Error, connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import User
from applications.models import Application
from jobs.models import JobPost
from profiles.commute_consent import POLICY_VERSION
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from taxonomy.models import SkillTag

from . import route_service
from .geoapify_matrix import is_admitted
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

    # An unknown, closed or foreign job, or an unknown or unavailable worker. For a worker
    # also a job that they cannot apply to (any more). Not told apart.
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


def employer_commutes(user, job_id, worker_ids, *, transport=None, workplace=None):
    """The commutes of these workers to an active job of this verified employer.

    The caller must pass only workers whom this employer may see for the job anyway.
    Homes are rounded to about 1 km. Workers who travel in different ways need one
    request for each way, so at most four, each within the usual limits.

    With ``workplace``, nothing is sent unless the job is at this place and it is the one
    fixed for all these workers (``EmployerCommuteLabel``), at the moment of the permission.
    """

    return _commutes(
        Context.EMPLOYER, user, [(worker_id, job_id) for worker_id in worker_ids], transport, workplace)


def is_current(commute):
    """Whether a commute may still be used. Ask again before showing a kept one."""

    if commute.basis is None:
        return False
    basis = commute.basis
    pair = basis.worker_id, basis.job_id
    return _bases(basis.context, basis.user_id, [pair])[pair] == basis


@dataclass(frozen=True, slots=True)
class WorkerPlan:
    """What one ranking of jobs for a worker is based on. Never stored or shown.

    ``bases`` decide about the commute. ``inputs`` are all other rows that decide about
    eligibility, scores and what is shown. A commute counts only while both are the same.
    """

    user_id: int
    worker_id: int
    bases: dict = field(repr=False)  # (worker ID, job ID): the basis, or why there is none
    inputs: dict = field(repr=False)

    def pairs(self, job_ids):
        return [(self.worker_id, job_id) for job_id in job_ids]

    def is_admitted(self, job_id):
        """Whether Geoapify accepts this pair. Only for jobs with a basis."""

        basis = self.bases[self.worker_id, job_id]
        return is_admitted(basis.home, basis.workplace, basis.mode)

    def reason(self, job_id):
        """Why there can be no commute, or ``None``."""

        basis = self.bases[self.worker_id, job_id]
        return None if isinstance(basis, _Basis) else basis


@contextmanager
def snapshot():
    """Read everything inside as it was at one moment. Changes nothing and locks nothing."""

    outermost = not connection.in_atomic_block
    with transaction.atomic():
        if outermost and connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


def plan_commutes(worker, job_ids):
    """Call it in the same ``snapshot`` in which the worker and the jobs were read."""

    pairs = [(worker.pk, job_id) for job_id in job_ids]
    return WorkerPlan(
        worker.user_id, worker.pk, _bases(Context.WORKER, worker.user_id, pairs), _inputs(pairs))


def cached_commutes(plan, job_ids):
    """``{job ID: commute}`` for those that are stored. Never asks for a route.

    They are checked and accepted like all others, so some may be ``CHANGED``.
    """

    bases = {pair: plan.bases[pair] for pair in plan.pairs(job_ids)}
    try:
        routes = route_service._read({pair: basis.key for pair, basis in bases.items()}, route_service._now())
    except Error as error:
        logger.warning("Stored routes could not be read: %s", type(error).__name__)
        return {job_id: Commute(plan.worker_id, job_id, RouteStatus.UNAVAILABLE) for job_id in job_ids}
    if not routes:
        return {}
    bases = {pair: bases[pair] for pair in routes}
    found = {pair: _commute(pair, route, bases[pair]) for pair, route in routes.items()}
    accepted = _accept(Context.WORKER, plan.user_id, bases, found, plan.inputs)
    return {job_id: commute for (_, job_id), commute in accepted.items()}


def look_up_commutes(plan, job_ids, *, transport=None, sent=None):
    """``{job ID: commute}`` with at most one request, only if the plan still holds.

    All jobs must have a basis in the plan. ``sent`` is explained in ``guarded_matrix``.
    """

    bases = {pair: plan.bases[pair] for pair in plan.pairs(job_ids)}
    mode = next(iter(bases.values())).mode
    found = _look_up(Context.WORKER, plan.user_id, mode, bases, transport, plan.inputs, sent)
    return {job_id: commute for (_, job_id), commute in found.items()}


def recheck(plan):
    """``{job ID: why}`` of all jobs of the plan that are no longer as they were."""

    pairs = list(plan.bases)
    try:
        bases, inputs = _bases(Context.WORKER, plan.user_id, pairs), _inputs(pairs)
    except Error as error:
        logger.warning("Commutes could not be checked: %s", type(error).__name__)
        return {job_id: RouteStatus.UNAVAILABLE for _, job_id in pairs}
    return {
        pair[1]: CommuteStatus.CHANGED if isinstance(bases[pair], _Basis) else bases[pair]
        for pair in pairs if (bases[pair], inputs[pair]) != (plan.bases[pair], plan.inputs[pair])
    }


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


def _commutes(context, user, pairs, transport, workplace=None):
    known = {}
    try:
        bases = _bases(context, user.pk, pairs)
    except Error as error:
        logger.warning("Commutes could not be checked: %s", type(error).__name__)
        bases = dict.fromkeys(pairs, RouteStatus.UNAVAILABLE)

    by_mode = {}
    for pair, basis in bases.items():
        if isinstance(basis, _Basis) and workplace not in (None, basis.workplace):
            known[pair] = Commute(*pair, CommuteStatus.CHANGED)  # the job was moved
        elif isinstance(basis, _Basis):
            by_mode.setdefault(basis.mode, {})[pair] = basis
        else:
            known[pair] = Commute(*pair, basis)
    for mode, group in by_mode.items():
        known.update(_look_up(context, user.pk, mode, group, transport, workplace=workplace))
    return [known[pair] for pair in pairs]


def _commute(pair, route, basis):
    return Commute(
        *pair, route.status, route.distance_metres, route.duration_seconds, route.snapped_metres,
        route.from_cache, basis)


def _look_up(context, user_id, mode, bases, transport, inputs=None, sent=None, workplace=None):
    pairs = list(bases)

    def unchanged():
        # The bases hold the workplace, so the locked job is still there.
        return _locked_bases(context, user_id, pairs) == bases and (
            inputs is None or _hold_skills(pairs) and _inputs(pairs) == {pair: inputs[pair] for pair in pairs}
        ) and (workplace is None or _is_fixed(user_id, pairs, workplace))

    def still_open():
        return context is not Context.WORKER or not _late_jobs({job_id for _, job_id in pairs})

    # One side is always a single point.
    homes = list(dict.fromkeys(basis.home for basis in bases.values()))
    places = list(dict.fromkeys(basis.workplace for basis in bases.values()))
    result = route_service.guarded_matrix(
        homes, places, mode, transport=transport, scope=context.value, check=unchanged,
        final_check=still_open, sent=sent,
    )
    row_of = {home: row for row, home in enumerate(homes)}
    column_of = {place: column for column, place in enumerate(places)}
    found = {}
    for pair, basis in bases.items():
        route = result.routes[row_of[basis.home]][column_of[basis.workplace]] if result.routes else None
        found[pair] = Commute(*pair, result.status) if route is None else _commute(pair, route, basis)
    return _accept(context, user_id, bases, found, inputs)


def _hold_skills(pairs):
    """Keep the skills of these workers in their subcategories until the transaction ends.

    They decide which jobs are eligible. Returns false if somebody is changing one now.
    Call it after ``_locked_bases``: a worker's list of skills is saved with the worker.

    The administration and the seed commands lock skills in any order. So this must be
    the last lock before the gate and never waits. It is shared, because many workers have
    the same skills, and only an update or a deletion has to wait for it.
    """

    if connection.vendor != "postgresql":
        return True
    own = WorkerProfile.skills.through.objects.filter(workerprofile_id__in={pair[0] for pair in pairs})
    ids = sorted(set(own.values_list("skilltag_id", flat=True)))
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT id FROM {connection.ops.quote_name(SkillTag._meta.db_table)}"
            " WHERE id = ANY(%s) ORDER BY id FOR SHARE SKIP LOCKED", [ids])
        return [row[0] for row in cursor.fetchall()] == ids


def _is_fixed(user_id, pairs, workplace):
    """Whether this is the only place for which the employer may ask about these workers."""

    # The place of a row never changes, and the workers and the employer are locked.
    rows = EmployerCommuteLabel.objects.filter(
        employer__user_id=user_id, worker_id__in={worker_id for worker_id, _ in pairs})
    return {row.worker_id: row.place for row in rows} == {worker_id: workplace for worker_id, _ in pairs}


def _accept(context, user_id, bases, found, inputs=None):
    """Keep only results whose basis is still the same, and store what they use.

    If only other ``inputs`` have changed, the measurement stays stored, because it was paid
    for and is still allowed, but the commute counts as changed.
    """

    pairs, accepted, uses = list(bases), {}, []
    try:
        with transaction.atomic(durable=True):
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(f"SET LOCAL lock_timeout = {route_service.LOCK_TIMEOUT_MILLISECONDS}")
            # A later change waits, and then finds the link stored here.
            current = _locked_bases(context, user_id, pairs)
            current_inputs = None if inputs is None else _inputs(pairs)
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
                if inputs is not None and current_inputs[pair] != inputs[pair]:
                    accepted[pair] = Commute(*pair, CommuteStatus.CHANGED)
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
    their permissions, jobs, the profiles of the employers, all accounts together, for a
    ranking the skills (``_hold_skills``), and only then the gate of route_service.py. Rows of
    one kind are locked in the order of their IDs. A withdrawal and every save of a worker or job lock that row first as well.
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
            pk__in=worker_ids, is_available=True, user__is_active=True, user__role=User.Role.WORKER,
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
    closed = set()
    if context is Context.WORKER:
        # Jobs that this worker cannot apply to (applications.services.create_application).
        late = _late_jobs(job_ids)
        closed = {pair for pair in pairs if pair[1] in late} | set(Application.objects.filter(
            worker_id__in=worker_ids, job_id__in=job_ids).values_list("worker_id", "job_id"))
    return {
        pair: CommuteStatus.NOT_ALLOWED if pair in closed else _basis(
            context, user_id, workers.get(pair[0]), jobs.get(pair[1]), consents.get(pair[0]))
        for pair in pairs
    }


def _late_jobs(job_ids):
    """Those whose deadline has passed at this moment, as in applications.services."""

    return set(JobPost.objects.filter(
        pk__in=job_ids, application_deadline__lte=timezone.now()).values_list("pk", flat=True))


def _inputs(pairs):
    """Everything else about each worker and job that matching uses or shows, to compare it.

    Whole rows, so that no field can be forgotten, and of each skill also its subcategory,
    which decides about eligibility, and what is shown of it. Ratings and completed jobs are
    not here.
    """

    worker_ids, job_ids = {pair[0] for pair in pairs}, {pair[1] for pair in pairs}

    def rows(model, ids):
        return {row["id"]: row for row in model.objects.filter(pk__in=ids).values()}

    def skills(relation, owner, ids):
        found = {}
        for pk, *skill in relation.through.objects.filter(**{f"{owner}__in": ids}).values_list(owner, *(
            f"skilltag__{name}" for name in ("pk", "subcategory_id", "name", "name_ne", "is_active"))):
            found.setdefault(pk, set()).add(tuple(skill))
        return found

    workers, jobs = rows(WorkerProfile, worker_ids), rows(JobPost, job_ids)
    employers = rows(EmployerProfile, {job["employer_id"] for job in jobs.values()})
    own = skills(WorkerProfile.skills, "workerprofile_id", worker_ids)
    required = skills(JobPost.required_skills, "jobpost_id", job_ids)
    preferred = skills(JobPost.preferred_skills, "jobpost_id", job_ids)
    return {
        (worker_id, job_id): (
            workers.get(worker_id), own.get(worker_id), jobs.get(job_id), required.get(job_id), preferred.get(job_id),
            employers.get(jobs[job_id]["employer_id"]) if job_id in jobs else None)
        for worker_id, job_id in pairs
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
