"""Read-only serializers for the Week 4 recommendation endpoints.

Every recommendation is served straight off a
``recommendations.services.RecommendationResult`` dataclass rather than
a persisted model - it is computed fresh on each request.
"""

from rest_framework import serializers

from config.api_messages import reference
from jobs.serializers import PublicJobPostSerializer
from profiles.serializers import SkillTagSummarySerializer


class MessageReferenceField(serializers.Field):
    """The code and parameters of a sentence that is also sent in English."""

    def __init__(self, **kwargs):
        super().__init__(read_only=True, **kwargs)

    def to_representation(self, value):
        return reference(value)


class SkillScoreSerializer(serializers.Serializer):
    skill_score = serializers.FloatField()
    required_skill_coverage = serializers.FloatField()
    cosine_similarity_score = serializers.FloatField()
    matched_required_skills = SkillTagSummarySerializer(many=True)
    missing_required_skills = SkillTagSummarySerializer(many=True)
    matched_preferred_skills = SkillTagSummarySerializer(many=True)


class RecommendedJobSerializer(serializers.Serializer):
    """Public-safe job summary - no employer contact details or PAN/VAT."""

    id = serializers.IntegerField()
    title = serializers.CharField()
    category_name = serializers.CharField(source="category.name")
    subcategory_name = serializers.CharField(source="subcategory.name")
    category_name_ne = serializers.CharField(source="category.name_ne")
    subcategory_name_ne = serializers.CharField(source="subcategory.name_ne")
    employer_name = serializers.SerializerMethodField()
    address = serializers.CharField()
    required_experience_years = serializers.IntegerField()
    wage_type = serializers.CharField()
    wage_amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    work_type = serializers.CharField()
    status = serializers.CharField()

    def get_employer_name(self, job):
        return job.employer.organization_name or "Employer"


class RecommendedWorkerSerializer(serializers.Serializer):
    """Restricted worker summary for an employer's candidate view - no
    phone number, exact address, coordinates, or other private contact
    details, and nothing about places at all."""

    id = serializers.IntegerField()
    username = serializers.CharField(source="user.get_public_username")
    display_name = serializers.CharField(source="user.get_display_name")
    experience_years = serializers.IntegerField()
    is_available = serializers.BooleanField()
    expected_wage = serializers.DecimalField(max_digits=10, decimal_places=2, allow_null=True)
    skills = SkillTagSummarySerializer(many=True)


class _BaseRecommendationSerializer(serializers.Serializer):
    final_score = serializers.FloatField()
    skill = SkillScoreSerializer()
    distance_km = serializers.FloatField(allow_null=True)
    distance_score = serializers.FloatField(allow_null=True)
    experience_score = serializers.FloatField()
    availability_preference_score = serializers.FloatField()
    availability_sub_scores = serializers.DictField()
    reliability_verification_score = serializers.FloatField()
    reliability_sub_scores = serializers.DictField()
    employer_side_suitability = serializers.FloatField()
    worker_side_suitability = serializers.FloatField()
    reciprocal_preference_score = serializers.FloatField()
    reasons = serializers.ListField(child=serializers.CharField())
    warnings = serializers.ListField(child=serializers.CharField())
    # In the same order as the sentences above; see docs/API_MESSAGES.md.
    reason_codes = serializers.ListField(source="reasons", child=MessageReferenceField())
    warning_codes = serializers.ListField(source="warnings", child=MessageReferenceField())


class JobRecommendationSerializer(_BaseRecommendationSerializer):
    """One ranked job recommendation for a worker."""

    job = RecommendedJobSerializer()


class CommuteViewSerializer(serializers.Serializer):
    """A commute of the worker who asks. Never for an employer."""

    state = serializers.CharField()
    mode = serializers.CharField()
    confidence = serializers.CharField(allow_null=True)
    radius = serializers.CharField(allow_null=True)
    distance_km = serializers.SerializerMethodField()
    # An estimate without traffic, for information only.
    duration_minutes = serializers.SerializerMethodField()

    def get_distance_km(self, view):
        return None if view.distance_km is None else round(view.distance_km, 2)

    def get_duration_minutes(self, view):
        return None if view.duration_seconds is None else round(view.duration_seconds / 60)


class RoadJobRecommendationSerializer(serializers.Serializer):
    """One job for a worker, by road. The names that ``JobRecommendationSerializer`` has as
    well mean the same, but are ``null`` if they need a commute that is not verified."""

    job = RecommendedJobSerializer(source="match.job")
    commute = CommuteViewSerializer()
    score_basis = serializers.SerializerMethodField()
    final_score = serializers.FloatField(allow_null=True)
    score_without_commute = serializers.FloatField()
    score_range = serializers.ListField(child=serializers.FloatField())
    skill = SkillScoreSerializer(source="match.skill")
    experience_score = serializers.FloatField(source="match.experience_score")
    wage_compatibility_score = serializers.FloatField(
        source="match.availability_sub_scores.wage_compatibility_score")
    distance_score = serializers.FloatField(allow_null=True)
    travel_radius_compatibility_score = serializers.FloatField(source="travel_radius_score", allow_null=True)
    availability_preference_score = serializers.FloatField(allow_null=True)
    reliability_verification_score = serializers.FloatField(source="match.reliability_verification_score")
    reliability_sub_scores = serializers.DictField(source="match.reliability_sub_scores")
    # The last two use the commute only if ``score_basis`` says so.
    employer_side_suitability = serializers.FloatField(source="match.employer_side_suitability")
    worker_side_suitability = serializers.FloatField()
    reciprocal_preference_score = serializers.FloatField()
    reasons = serializers.ListField(source="match.reasons", child=serializers.CharField())
    warnings = serializers.ListField(source="match.warnings", child=serializers.CharField())
    reason_codes = serializers.ListField(source="match.reasons", child=MessageReferenceField())
    warning_codes = serializers.ListField(source="match.warnings", child=MessageReferenceField())

    def get_score_basis(self, road):
        return "without_commute" if road.final_score is None else "with_commute"


class RoadRecommendationsSerializer(serializers.Serializer):
    ranking = serializers.CharField()
    not_checked = serializers.IntegerField()
    verified = RoadJobRecommendationSerializer(many=True)
    not_verified = RoadJobRecommendationSerializer(many=True)


class CandidateReliabilitySerializer(serializers.Serializer):
    contact_verified = serializers.BooleanField()
    profile_completeness = serializers.FloatField()  # without address, place and radius
    base_reliability_score = serializers.FloatField()
    average_rating = serializers.FloatField(allow_null=True)
    rating_count = serializers.IntegerField()
    rating_score = serializers.FloatField(allow_null=True)
    rating_history_weight = serializers.FloatField()
    completed_job_count = serializers.IntegerField()
    completed_job_bonus = serializers.FloatField()


class CandidateRecommendationSerializer(serializers.Serializer):
    """One worker for an employer. A fixed list of fields on purpose: nothing here may
    depend on a place, except ``commute``, which only the worker decides. There is no
    ``final_score``, which only the worker sees."""

    worker = RecommendedWorkerSerializer(source="match.worker")
    non_commute_compatibility = serializers.FloatField()
    commute = serializers.CharField()  # confirmed or not_confirmed; information only
    skill = SkillScoreSerializer(source="match.skill")
    experience_score = serializers.FloatField(source="match.experience_score")
    wage_compatibility_score = serializers.FloatField(
        source="match.availability_sub_scores.wage_compatibility_score")
    reliability_verification_score = serializers.FloatField(source="match.reliability_verification_score")
    reliability_sub_scores = CandidateReliabilitySerializer(source="match.reliability_sub_scores")
    # Mutual fit, all without the commute.
    employer_side_suitability = serializers.FloatField(source="match.employer_side_suitability")
    worker_side_suitability = serializers.FloatField()
    reciprocal_preference_score = serializers.FloatField()
    reasons = serializers.ListField(source="match.reasons", child=serializers.CharField())
    warnings = serializers.ListField(source="match.warnings", child=serializers.CharField())
    reason_codes = serializers.ListField(source="match.reasons", child=MessageReferenceField())
    warning_codes = serializers.ListField(source="match.warnings", child=MessageReferenceField())


class NearMissJobSerializer(_BaseRecommendationSerializer):
    """One near-miss job recommendation, as returned by the Week 5
    opportunity-advisory endpoint."""

    job = RecommendedJobSerializer()


class MissingSkillAdvisorySerializer(serializers.Serializer):
    """One ranked missing-skill suggestion, with how many near-miss jobs
    it would help unlock."""

    skill = SkillTagSummarySerializer()
    missing_frequency = serializers.IntegerField()
    required_frequency = serializers.IntegerField()
    reason = serializers.CharField()
    reason_code = MessageReferenceField(source="reason")
    job_ids = serializers.ListField(child=serializers.IntegerField())


class OpportunityAdvisorySerializer(serializers.Serializer):
    near_miss_jobs = NearMissJobSerializer(many=True)
    missing_skills = MissingSkillAdvisorySerializer(many=True)


class RoadNearMissSerializer(RoadJobRecommendationSerializer):
    """The same fields, and ``score_certain``."""

    def to_representation(self, near):
        return {**super().to_representation(near.road), "score_certain": near.score_certain}


class RoadMissingSkillSerializer(serializers.Serializer):
    """As in ``MissingSkillAdvisorySerializer``. ``missing_frequency`` is the sum of both counts."""

    verified_count = serializers.IntegerField()
    not_verified_count = serializers.IntegerField()

    def to_representation(self, skill):
        return {**MissingSkillAdvisorySerializer(skill.advisory).data, **super().to_representation(skill)}


class RoadOpportunityAdvisorySerializer(serializers.Serializer):
    ranking = serializers.CharField()
    not_checked = serializers.IntegerField()
    outside_radius = serializers.IntegerField()
    verified = RoadNearMissSerializer(many=True)
    not_verified = RoadNearMissSerializer(many=True)
    missing_skills = RoadMissingSkillSerializer(many=True)


class BrowsedJobSerializer(serializers.Serializer):
    job = PublicJobPostSerializer()
    commute = CommuteViewSerializer()


class RoadBrowseSerializer(serializers.Serializer):
    """Never repeats the place that was entered."""

    ranking = serializers.CharField()
    not_checked = serializers.IntegerField()
    outside_radius = serializers.IntegerField()
    retry_after_seconds = serializers.IntegerField(allow_null=True)
    verified = BrowsedJobSerializer(many=True)
    not_verified = BrowsedJobSerializer(many=True)
