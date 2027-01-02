import math
from functools import cached_property

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from config.api_messages import message, skill_reference
from profiles.models import WorkerProfile
from profiles.serializers import SkillTagSummarySerializer
from recommendations.browsing import MAX_KM
from taxonomy.serializers import SkillPhraseField
from taxonomy.services import (
    SkillMatcher,
    normalize_skill_phrase,
    normalize_skill_phrases,
    preprocess_skill_phrase,
    record_skill_for_review,
)

from .models import JobPost


def _skills_by_name(skills):
    return [skill_reference(skill) for skill in sorted(skills, key=lambda skill: skill.name)]


def _unique_skill_names(skills):
    """One reference per name. A name that several skills share has no id,
    because it does not stand for one of them."""
    by_name = {}
    for skill in _skills_by_name(set(skills)):
        by_name.setdefault(skill["name"], []).append(skill)
    return [same[0] if len(same) == 1 else {"name": name} for name, same in by_name.items()]


class JobPostSerializer(serializers.ModelSerializer):
    """Retrieve/create/update serializer for a job post.

    Required and preferred skills are set indirectly through
    `required_skills_input` / `preferred_skills_input` - lists of raw
    phrases (either a standardized skill name or a free-text/aliased
    phrase) resolved via the Week 2 skill-normalization service, kept
    strictly separate per input list. Phrases that cannot be confidently
    matched are surfaced back rather than silently dropped.
    """

    required_skills = SkillTagSummarySerializer(many=True, read_only=True)
    preferred_skills = SkillTagSummarySerializer(many=True, read_only=True)

    required_skills_input = serializers.ListField(
        child=SkillPhraseField(),
        max_length=20,
        write_only=True,
        required=False,
    )

    preferred_skills_input = serializers.ListField(
        child=SkillPhraseField(),
        max_length=20,
        write_only=True,
        required=False,
    )

    required_skills_review_input = serializers.ListField(
        child=SkillPhraseField(),
        max_length=20,
        write_only=True,
        required=False,
    )
    preferred_skills_review_input = serializers.ListField(
        child=SkillPhraseField(),
        max_length=20,
        write_only=True,
        required=False,
    )

    unmatched_required_terms = serializers.SerializerMethodField()
    unmatched_preferred_terms = serializers.SerializerMethodField()
    required_skill_matches = serializers.SerializerMethodField()
    preferred_skill_matches = serializers.SerializerMethodField()

    category_name = serializers.CharField(source="category.name", read_only=True)
    subcategory_name = serializers.CharField(source="subcategory.name", read_only=True)
    category_name_ne = serializers.CharField(source="category.name_ne", read_only=True)
    subcategory_name_ne = serializers.CharField(source="subcategory.name_ne", read_only=True)
    employer_name = serializers.SerializerMethodField()
    # The public job page also shows this response to the owner, so it must keep
    # every field of PublicJobPostSerializer.
    employer_verification_status = serializers.CharField(
        source="employer.verification_status", read_only=True
    )

    class Meta:
        model = JobPost
        fields = (
            "id",
            "title",
            "category",
            "category_name",
            "category_name_ne",
            "subcategory",
            "subcategory_name",
            "subcategory_name_ne",
            "employer_name",
            "employer_verification_status",
            "required_skills",
            "preferred_skills",
            "required_skills_input",
            "preferred_skills_input",
            "required_skills_review_input",
            "preferred_skills_review_input",
            "unmatched_required_terms",
            "unmatched_preferred_terms",
            "required_skill_matches",
            "preferred_skill_matches",
            "description",
            "address",
            "latitude",
            "longitude",
            "required_experience_years",
            "wage_type",
            "wage_amount",
            "work_type",
            "scheduled_datetime",
            "duration_days",
            "number_of_workers_required",
            "application_deadline",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def get_employer_name(self, instance):
        return instance.employer.organization_name or instance.employer.user.get_display_name()

    def get_unmatched_required_terms(self, instance):
        return getattr(self, "_unmatched_required_terms", [])

    def get_unmatched_preferred_terms(self, instance):
        return getattr(self, "_unmatched_preferred_terms", [])

    def get_required_skill_matches(self, instance):
        return getattr(self, "_required_skill_matches", [])

    def get_preferred_skill_matches(self, instance):
        return getattr(self, "_preferred_skill_matches", [])

    @cached_property
    def skill_matcher(self):
        return SkillMatcher()

    def _skill_match_summary(self, phrase, result):
        suggestions = []
        if result.method != "exact_name":
            candidate = result.skill or result.candidate
            subcategory_id = candidate.subcategory_id if candidate is not None else None
            for skill, confidence in self.skill_matcher.suggestions(
                phrase,
                limit=5,
                subcategory_id=subcategory_id,
            ):
                suggestion = dict(SkillTagSummarySerializer(skill).data)
                suggestion["confidence"] = round(confidence, 2)
                suggestions.append(suggestion)

        return {
            "input_term": phrase,
            "method": result.method,
            "confidence": round(result.confidence, 2),
            "matched_skill": (
                SkillTagSummarySerializer(result.skill).data
                if result.skill is not None
                else None
            ),
            "matched_skill_was_selected": result.skill is not None,
            "suggestions": suggestions,
        }

    def validate(self, attrs):
        category = attrs.get("category") or getattr(self.instance, "category", None)
        subcategory = attrs.get("subcategory") or getattr(self.instance, "subcategory", None)

        scheduled_datetime = (
            attrs["scheduled_datetime"]
            if "scheduled_datetime" in attrs
            else getattr(self.instance, "scheduled_datetime", None)
        )
        application_deadline = (
            attrs["application_deadline"]
            if "application_deadline" in attrs
            else getattr(self.instance, "application_deadline", None)
        )

        if (
            scheduled_datetime is not None
            and application_deadline is not None
            and application_deadline >= scheduled_datetime
        ):
            raise serializers.ValidationError(
                {
                    "application_deadline": (
                        message("job_deadline_after_start")
                    )
                }
            )

        if category and subcategory and subcategory.category_id != category.id:
            raise serializers.ValidationError(
                {"subcategory": message("job_subcategory_mismatch")}
            )

        skill_input_fields = (
            ("required_skills_input", "required_skills"),
            ("preferred_skills_input", "preferred_skills"),
        )
        skill_errors = {}
        final_skills = {}

        for input_field, relation_name in skill_input_fields:
            if input_field in attrs:
                # Serializer validation must remain free of database side
                # effects. Unmatched terms are recorded only after every
                # field has validated and the job is actually being saved.
                # Phrases sent for review are never assigned to the job.
                reviewed = {
                    preprocess_skill_phrase(phrase)
                    for phrase in attrs.get(f"{relation_name}_review_input", [])
                }
                matched, _ = normalize_skill_phrases(
                    [p for p in attrs[input_field] if preprocess_skill_phrase(p) not in reviewed],
                    record_unmatched=False,
                    matcher=self.skill_matcher,
                )
                final_skills[relation_name] = set(matched)
                invalid_skills = [
                    skill for skill in matched if subcategory and skill.subcategory_id != subcategory.id
                ]

                if invalid_skills:
                    skill_errors[input_field] = message(
                        "job_skills_outside_subcategory", skills=_unique_skill_names(invalid_skills)
                    )
                    continue
            elif self.instance is not None and subcategory is not None:
                # Changing a job's subcategory without replacing its skills
                # must not leave previously normalized skills attached to the
                # wrong taxonomy branch.
                if getattr(self.instance, relation_name).exclude(
                    subcategory_id=subcategory.id
                ).exists():
                    skill_errors[input_field] = message("job_skills_need_replacing")

        if final_skills and not skill_errors:
            for _, relation_name in skill_input_fields:
                if relation_name not in final_skills:
                    final_skills[relation_name] = (
                        set(getattr(self.instance, relation_name).all()) if self.instance else set()
                    )
            conflicts = final_skills["required_skills"] & final_skills["preferred_skills"]
            if conflicts:
                field = next(f for f in ("preferred_skills_input", "required_skills_input") if f in attrs)
                skill_errors[field] = message(
                    "job_skills_in_both_lists", skills=_skills_by_name(conflicts)
                )

        if skill_errors:
            raise serializers.ValidationError(skill_errors)

        return attrs

    def validate_application_deadline(self, value):
        if value is not None and value <= timezone.now():
            raise serializers.ValidationError(message("job_deadline_past"))

        return value

    def validate_status(self, value):
        if self.instance is not None and self.instance.status == JobPost.Status.CLOSED and value == JobPost.Status.ACTIVE:
            raise serializers.ValidationError(message("job_reopen_not_allowed"))

        return value

    def _resolve_skill_input(self, phrases, review_phrases, *, user):
        review_phrases = review_phrases or []
        reviewed = {preprocess_skill_phrase(phrase) for phrase in review_phrases}
        matched = []
        unmatched = []
        matches = []

        for phrase in phrases or []:
            is_reviewed = preprocess_skill_phrase(phrase) in reviewed
            result = normalize_skill_phrase(
                phrase,
                user=user,
                record_unmatched=not is_reviewed,
                matcher=self.skill_matcher,
            )
            matches.append(self._skill_match_summary(phrase, result))
            if result.skill is not None and not is_reviewed:
                matched.append(result.skill)
            else:
                unmatched.append(phrase)

        recorded = set()
        for phrase in review_phrases:
            normalized = preprocess_skill_phrase(phrase)
            if not normalized or normalized in recorded:
                continue
            record_skill_for_review(phrase, user=user, matcher=self.skill_matcher)
            recorded.add(normalized)
            if normalized not in {preprocess_skill_phrase(term) for term in unmatched}:
                unmatched.append(phrase)

        return matched, unmatched, matches

    def _apply_skill_inputs(
        self,
        instance,
        required_input,
        preferred_input,
        required_review_input=None,
        preferred_review_input=None,
    ):
        request = self.context.get("request")
        user = request.user if request else None

        self._unmatched_required_terms = []
        self._unmatched_preferred_terms = []
        self._required_skill_matches = []
        self._preferred_skill_matches = []

        if required_input is not None or required_review_input is not None:
            matched, unmatched, matches = self._resolve_skill_input(
                required_input or [], required_review_input, user=user
            )
            instance.required_skills.set(matched)
            self._unmatched_required_terms = unmatched
            self._required_skill_matches = matches

        if preferred_input is not None or preferred_review_input is not None:
            matched, unmatched, matches = self._resolve_skill_input(
                preferred_input or [], preferred_review_input, user=user
            )
            instance.preferred_skills.set(matched)
            self._unmatched_preferred_terms = unmatched
            self._preferred_skill_matches = matches

    @transaction.atomic
    def create(self, validated_data):
        required_input = validated_data.pop("required_skills_input", None)
        preferred_input = validated_data.pop("preferred_skills_input", None)
        required_review_input = validated_data.pop("required_skills_review_input", None)
        preferred_review_input = validated_data.pop("preferred_skills_review_input", None)
        instance = super().create(validated_data)
        self._apply_skill_inputs(
            instance,
            required_input,
            preferred_input,
            required_review_input,
            preferred_review_input,
        )
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        required_input = validated_data.pop("required_skills_input", None)
        preferred_input = validated_data.pop("preferred_skills_input", None)
        required_review_input = validated_data.pop("required_skills_review_input", None)
        preferred_review_input = validated_data.pop("preferred_skills_review_input", None)
        instance = super().update(instance, validated_data)
        self._apply_skill_inputs(
            instance,
            required_input,
            preferred_input,
            required_review_input,
            preferred_review_input,
        )
        return instance


class WorkerCandidateSerializer(serializers.ModelSerializer):
    """Privacy-safe worker summary for a verified employer's own job.

    Exact worker address and coordinates are matching inputs, not candidate
    directory fields. They are deliberately omitted so browsing candidates
    cannot be used to collect workers' precise locations. The travel radius is
    left out as well, because it tells something about them.
    """

    username = serializers.CharField(source="user.get_public_username", read_only=True)
    display_name = serializers.CharField(source="user.get_display_name", read_only=True)
    skills = SkillTagSummarySerializer(many=True, read_only=True)

    class Meta:
        model = WorkerProfile
        fields = (
            "id",
            "username",
            "display_name",
            "experience_years",
            "is_available",
            "expected_wage",
            "skills",
        )
        read_only_fields = fields


class PublicJobPostSerializer(serializers.ModelSerializer):
    """Read-only, public-safe representation of a job post for anonymous
    browsing (GET /api/jobs/browse/ and GET /api/jobs/<id>/ on an active
    job). Deliberately excludes employer contact details, PAN/VAT number,
    internal verification records, applications and worker information -
    none of that is reachable through this serializer's fields at all."""

    required_skills = SkillTagSummarySerializer(many=True, read_only=True)
    preferred_skills = SkillTagSummarySerializer(many=True, read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    subcategory_name = serializers.CharField(source="subcategory.name", read_only=True)
    category_name_ne = serializers.CharField(source="category.name_ne", read_only=True)
    subcategory_name_ne = serializers.CharField(source="subcategory.name_ne", read_only=True)
    employer_name = serializers.SerializerMethodField()
    employer_verification_status = serializers.CharField(
        source="employer.verification_status", read_only=True
    )

    class Meta:
        model = JobPost
        fields = (
            "id",
            "title",
            "description",
            "category",
            "category_name",
            "category_name_ne",
            "subcategory",
            "subcategory_name",
            "subcategory_name_ne",
            "employer_name",
            "employer_verification_status",
            "required_skills",
            "preferred_skills",
            "address",
            "latitude",
            "longitude",
            "required_experience_years",
            "wage_type",
            "wage_amount",
            "work_type",
            "scheduled_datetime",
            "duration_days",
            "number_of_workers_required",
            "application_deadline",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_employer_name(self, instance):
        return instance.employer.organization_name or "Employer"


class _Number(serializers.FloatField):
    """Without NaN, infinity, and ``true`` for 1."""

    def to_internal_value(self, data):
        if isinstance(data, bool):
            self.fail("invalid")
        try:
            value = super().to_internal_value(data)
        except OverflowError:
            self.fail("invalid")
        if not math.isfinite(value):
            self.fail("invalid")
        return value


class RoadBrowseRequestSerializer(serializers.Serializer):
    """One search from an entered place. Nothing of it is stored, and errors never repeat the place."""

    latitude = _Number(min_value=-90, max_value=90)
    longitude = _Number(min_value=-180, max_value=180)
    # Every way that a profile can have. Those without routes are answered, not replaced.
    mode = serializers.ChoiceField(choices=WorkerProfile.TransportPreference.choices)
    max_distance_km = _Number(min_value=0, max_value=MAX_KM)
    category = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    subcategory = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    work_type = serializers.ChoiceField(choices=JobPost.WorkType.choices, required=False, allow_null=True)
