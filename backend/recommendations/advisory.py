"""Week 5 opportunity-advisory service.

Reuses the Week 4 recommendation engine (`evaluate_match` and
`filter_candidate_jobs_for_worker`) rather than recomputing any scoring
itself. A "near miss" is a job whose `final_match_score` for a worker
falls in a configurable, inclusive range (`NEAR_MISS_MIN_SCORE` -
`NEAR_MISS_MAX_SCORE`) - close enough that a worker could plausibly reach
it, but not already a good match. The advisory then ranks the required
skills missing across those near-miss jobs, so a worker knows what to
learn next to open up the most opportunities.

With ``ROAD_MATCHING_ENABLED``, ``build_road_advisory`` is used instead: the same advice from
the lookups of ``ranking.py``, without a straight line (docs/ROAD_MATCHING_INTEGRATION.md, section 6).
"""

from dataclasses import dataclass, field

from django.conf import settings

from config.api_messages import message, skill_reference

from .commute_scoring import CommuteState
from .ranking import Ranking, RoadMatch, check_jobs, is_recommended, road_match
from .services import evaluate_match, filter_candidate_jobs_for_worker

MAX_SUGGESTED_SKILLS = 3


def _settings():
    return settings.RECOMMENDATION_SETTINGS


def is_near_miss_score(final_score):
    """Whether `final_score` falls in the configured inclusive near-miss
    range."""

    weights = _settings()
    return weights["NEAR_MISS_MIN_SCORE"] <= final_score <= weights["NEAR_MISS_MAX_SCORE"]


def find_near_miss_jobs(worker_profile):
    """Ranked `RecommendationResult`s for jobs that are a near miss for
    `worker_profile`, using the same candidate pool and scoring as the
    Week 4 worker-to-job recommendation endpoint."""

    jobs = filter_candidate_jobs_for_worker(worker_profile)
    results = [evaluate_match(worker_profile, job, direction="worker_to_job") for job in jobs]
    near_misses = [result for result in results if is_near_miss_score(result.final_score)]
    near_misses.sort(key=lambda result: (-result.final_score, result.job.id))
    return near_misses


@dataclass
class MissingSkillAdvisory:
    skill: object  # taxonomy.SkillTag
    missing_frequency: int
    required_frequency: int
    reason: str
    job_ids: list = field(default_factory=list)


def rank_missing_skills(near_miss_results, reason_code="advisory_learn_skill"):
    """Required skills missing across `near_miss_results`, ranked by how
    many near-miss jobs would open up if learned.

    Sort order: `missing_frequency` (how many near-miss jobs are missing
    this skill) descending, then `required_frequency` (how many near-miss
    jobs require this skill at all, matched or not - a broader demand
    signal) descending, then the skill's id and name for a fully
    deterministic tie-break.
    """

    missing_frequency = {}
    required_frequency = {}
    job_ids_by_skill = {}
    skills_by_id = {}

    for result in near_miss_results:
        required_ids = {skill.id for skill in result.skill.matched_required_skills}
        required_ids |= {skill.id for skill in result.skill.missing_required_skills}

        for skill in result.skill.missing_required_skills:
            skills_by_id[skill.id] = skill
            missing_frequency[skill.id] = missing_frequency.get(skill.id, 0) + 1
            job_ids_by_skill.setdefault(skill.id, []).append(result.job.id)

        for skill_id in required_ids:
            required_frequency[skill_id] = required_frequency.get(skill_id, 0) + 1

    ranked_ids = sorted(
        missing_frequency,
        key=lambda skill_id: (
            -missing_frequency[skill_id],
            -required_frequency.get(skill_id, 0),
            skill_id,
        ),
    )

    return [
        MissingSkillAdvisory(
            skill=skills_by_id[skill_id],
            missing_frequency=missing_frequency[skill_id],
            required_frequency=required_frequency.get(skill_id, 0),
            reason=message(
                reason_code,
                skill=skill_reference(skills_by_id[skill_id]),
                count=missing_frequency[skill_id],
            ),
            job_ids=job_ids_by_skill[skill_id],
        )
        for skill_id in ranked_ids
    ]


@dataclass
class OpportunityAdvisory:
    near_miss_jobs: list
    missing_skills: list


def build_opportunity_advisory(worker_profile):
    near_miss_jobs = find_near_miss_jobs(worker_profile)
    missing_skills = rank_missing_skills(near_miss_jobs)[:MAX_SUGGESTED_SKILLS]
    return OpportunityAdvisory(near_miss_jobs=near_miss_jobs, missing_skills=missing_skills)


@dataclass(frozen=True, slots=True)
class RoadNearMiss:
    """``road`` as in recommendations. Its commute is known only in the verified list."""

    road: RoadMatch
    # The final score is in the near-miss range however long the way is.
    score_certain: bool


@dataclass(slots=True)
class RoadMissingSkill:
    advisory: MissingSkillAdvisory  # its numbers are for both lists together
    verified_count: int
    not_verified_count: int


@dataclass(slots=True)
class RoadOpportunityAdvisory:
    ranking: Ranking  # here: whether all near misses are known
    not_checked: int  # jobs that a lookup could still add or remove
    outside_radius: int  # measured, and outside the worker's radius. They are not listed
    verified: list[RoadNearMiss]
    not_verified: list[RoadNearMiss]
    missing_skills: list[RoadMissingSkill]


def build_road_advisory(worker_profile, *, transport=None):
    """Near misses by road, those with an unknown commute apart from the others.

    Asks for exactly what the recommendations ask for. A job that was not looked up, because it
    cannot be among the best ones, often still has a certain place here.
    """

    checked = check_jobs(
        worker_profile, _settings()["DEFAULT_RESULT_LIMIT"], transport=transport)
    verified = [
        RoadNearMiss(road, True) for road in map(road_match, filter(is_recommended, checked.done))
        if is_near_miss_score(road.final_score)
    ]
    outside = sum(candidate.view.state is CommuteState.VERIFIED for candidate in checked.done) - sum(
        map(is_recommended, checked.done))

    not_verified, not_checked = [], len(checked.reasons)
    open_ones = {id(candidate) for candidate in checked.skipped + checked.unresolved}
    for candidate in checked.done + checked.unknown + checked.unresolved + checked.skipped:
        if candidate.view.state is CommuteState.VERIFIED:
            continue
        # Bounds of what is not measured. They say nothing about a job that has changed.
        measurable = candidate.commute is None and candidate.id not in checked.reasons
        if measurable and candidate.upper < _settings()["NEAR_MISS_MIN_SCORE"]:
            continue
        certain = measurable and (
            candidate.points >= _settings()["NEAR_MISS_MIN_SCORE"]
            and candidate.upper <= _settings()["NEAR_MISS_MAX_SCORE"])
        if id(candidate) in open_ones and candidate.id not in checked.reasons and not (
                certain and candidate.radius_km is None):
            not_checked += 1  # its score or its radius is open
        road = road_match(candidate)
        if certain or is_near_miss_score(road.score_without_commute):
            not_verified.append(RoadNearMiss(road, certain))
    verified.sort(key=lambda near: (-near.road.final_score, near.road.match.job.id))
    not_verified.sort(key=lambda near: (-near.road.score_without_commute, near.road.match.job.id))

    ranking = checked.ranking
    if ranking is Ranking.COMPLETE and not_checked:
        ranking = Ranking.LIMITED
    partly = ranking in (Ranking.LIMITED, Ranking.INTERRUPTED)
    skills = rank_missing_skills(
        [near.road.match for near in verified + not_verified],
        "advisory_learn_skill_checked" if partly else "advisory_learn_skill",
    )[:MAX_SUGGESTED_SKILLS]
    known = {near.road.match.job.id for near in verified}
    return RoadOpportunityAdvisory(ranking, not_checked, outside, verified, not_verified, [
        RoadMissingSkill(skill, len(known.intersection(skill.job_ids)), len(set(skill.job_ids) - known))
        for skill in skills
    ])
