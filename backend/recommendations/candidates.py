"""Recommended workers for a job. See docs/ROAD_MATCHING_INTEGRATION.md, section 5.

Who is listed, every score and the order depend on nothing about places. The commute is
one separate word, added after the list is final.
"""

from dataclasses import dataclass

from jobs.services import filter_candidate_workers_for_job

from .commute_labels import commute_labels
from .commute_scoring import other_points, score_without_commute
from .services import (
    RecommendationResult, calculate_employer_reliability_score, calculate_reciprocal_preference_score,
    evaluate_match,
)

WORKABLE, NOT_CONFIRMED = "workable", "not_confirmed"


@dataclass(frozen=True, slots=True)
class CandidateMatch:
    """One worker, as an employer may see them. Not a final match score: it ignores the commute."""

    match: RecommendationResult  # its values about places are neutral; never show them
    non_commute_compatibility: float
    worker_side_suitability: float
    reciprocal_preference_score: float
    commute: str = NOT_CONFIRMED


def recommend_candidates(job, limit, *, transport=None):
    """The best ``limit`` workers for this job of a verified employer.

    Must not be called inside a transaction. ``transport`` replaces the network in tests.
    """

    ranked = rank_candidates(job)[:limit]
    labels = commute_labels(job, [candidate.match.worker for candidate in ranked], transport=transport)
    return [
        CandidateMatch(
            candidate.match, candidate.non_commute_compatibility, candidate.worker_side_suitability,
            candidate.reciprocal_preference_score,
            WORKABLE if labels[candidate.match.worker.pk] else NOT_CONFIRMED)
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
