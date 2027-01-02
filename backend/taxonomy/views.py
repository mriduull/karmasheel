from django.db.models import Prefetch
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.api_messages import message

from .models import Category, SkillTag, Subcategory
from .serializers import (
    CategorySerializer,
    CategoryTreeSerializer,
    JobTaxonomyInferenceRequestSerializer,
    OccupationalTextAnalysisRequestSerializer,
    SkillTagSerializer,
    SubcategorySerializer,
)
from .nlp_services import UnsafePersonalDataError, analyze_occupational_text
from .services import (
    SkillMatcher,
    normalize_skill_phrase,
    preprocess_skill_phrase,
)
from .translations import with_nepali_names


def _parse_int_query_param(request, name):
    """Return the int value of a query param, or None if absent.

    Raises a DRF ValidationError (400) if the param is present but not
    a valid integer, rather than letting the ORM raise on execution.
    """
    value = request.query_params.get(name)
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
        if not 1 <= parsed <= 2**63 - 1:
            raise ValueError
        return parsed
    except (TypeError, ValueError):
        raise ValidationError({name: message("filter_id_invalid")})


class CategoryListView(generics.ListAPIView):
    """Public read-only list of all categories, alphabetical by name."""

    serializer_class = CategorySerializer
    permission_classes = [AllowAny]
    queryset = Category.objects.order_by("name")


class SubcategoryListView(generics.ListAPIView):
    """Public read-only list of subcategories, optionally filtered by
    ?category=<category_id>, alphabetical by name."""

    serializer_class = SubcategorySerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        queryset = Subcategory.objects.order_by("name", "id")
        category_id = _parse_int_query_param(self.request, "category")
        if category_id is not None:
            queryset = queryset.filter(category_id=category_id)
        return queryset


class SkillTagListView(generics.ListAPIView):
    """Public read-only list of active standardized skills, optionally
    filtered by ?subcategory=<subcategory_id> and/or ?search=<text>,
    alphabetical by name."""

    serializer_class = SkillTagSerializer
    permission_classes = [AllowAny]
    throttle_scope = "skill_search"

    def get_queryset(self):
        queryset = SkillTag.objects.filter(is_active=True).order_by("name", "id")

        subcategory_id = _parse_int_query_param(self.request, "subcategory")
        if subcategory_id is not None:
            queryset = queryset.filter(subcategory_id=subcategory_id)

        search = self.request.query_params.get("search")
        if search:
            if len(search) > 150:
                raise ValidationError({"search": message("search_too_long")})
            return SkillMatcher().search(search, subcategory_id=subcategory_id)

        return queryset


class TaxonomyTreeView(generics.ListAPIView):
    """Public read-only nested tree of categories -> subcategories ->
    active standardized skills, each level alphabetical by name.

    Uses Prefetch so the whole tree is fetched in three queries total,
    regardless of tree size.
    """

    serializer_class = CategoryTreeSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        skills_queryset = SkillTag.objects.filter(is_active=True).order_by(
            "name", "id"
        )
        subcategories_queryset = Subcategory.objects.order_by(
            "name", "id"
        ).prefetch_related(Prefetch("skills", queryset=skills_queryset))
        return Category.objects.order_by("name").prefetch_related(
            Prefetch("subcategories", queryset=subcategories_queryset)
        )


class JobTaxonomyInferenceView(APIView):
    """Infer the best category/subcategory from job text and skill phrases.

    This is side-effect free: unlike profile/job saves, unmatched phrases are
    never recorded for admin review here. Explicit skill chips are weighted
    more heavily than title/description text because they are cleaner intent
    signals from the employer.
    """

    permission_classes = [AllowAny]
    throttle_scope = "skill_inference"

    def post(self, request):
        request_serializer = JobTaxonomyInferenceRequestSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        request_data = request_serializer.validated_data

        required_skills = request_data["required_skills"]
        preferred_skills = request_data["preferred_skills"]
        title = request_data["title"]
        description = request_data["description"]

        matcher = SkillMatcher()
        scores = {}
        matched_terms = []
        suggested_terms = []

        def serialize_term(skill, term, source, method, confidence, suggestions, *, confident):
            subcategory = skill.subcategory
            return {
                "term": term,
                "source": source,
                "skill_id": skill.id,
                "skill_name": skill.name,
                "skill_name_ne": skill.name_ne,
                "subcategory": subcategory.id,
                "subcategory_name": subcategory.name,
                "subcategory_name_ne": subcategory.name_ne,
                "category": subcategory.category_id,
                "category_name": subcategory.category.name,
                "category_name_ne": subcategory.category.name_ne,
                "confidence": round(confidence, 2),
                "method": method,
                "suggestions": [
                    {
                        "id": candidate.id,
                        "name": candidate.name,
                        "name_ne": candidate.name_ne,
                        "subcategory": candidate.subcategory.name,
                        "subcategory_ne": candidate.subcategory.name_ne,
                        "category": candidate.subcategory.category.name,
                        "category_ne": candidate.subcategory.category.name_ne,
                        "confidence": round(score, 2),
                    }
                    for candidate, score in suggestions
                ],
                "is_confident_match": confident,
            }

        for phrases, source, weight in (
            (required_skills, "required_skill", 3),
            (preferred_skills, "preferred_skill", 2),
        ):
            for phrase in phrases:
                result = normalize_skill_phrase(phrase, matcher=matcher, record_unmatched=False)
                choices = matcher.suggestions(phrase)
                if result.skill is not None:
                    skill = result.skill
                    scores[skill.subcategory] = scores.get(skill.subcategory, 0) + weight
                    matched_terms.append(serialize_term(
                        skill, phrase, source, result.method, result.confidence, choices,
                        confident=True,
                    ))
                elif choices:
                    # Ties and partial overlaps are useful for human selection.
                    # They never vote for a category or assign a skill.
                    skill, score = choices[0]
                    suggested_terms.append(serialize_term(
                        skill, phrase, source, result.method, score, choices, confident=False,
                    ))

        normalized_text = preprocess_skill_phrase(f"{title} {description}")
        if normalized_text:
            for skill, label, method in matcher.text_matches(normalized_text):
                scores[skill.subcategory] = scores.get(skill.subcategory, 0) + 1
                matched_terms.append(serialize_term(
                    skill, label, "job_text", method, 100, [], confident=True,
                ))
            for label in matcher.shared_labels_in(normalized_text):
                choices = matcher.suggestions(label)
                if choices:
                    suggested_terms.append(serialize_term(
                        choices[0][0], label, "job_text", "unmatched", choices[0][1], choices, confident=False,
                    ))

        if not scores:
            return Response(
                {
                    "category": None,
                    "category_name": None,
                    "category_name_ne": None,
                    "subcategory": None,
                    "subcategory_name": None,
                    "subcategory_name_ne": None,
                    "matched_terms": [],
                    "suggested_terms": suggested_terms,
                    "confidence": 0,
                }
            )

        best_subcategory = max(scores, key=scores.get)
        total_score = sum(scores.values())

        return Response(
            {
                "category": best_subcategory.category_id,
                "category_name": best_subcategory.category.name,
                "category_name_ne": best_subcategory.category.name_ne,
                "subcategory": best_subcategory.id,
                "subcategory_name": best_subcategory.name,
                "subcategory_name_ne": best_subcategory.name_ne,
                "matched_terms": matched_terms,
                "suggested_terms": suggested_terms,
                "confidence": round((scores[best_subcategory] / total_score) * 100, 2),
            }
        )


class OccupationalTextAnalysisView(APIView):
    """Analyze bounded occupational text without persisting model suggestions."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "skill_analysis"

    def post(self, request):
        serializer = OccupationalTextAnalysisRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            values = serializer.validated_data.copy()
            values.pop("privacy_confirmed")
            result = analyze_occupational_text(**values)
        except UnsafePersonalDataError as exc:
            raise ValidationError({"text": message("analysis_personal_details")}) from exc
        except ValueError as exc:
            raise ValidationError({"text": str(exc)}) from exc
        return Response(with_nepali_names(result))
