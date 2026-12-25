from django.conf import settings
from rest_framework import serializers

from .models import Category, SkillTag, Subcategory
from .services import preprocess_skill_phrase


class SkillPhraseField(serializers.CharField):
    """Reject invisible or punctuation-only inputs before they can replace skills."""

    def __init__(self, **kwargs):
        super().__init__(max_length=150, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        normalized = preprocess_skill_phrase(value)
        if not normalized or not any(char.isalpha() for char in normalized):
            raise serializers.ValidationError("Enter a skill containing at least one letter.")
        if len(normalized) > self.max_length:
            raise serializers.ValidationError("The normalized skill exceeds 150 characters.")
        return value


class JobTaxonomyInferenceRequestSerializer(serializers.Serializer):
    """Bound public inference input before running taxonomy-wide matching."""

    title = serializers.CharField(max_length=150, allow_blank=True, default="")
    description = serializers.CharField(max_length=5000, allow_blank=True, default="")
    required_skills = serializers.ListField(
        child=SkillPhraseField(),
        max_length=20,
        allow_empty=True,
        default=list,
    )
    preferred_skills = serializers.ListField(
        child=SkillPhraseField(),
        max_length=20,
        allow_empty=True,
        default=list,
    )


class OccupationalTextAnalysisRequestSerializer(serializers.Serializer):
    text = serializers.CharField(trim_whitespace=True)
    context = serializers.ChoiceField(choices=("worker", "job"), default="worker")
    privacy_confirmed = serializers.BooleanField()

    def validate_text(self, value):
        if len(value) > settings.GEMINI_NLP["MAX_INPUT_CHARS"]:
            raise serializers.ValidationError(
                f"Enter no more than {settings.GEMINI_NLP['MAX_INPUT_CHARS']} characters."
            )
        return value

    def validate_privacy_confirmed(self, value):
        if not value:
            raise serializers.ValidationError(
                "Confirm that the preview contains no names, contact details, exact addresses, employer identities, or confidential information."
            )
        return value


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]


class SubcategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Subcategory
        fields = ["id", "name", "category"]


class SkillTagSerializer(serializers.ModelSerializer):
    class Meta:
        model = SkillTag
        fields = ["id", "name", "subcategory"]


class SkillTagTreeSerializer(serializers.ModelSerializer):
    """Nested skill representation for the taxonomy tree endpoint.

    Deliberately excludes is_active/created_at and any admin-review
    fields (SkillAlias, UnmatchedSkillTerm) - the tree is a public,
    onboarding-facing view of standardized skills only.
    """

    class Meta:
        model = SkillTag
        fields = ["id", "name"]


class SubcategoryTreeSerializer(serializers.ModelSerializer):
    skills = SkillTagTreeSerializer(many=True, read_only=True)

    class Meta:
        model = Subcategory
        fields = ["id", "name", "skills"]


class CategoryTreeSerializer(serializers.ModelSerializer):
    subcategories = SubcategoryTreeSerializer(many=True, read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "subcategories"]
