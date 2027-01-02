"""Recommended jobs for a worker, by road. See docs/ROAD_MATCHING_INTEGRATION.md.

Routes are asked for only through ``commute_service``, which checks the
worker's permission and that nothing used here has changed, and only for jobs that could still
change the result. Jobs whose commute is unknown are never mixed with the others and get no
final score. Advice (advisory.py) and browsing (browsing.py) share the lookups of this file.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from django.conf import settings

from profiles.models import WorkerProfile

from . import commute_scoring as scoring
from . import route_service
from .commute_scoring import CommuteState, CommuteView
from .commute_service import (
    CommuteStatus, cached_commutes, look_up_commutes, plan_commutes, recheck, snapshot,
)
from .geoapify_routing import RouteStatus
from .services import (
    RecommendationResult, calculate_availability_preference_score, calculate_distance_score,
    calculate_final_match_score, calculate_reciprocal_preference_score, calculate_worker_side_suitability,
    evaluate_match, filter_eligible_jobs_for_worker,
)

BATCH_SIZE = 25
MAX_REQUESTS = 2  # sent for one call, whatever becomes of the results
MAX_ATTEMPTS = 3  # to get a result during which nothing changed

ANSWERS = {RouteStatus.OK, RouteStatus.NO_ROUTE}


class Ranking(StrEnum):
    COMPLETE = "complete"  # certainly the best verified jobs
    LIMITED = "limited"  # stopped at our own limit; there may be better ones
    INTERRUPTED = "interrupted"  # a lookup failed or data kept changing; there may be better ones
    WITHOUT_COMMUTE = "without_commute"  # nothing could be looked up


@dataclass(frozen=True, slots=True)
class RoadMatch:
    """One job. Everything that needs the commute is ``None`` unless it is verified."""

    match: RecommendationResult  # its values about places are neutral, unless verified
    commute: CommuteView
    score_without_commute: float
    score_range: tuple[float, float]  # what the final score can be
    final_score: float | None
    distance_score: float | None
    travel_radius_score: float | None
    availability_preference_score: float | None
    worker_side_suitability: float
    reciprocal_preference_score: float


@dataclass(frozen=True, slots=True)
class RoadRecommendations:
    ranking: Ranking
    not_checked: int  # jobs that could still change ``verified``
    verified: list[RoadMatch]
    not_verified: list[RoadMatch]


@dataclass(slots=True)
class Candidate:
    match: object  # a RecommendationResult; ``check`` uses only its ``job``
    points: float  # without the commute
    upper: float  # no verified final score can be higher
    radius_km: float | None
    commute: object = None  # of commute_service, once answered
    view: CommuteView | None = None

    @property
    def id(self):
        return self.match.job.id


def recommend_jobs(worker, limit, *, transport=None):
    """The best ``limit`` jobs with a verified commute, and the best of the others.

    Must not be called inside a transaction. ``transport`` replaces the network in tests.
    """

    checked = check_jobs(worker, limit, transport=transport)
    verified = sorted(
        (road_match(candidate) for candidate in checked.done if is_recommended(candidate)),
        key=lambda road: (-road.final_score, road.match.job.id))
    others = sorted(
        (road_match(candidate) for candidate in checked.done + checked.unknown + checked.unresolved
         if candidate.view.state is not CommuteState.VERIFIED),
        key=lambda road: (-road.score_without_commute, road.match.job.id))
    # The bound of a job that changed says nothing any more, so all of them count.
    not_checked = len(checked.reasons) + sum(
        len(verified) < limit or candidate.upper >= verified[limit - 1].final_score
        for candidate in checked.unresolved if candidate.id not in checked.reasons)
    return RoadRecommendations(checked.ranking, not_checked, verified[:limit], others[:limit])


@dataclass(slots=True)
class Lookups:
    """What all attempts of one call share."""

    transport: object
    most: int = MAX_REQUESTS
    sent: list = field(default_factory=list)  # one entry for every request given to the network
    failure: object = None  # nothing is asked for after it


@dataclass(slots=True)
class Checked:
    """What is known about all jobs when nothing more is asked for. Each job is in one list."""

    ranking: Ranking
    done: list = field(default_factory=list)  # answered, or certainly too far to ask
    unknown: list = field(default_factory=list)  # could not be asked for
    unresolved: list = field(default_factory=list)  # not asked for, failed or changed
    skipped: list = field(default_factory=list)  # not asked for, because they are certainly not among the best
    # Why jobs are no longer as they were. Those that are not eligible any more are in no list.
    reasons: dict = field(default_factory=dict)


def check_jobs(worker, limit, *, transport=None):
    """The lookups of recommendations: enough to know the best ``limit`` jobs, or as many as allowed.

    Advice uses the same ones, so that it never costs more.
    """

    def attempt(lookups, last):
        with snapshot():
            current = WorkerProfile.objects.select_related("user").filter(pk=worker.pk).first()
            if current is None:
                return Checked(Ranking.COMPLETE)
            jobs = filter_eligible_jobs_for_worker(current)
            plan = plan_commutes(current, [job.id for job in jobs])
            candidates = _candidates(current, jobs, plan)
        return check(PlannedCommutes(plan), *candidates, lookups, last,
                     lambda done, upper: _is_certain(done, limit, upper))

    return attempts(attempt, Lookups(transport))


def attempts(attempt, lookups):
    """Everything is read again in each attempt, at one moment.

    If any of it has changed at the end, there is another one from the start: measurements
    are then found in the cache, and all of them together may send only ``lookups.most`` requests.
    """

    for last in [False] * (MAX_ATTEMPTS - 1) + [True]:
        result = attempt(lookups, last)
        if result is not None:
            return result


@dataclass(frozen=True, slots=True)
class PlannedCommutes:
    """The commutes of a worker, for ``check``. Others need the same three methods."""

    plan: object

    def cached(self, job_ids):
        return cached_commutes(self.plan, job_ids)

    def look_up(self, job_ids, transport, sent):
        return look_up_commutes(self.plan, job_ids, transport=transport, sent=sent)

    def recheck(self):
        return recheck(self.plan)


def check(commutes, done, waiting, unknown, lookups, last, is_certain):
    """Look up ``waiting`` in this order, until it ``is_certain`` that the rest does not matter.

    ``None`` if something changed meanwhile and it is not the last attempt.
    """

    ranking = Ranking.WITHOUT_COMMUTE if unknown and not waiting else Ranking.COMPLETE
    changed = _add_answers(waiting, done, commutes.cached(_ids(waiting)), lookups) if waiting else False
    waiting = [candidate for candidate in waiting if candidate.commute is None]
    size = min(BATCH_SIZE, settings.GEOAPIFY_ROUTING["MATRIX_MAX_PAIRS"])
    state = CommuteState.NOT_CHECKED
    while waiting and not changed and not is_certain(done, waiting[0].upper):
        if lookups.failure:
            # The others would fail for the same reason.
            ranking, state = Ranking.INTERRUPTED, scoring.state_of(lookups.failure)
            break
        if len(lookups.sent) >= lookups.most:
            ranking = Ranking.LIMITED
            break
        batch = waiting[:size]
        changed = _add_answers(
            batch, done, commutes.look_up(_ids(batch), lookups.transport, lookups.sent), lookups)
        waiting = [candidate for candidate in waiting if candidate.commute is None]
    if changed:
        if not last:
            return None
        state = CommuteState.TEMPORARILY_UNAVAILABLE

    # The last look at everything, also at jobs that were skipped or left out.
    reasons = commutes.recheck()
    if reasons and not last and RouteStatus.UNAVAILABLE not in reasons.values():
        return None
    outdated = {pk: reason for pk, reason in reasons.items() if reason is not CommuteStatus.NOT_ALLOWED}
    unresolved = [candidate for candidate in done + waiting + unknown if candidate.id in outdated]
    for candidate in unresolved:
        candidate.view = CommuteView(scoring.state_of(outdated[candidate.id]), candidate.view.mode)
    done, waiting, unknown = (
        [candidate for candidate in group if candidate.id not in reasons] for group in (done, waiting, unknown))
    if changed or reasons:
        # Nothing is certain any more, also if the job was only closed and others look better.
        ranking = Ranking.INTERRUPTED
    if ranking in (Ranking.LIMITED, Ranking.INTERRUPTED):
        for candidate in waiting:
            candidate.view = CommuteView(state, candidate.view.mode)
        unresolved += waiting
        waiting = []
    return Checked(ranking, done, unknown, unresolved, waiting, reasons)


def _candidates(worker, jobs, plan):
    """All jobs that may be inside the radius: ``(never looked up, to look up, unknown)``."""

    mode, radius_km = worker.transport_preference, worker.preferred_travel_radius_km
    off = route_service.unavailable()
    too_far, waiting, unknown = [], [], []
    for job in jobs:
        box = scoring.box_km(worker, job)
        lowest = scoring.lowest_road_km(box)
        reason = plan.reason(job.id)
        if reason is CommuteStatus.NOT_ALLOWED or (radius_km is not None and lowest > radius_km):
            continue  # outside the radius on any road
        match = evaluate_match(worker, job, direction="worker_to_job", use_places=False)
        points = scoring.other_points(match)
        candidate = Candidate(
            match, points, points + scoring.commute_points(lowest, radius_km) + scoring.ROUNDING, radius_km)
        if box > scoring.LOOKUP_BOX_KM or not (reason or plan.is_admitted(job.id)):
            state, group = CommuteState.TOO_FAR, too_far
        elif reason or off:
            state, group = scoring.state_of(reason or off), unknown
        else:
            state, group = CommuteState.NOT_CHECKED, waiting
        candidate.view = CommuteView(state, mode)
        group.append(candidate)
    waiting.sort(key=lambda candidate: (-candidate.upper, candidate.id))
    return too_far, waiting, unknown


def _add_answers(candidates, done, commutes, lookups):
    """Move the answered candidates to ``done``. Return whether to start again."""

    changed, failure = False, None
    for candidate in candidates:
        commute = commutes.get(candidate.id)
        if commute is None:
            continue  # not in the cache
        if commute.status in ANSWERS:
            candidate.commute = commute
            candidate.view = scoring.view(commute, candidate.view.mode, candidate.radius_km)
            done.append(candidate)
        elif isinstance(commute.status, CommuteStatus) or commute.status is RouteStatus.RESERVATION_LOST:
            changed = True  # or refused at the last moment; nothing was sent then
        else:
            failure = failure or commute.status
    # A request that failed must not be repeated, even if all its jobs have changed.
    if lookups.sent and lookups.sent[-1] is not RouteStatus.OK:
        lookups.failure = lookups.sent[-1]
    elif failure:
        lookups.failure = failure
    return changed


def _ids(candidates):
    return [candidate.id for candidate in candidates]


def _is_certain(done, limit, upper):
    """Whether no job with this bound, or a lower one, can be among the best."""

    scores = sorted((_final_score(candidate) for candidate in done if is_recommended(candidate)), reverse=True)
    return len(scores) >= limit and scores[limit - 1] > upper


def is_recommended(candidate):
    return candidate.view.state is CommuteState.VERIFIED and candidate.view.radius != "outside"


def _by_road(candidate):
    """The scores that depend on the commute, with the formulas that all matches use."""

    match, distance_km = candidate.match, candidate.view.distance_km
    distance_score = calculate_distance_score(distance_km)
    availability_score, parts = calculate_availability_preference_score(match.worker, match.job, distance_km)
    return distance_score, availability_score, parts["travel_radius_compatibility_score"]


def _final_score(candidate):
    match = candidate.match
    distance_score, availability_score, _ = _by_road(candidate)
    return calculate_final_match_score(
        match.skill.skill_score, distance_score, match.experience_score, availability_score,
        match.reliability_verification_score)


def road_match(candidate):
    match, points = candidate.match, candidate.points
    without = scoring.score_without_commute(points)
    score_range = round(points, 2), round(min(100.0, points + scoring.max_commute_points()), 2)
    # Of the employer, because this ranks jobs for a worker.
    reliability = match.reliability_verification_score
    if candidate.view.state is not CommuteState.VERIFIED:
        wage = match.availability_sub_scores["wage_compatibility_score"]
        worker_side = round((wage + reliability) / 2, 2)
        return RoadMatch(
            match, candidate.view, without, score_range, None, None, None, None, worker_side,
            calculate_reciprocal_preference_score(match.employer_side_suitability, worker_side))
    distance_score, availability_score, radius_score = _by_road(candidate)
    final_score = _final_score(candidate)
    worker_side = calculate_worker_side_suitability(distance_score, availability_score, reliability)
    return RoadMatch(
        match, candidate.view, without, score_range, final_score, distance_score, radius_score,
        availability_score, worker_side,
        calculate_reciprocal_preference_score(match.employer_side_suitability, worker_side))
