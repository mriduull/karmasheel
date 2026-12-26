"""Recommended jobs for a worker, by road. See docs/ROAD_MATCHING_INTEGRATION.md.

Routes are asked for only through ``commute_service.worker_commutes``, which checks the
worker's permission, and only for jobs that could still change the result. Jobs whose
commute is unknown are never mixed with the others and get no final score.
"""

from dataclasses import dataclass
from enum import StrEnum

from django.conf import settings

from . import commute_scoring as scoring
from .commute_scoring import CommuteState, CommuteView
from .commute_service import CommuteStatus, recheck, worker_commutes
from .geoapify_routing import RouteStatus
from .services import (
    RecommendationResult, calculate_availability_preference_score, calculate_distance_score,
    calculate_final_match_score, calculate_reciprocal_preference_score, calculate_worker_side_suitability,
    evaluate_match, filter_eligible_jobs_for_worker,
)

BATCH_SIZE = 25
MAX_REQUESTS = 2

ANSWERS = {RouteStatus.OK, RouteStatus.NO_ROUTE}
# The same for every job, so that nothing has to be looked up.
ALWAYS_UNKNOWN = {
    CommuteStatus.NO_CONSENT, CommuteStatus.NO_LOCATION, CommuteStatus.MODE_UNSPECIFIED,
    CommuteStatus.MODE_UNSUPPORTED, RouteStatus.DISABLED, RouteStatus.NOT_CONFIGURED,
    RouteStatus.INVALID_API_KEY,
}


class Ranking(StrEnum):
    COMPLETE = "complete"  # certainly the best verified jobs
    LIMITED = "limited"  # stopped at our own limit; there may be better ones
    INTERRUPTED = "interrupted"  # a lookup failed; there may be better ones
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
class _Candidate:
    match: RecommendationResult
    points: float  # without the commute
    upper: float = 0.0  # no verified final score can be higher
    commute: object = None  # of commute_service, once answered
    view: CommuteView | None = None

    @property
    def id(self):
        return self.match.job.id


def recommend_jobs(worker, limit, *, transport=None):
    """The best ``limit`` jobs with a verified commute, and the best of the others.

    Must not be called inside a transaction. ``transport`` replaces the network in tests.
    """

    mode, radius_km = worker.transport_preference, worker.preferred_travel_radius_km
    waiting, done = [], []
    for job in filter_eligible_jobs_for_worker(worker):
        box = scoring.box_km(worker, job)
        lowest = scoring.lowest_road_km(box)
        if radius_km is not None and lowest > radius_km:
            continue  # outside the radius on any road
        match = evaluate_match(worker, job, direction="worker_to_job", use_places=False)
        candidate = _Candidate(match, scoring.other_points(match))
        candidate.upper = candidate.points + scoring.commute_points(lowest, radius_km) + scoring.ROUNDING
        if box > scoring.LOOKUP_BOX_KM:
            candidate.view = CommuteView(CommuteState.TOO_FAR, mode)
            done.append(candidate)
        else:
            waiting.append(candidate)
    waiting.sort(key=lambda candidate: (-candidate.upper, candidate.id))

    ranking, requests, unresolved = Ranking.COMPLETE, 0, []
    size = min(BATCH_SIZE, settings.GEOAPIFY_ROUTING["MATRIX_MAX_PAIRS"])
    while waiting and not _is_certain(done, limit, waiting[0].upper):
        if requests == MAX_REQUESTS:
            ranking, unresolved, waiting = Ranking.LIMITED, waiting, []
            _set_state(unresolved, CommuteState.NOT_CHECKED, mode)
            break
        batch, waiting = waiting[:size], waiting[size:]
        commutes = worker_commutes(worker.user, [candidate.id for candidate in batch], transport=transport)
        failure, missing = None, []
        for candidate, commute in zip(batch, commutes):
            if commute.status is CommuteStatus.NOT_ALLOWED:
                continue  # closed, or no longer of an accepted employer
            candidate.view = scoring.view(commute, mode, radius_km)
            if commute.status in ANSWERS:
                candidate.commute = commute
                done.append(candidate)
            else:
                failure = failure or commute.status
                missing.append(candidate)
        # Answers from the cache cost nothing, so they do not count towards the limit.
        requests += any(commute.status in ANSWERS and not commute.from_cache for commute in commutes)
        if failure:
            ranking = Ranking.INTERRUPTED
            if failure in ALWAYS_UNKNOWN and not any(candidate.commute for candidate in done):
                ranking = Ranking.WITHOUT_COMMUTE
            # Never asked again in this call. The others would fail for the same reason.
            _set_state(waiting, scoring.state_of(failure), mode)
            unresolved, waiting = missing + waiting, []

    done, changed = _still_valid(done, mode)
    if changed:
        ranking = Ranking.INTERRUPTED
        unresolved = unresolved + changed

    verified = sorted(
        (_road_match(candidate) for candidate in done if _is_recommended(candidate)),
        key=lambda road: (-road.final_score, road.match.job.id))
    others = sorted(
        (_road_match(candidate) for candidate in done + unresolved
         if candidate.view.state is not CommuteState.VERIFIED),
        key=lambda road: (-road.score_without_commute, road.match.job.id))
    return RoadRecommendations(
        ranking,
        0 if ranking is Ranking.WITHOUT_COMMUTE else sum(
            len(verified) < limit or candidate.upper >= verified[limit - 1].final_score for candidate in unresolved),
        verified[:limit], others[:limit],
    )


def _is_certain(done, limit, upper):
    """Whether no job with this bound, or a lower one, can be among the best."""

    scores = sorted((_final_score(candidate) for candidate in done if _is_recommended(candidate)), reverse=True)
    return len(scores) >= limit and scores[limit - 1] > upper


def _is_recommended(candidate):
    return candidate.view.state is CommuteState.VERIFIED and candidate.view.radius != "outside"


def _set_state(candidates, state, mode):
    for candidate in candidates:
        candidate.view = CommuteView(state, mode)


def _still_valid(done, mode):
    """Check all answers once more. Return the valid candidates and those that changed meanwhile."""

    answered = [candidate for candidate in done if candidate.commute]
    valid, changed = [candidate for candidate in done if not candidate.commute], []
    for candidate, reason in zip(answered, recheck([candidate.commute for candidate in answered])):
        if reason is None:
            valid.append(candidate)
        elif reason is not CommuteStatus.NOT_ALLOWED:
            candidate.view = CommuteView(scoring.state_of(reason), mode)
            changed.append(candidate)
    return valid, changed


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


def _road_match(candidate):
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
