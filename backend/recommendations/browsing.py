"""Job browsing with a road distance. See docs/ROAD_MATCHING_INTEGRATION.md, section 6.

There are two origins, and they share nothing but the credits:

- the saved home of a worker, with their permission, through ``commute_service``;
- a place that somebody has entered for one search. It is rounded to about 1 km before
  anything else happens, and is never stored, logged, shown again or connected with an
  account. Neither the profile nor the permission of a signed-in worker is read or changed.

Both use the lookups of ranking.py, so the cache comes first and a job whose distance is not
known is never dropped or given a made-up one.
"""

import ipaddress
import logging
import math
from dataclasses import dataclass, replace
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import Error, connection, transaction
from django.utils import timezone

from accounts.models import User
from jobs.models import JobPost
from jobs.services import active_jobs, filter_active_jobs
from profiles.models import WorkerProfile

from . import commute_scoring as scoring
from . import route_service
from .commute_scoring import CommuteState, CommuteView
from .commute_service import (
    Commute, CommuteStatus, _late_jobs, _on_grid, lock_subjects, plan_commutes, snapshot,
)
from .geoapify_matrix import is_admitted
from .geoapify_routing import Coordinates, RouteStatus, TravelMode
from .models import VisitorSearch
from .ranking import Candidate, Checked, Lookups, PlannedCommutes, Ranking, attempts, check

logger = logging.getLogger(__name__)

# For places that somebody enters. All approved in the contract.
MAX_KM = 30
MAX_REQUESTS = 1
PER_MINUTE, PER_DAY = 5, 20  # for each address
ORIGIN_DECIMALS = 2  # about 1 km
# Rounding (0.79 km at the origin, 0.08 at the job) and accepted snapping at both ends.
MARGIN_KM = 1.37
SCOPE = "visitor"  # so that the results of workers are never used, or found out about

_FIELDS = [field.attname for field in JobPost._meta.concrete_fields]
_ANSWERED = {CommuteState.VERIFIED, CommuteState.NO_ROUTE, CommuteState.IMPRECISE, CommuteState.SNAP_UNKNOWN}


@dataclass(frozen=True, slots=True)
class BrowsedJob:
    job: JobPost
    commute: CommuteView


@dataclass(frozen=True, slots=True)
class RoadBrowse:
    ranking: Ranking
    not_checked: int  # of ``not_verified``: nothing is known about the way to these
    outside_radius: int  # measured, and too far. They are not listed
    verified: list[BrowsedJob]  # the nearest first
    not_verified: list[BrowsedJob]  # the newest first
    retry_after_seconds: int | None = None  # only after too many searches from one address


def browse_from_profile(worker, max_km, *, transport=None, **filters):
    """Active jobs within ``max_km`` by road of the home of this worker, who has asked for it.

    Must not be called inside a transaction. ``transport`` replaces the network in tests.
    """

    def attempt(lookups, last):
        with snapshot():
            current = WorkerProfile.objects.filter(pk=worker.pk).first()
            if current is None:
                return Checked(Ranking.COMPLETE)
            jobs = _still_open(filter_active_jobs(**filters))
            plan = plan_commutes(current, [job.id for job in jobs])
        off = route_service.unavailable()

        def state(job):
            reason = plan.reason(job.id)
            if reason is CommuteStatus.NOT_ALLOWED:
                return CommuteState.NOT_CALCULATED
            if reason or off:
                return scoring.state_of(reason or off)
            return None if plan.is_admitted(job.id) else CommuteState.TOO_FAR

        candidates = _candidates(current, current.transport_preference, max_km, jobs, state)
        return check(_FromHome(plan), *candidates, lookups, last, _never)

    return _result(attempts(attempt, Lookups(transport)))


class _FromHome(PlannedCommutes):
    """Browsing also shows jobs that this worker cannot apply to, so nothing in the plan says
    that such a job has closed meanwhile."""

    __slots__ = ()

    def recheck(self):
        reasons = PlannedCommutes.recheck(self)
        shown = [job_id for _, job_id in self.plan.bases]
        try:
            now = _rows(shown)
        except Error as error:
            logger.warning("Jobs could not be checked: %s", type(error).__name__)
            return dict.fromkeys(shown, RouteStatus.UNAVAILABLE)
        return reasons | {pk: CommuteStatus.NOT_ALLOWED for pk in shown if pk not in now}


def browse_from_place(origin, mode, max_km, address, user_id=None, *, transport=None, **filters):
    """The same from an entered place, at most ``MAX_KM``. ``address`` is that of the client.

    Every search that may use routing counts for the address, also if the cache answers it.

    ``user_id`` is the signed-in account, ``None`` for a visitor. It must be an active worker
    until the result is ready, or this raises ``PermissionDenied``. Nothing else of it is used.
    """

    _check_requester(user_id)  # before anything is counted

    origin = Coordinates(*(round(value, ORIGIN_DECIMALS) + 0.0 for value in (origin.latitude, origin.longitude)))
    reason, wait = None, None
    if mode not in list(TravelMode):
        unspecified = mode == WorkerProfile.TransportPreference.UNSPECIFIED
        reason = CommuteState.MODE_UNSPECIFIED if unspecified else CommuteState.MODE_UNSUPPORTED
    elif off := route_service.unavailable():
        reason = scoring.state_of(off)
    else:
        try:
            wait = _count_search(address)
            reason = CommuteState.VISITOR_LIMIT if wait else None
        except Error as error:
            logger.warning("A search could not be counted: %s", type(error).__name__)
            reason = CommuteState.TEMPORARILY_UNAVAILABLE

    def attempt(lookups, last):
        with snapshot():
            _check_requester(user_id)
            jobs = filter_active_jobs(**filters)
            commutes = _FromPlace(origin, mode, _rows([job.id for job in jobs]), user_id)
        jobs = [job for job in jobs if job.id in commutes.rows]

        def state(job):
            place = commutes.places.get(job.id)
            return reason or (None if place and is_admitted(origin, place, mode) else CommuteState.TOO_FAR)

        return check(commutes, *_candidates(origin, mode, max_km, jobs, state), lookups, last, _never)

    result = _result(attempts(attempt, Lookups(transport, MAX_REQUESTS)), wait)
    # The place was rounded more than the home of a worker.
    return replace(result, verified=[
        replace(found, commute=replace(found.commute, radius="borderline"))
        if max_km - found.commute.distance_km <= MARGIN_KM else found for found in result.verified])


class _FromPlace:
    """What ``ranking.check`` needs, for an entered place.

    The account that asks and the jobs are checked like those of a worker (commute_service.py):
    under the same locks when a request is allowed and when a result is accepted, also one
    from the cache, and once more at the end. Nothing is locked while the request is running.
    """

    def __init__(self, origin, mode, rows, user_id):
        self.origin, self.mode, self.rows, self.user_id = origin, mode, rows, user_id
        self.places = {pk: _on_grid(row) for pk, row in rows.items()}

    def cached(self, job_ids):
        keys = {
            pk: route_service._pair_key(tuple(map(route_service._rounded, (self.origin, self.places[pk]))),
                                        TravelMode(self.mode), SCOPE)
            for pk in job_ids
        }
        try:
            routes = route_service._read(keys, route_service._now())
        except Error as error:
            logger.warning("Stored routes could not be read: %s", type(error).__name__)
            return {pk: Commute(None, pk, RouteStatus.UNAVAILABLE) for pk in job_ids}
        return self._accept({pk: self._commute(pk, route) for pk, route in routes.items()})

    def look_up(self, job_ids, transport, sent):
        places = list(dict.fromkeys(self.places[pk] for pk in job_ids))
        result = route_service.guarded_matrix(
            [self.origin], places, self.mode, transport=transport, scope=SCOPE, sent=sent, visitor=True,
            check=lambda: self._holds(job_ids), final_check=lambda: not _late_jobs(job_ids))
        return self._accept({
            pk: self._commute(pk, result.routes[0][places.index(self.places[pk])]) if result.routes
            else Commute(None, pk, result.status)
            for pk in job_ids
        })

    def _holds(self, job_ids):
        """Whether all is as it was, and stays so until the transaction ends."""

        lock_subjects(self.user_id, set(), set(job_ids))
        return _may_search(self.user_id) and not self._changes(job_ids)

    def _accept(self, found):
        """Without the results of jobs that have changed. A stored measurement stays: it is only
        between two places."""

        if not found:
            return found
        try:
            with transaction.atomic(durable=True):
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        cursor.execute(f"SET LOCAL lock_timeout = {route_service.LOCK_TIMEOUT_MILLISECONDS}")
                lock_subjects(self.user_id, set(), set(found))
                changes = self._changes(found)
                _check_requester(self.user_id)
        except Error as error:
            logger.warning("Results could not be accepted: %s", type(error).__name__)
            return {pk: Commute(None, pk, RouteStatus.UNAVAILABLE) for pk in found}
        return found | {pk: Commute(None, pk, reason) for pk, reason in changes.items()}

    def recheck(self):
        try:
            changes = self._changes(self.rows)
            _check_requester(self.user_id)
            return changes
        except Error as error:
            logger.warning("Jobs could not be checked: %s", type(error).__name__)
            return dict.fromkeys(self.rows, RouteStatus.UNAVAILABLE)

    def _changes(self, job_ids):
        now = _rows(job_ids)
        return {
            pk: CommuteStatus.CHANGED if pk in now else CommuteStatus.NOT_ALLOWED
            for pk in job_ids if now.get(pk) != self.rows[pk]
        }

    @staticmethod
    def _commute(pk, route):
        return Commute(None, pk, route.status, route.distance_metres, route.duration_seconds,
                       route.snapped_metres, route.from_cache)


def _may_search(user_id):
    """Visitors, and accounts that are active workers now (accounts.permissions.IsWorker)."""

    return user_id is None or User.objects.filter(
        pk=user_id, is_active=True, role=User.Role.WORKER).exists()


def _check_requester(user_id):
    if not _may_search(user_id):
        raise PermissionDenied


def _rows(job_ids):
    """Those of these jobs that are open now, with what decides about them and is shown.

    A job is closed at the very moment of its deadline, as for applications. Ordinary browsing
    (``active_jobs``) still shows it then.
    """

    rows = active_jobs().filter(pk__in=list(job_ids)).exclude(application_deadline__lte=timezone.now())
    return {row["id"]: row for row in rows.values(*_FIELDS, "employer__organization_name")}


def _still_open(jobs):
    late = _late_jobs([job.id for job in jobs])
    return [job for job in jobs if job.id not in late]


@dataclass(frozen=True, slots=True)
class _Match:
    job: JobPost


def _never(done, upper):
    return False


def _candidates(origin, mode, max_km, jobs, state_of_job):
    """All jobs that may be near enough: ``(never looked up, the nearest first, unknown)``."""

    too_far, waiting, unknown = [], [], []
    for job in jobs:
        box = scoring.box_km(origin, job)
        # An entered place is rounded already. Its distance is measured from there, so the
        # smaller margin is enough here; ``MARGIN_KM`` says how sure "inside" is.
        lowest = scoring.lowest_road_km(box)
        if lowest > max_km:
            continue  # on any road
        state = state_of_job(job)
        if state is None and box > scoring.LOOKUP_BOX_KM:
            state = CommuteState.TOO_FAR
        group = waiting if state is None else too_far if state is CommuteState.TOO_FAR else unknown
        # A lower bound of the distance takes the place of the upper bound of a score.
        group.append(Candidate(_Match(job), 0, -lowest, max_km, view=CommuteView(
            state or CommuteState.NOT_CHECKED, mode)))
    waiting.sort(key=lambda candidate: (-candidate.upper, candidate.id))
    return too_far, waiting, unknown


def _result(checked, wait=None):
    verified, others, outside = [], [], 0
    for candidate in checked.done + checked.unknown + checked.unresolved:
        found = BrowsedJob(candidate.match.job, candidate.view)
        if found.commute.state is not CommuteState.VERIFIED:
            others.append(found)
        elif found.commute.radius == "outside":
            outside += 1
        else:
            verified.append(found)
    verified.sort(key=lambda found: (found.commute.distance_km, found.job.id))
    others.sort(key=lambda found: (found.job.created_at, found.job.id), reverse=True)
    not_checked = sum(found.commute.state not in _ANSWERED for found in others)
    ranking = checked.ranking
    if ranking is Ranking.COMPLETE and not_checked:
        ranking = Ranking.LIMITED  # some are too far away to ask for, or were applied to
    return RoadBrowse(ranking, not_checked, outside, verified, others, wait)


def _count_search(address):
    """Count one search of this address, or return how many seconds it has to wait.

    In the database, because the processes of the server share no memory. Refused searches
    do not count, and are refused without waiting for the others.
    """

    key = route_service._fingerprint("visitor", _network(address))
    if wait := _seconds_to_wait(key, route_service._now()):
        return wait
    with route_service._gate():
        now = route_service._now()
        if wait := _seconds_to_wait(key, now):
            return wait
        VisitorSearch.objects.filter(searched_at__lte=now - route_service.WINDOW).delete()
        VisitorSearch.objects.create(address_key=key, searched_at=now)
    return None


def prune_searches(limit=1000):
    """Delete at most ``limit`` counted searches that no limit needs any more."""

    old = VisitorSearch.objects.filter(searched_at__lte=route_service._now() - route_service.WINDOW)
    ids = list(old.order_by("searched_at").values_list("pk", flat=True)[:limit])
    return VisitorSearch.objects.filter(pk__in=ids).delete()[0]


def _seconds_to_wait(key, now):
    times = list(VisitorSearch.objects.filter(
        address_key=key, searched_at__gt=now - route_service.WINDOW,
    ).order_by("-searched_at").values_list("searched_at", flat=True)[:PER_DAY])
    ends = [
        times[most - 1] + window
        for most, window in ((PER_MINUTE, timedelta(minutes=1)), (PER_DAY, route_service.WINDOW))
        if len(times) >= most
    ]
    return max(0, math.ceil((max(ends) - now).total_seconds())) if ends else 0


def _network(address):
    """An IPv4 address, or the /64 network of an IPv6 one, which usually is one connection."""

    try:
        parsed = ipaddress.ip_address(address or "")
    except ValueError:
        return str(address)
    if parsed.version == 4:
        return str(parsed)
    if parsed.ipv4_mapped:
        return str(parsed.ipv4_mapped)
    return str(ipaddress.ip_network((int(parsed), 64), strict=False))
