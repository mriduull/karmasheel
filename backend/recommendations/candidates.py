"""Recommended workers for a job. See docs/ROAD_MATCHING_INTEGRATION.md, section 5.

Who is listed, every score and the order depend on nothing about places. The commute is
one separate word, added after the list is final: whether the worker has confirmed it for
this job. No commute is looked up here, and nothing about routing is read.
"""

from dataclasses import dataclass

from django.core.exceptions import PermissionDenied

from applications.commute_confirmations import confirmed_workers
from jobs.services import filter_candidate_workers_for_job

from .commute_scoring import other_points, score_without_commute
from .services import (
    RecommendationResult, calculate_employer_reliability_score, calculate_reciprocal_preference_score,
    evaluate_match,
)

CONFIRMED, NOT_CONFIRMED = "confirmed", "not_confirmed"


@dataclass(frozen=True, slots=True)
class CandidateMatch:
    """One worker, as an employer may see them. Not a final match score: it ignores the commute."""

    match: RecommendationResult  # its values about places are neutral; never show them
    non_commute_compatibility: float
    worker_side_suitability: float
    reciprocal_preference_score: float
    commute: str = NOT_CONFIRMED


def recommend_candidates(job, limit, viewer):
    """The best ``limit`` workers for this job, for the user of its verified employer.

    ``PermissionDenied`` if ``viewer`` is not that any more when the list is ready. That is not
    the same as an empty set of confirmations, and then nobody may be listed.
    """

    ranked = rank_candidates(job)[:limit]
    confirmed = confirmed_workers(job, [candidate.match.worker.pk for candidate in ranked], viewer)
    if confirmed is None:
        raise PermissionDenied
    return [
        CandidateMatch(
            candidate.match, candidate.non_commute_compatibility, candidate.worker_side_suitability,
            candidate.reciprocal_preference_score,
            CONFIRMED if candidate.match.worker.pk in confirmed else NOT_CONFIRMED)
        for candidate in ranked
    ]


def rank_candidates(job):
    """All candidates in order. Looks nothing up."""

    reliability, _ = calculate_employer_reliability_score(job.employer)
    candidates = []
    for worker in filter_candidate_workers_for_job(job):
        match = evaluate_match(worker, job, direction="job_to_worker", use_places=False)
        worker_side = round((match.availability_sub_scores["wage_compatibility_score"] + reliability) / 2, 2)
        candidates.append(CandidateMatch(
            match, score_without_commute(other_points(match)), worker_side,
            calculate_reciprocal_preference_score(match.employer_side_suitability, worker_side)))
    return sorted(candidates, key=lambda candidate: (-candidate.non_commute_compatibility, candidate.match.worker.pk))
