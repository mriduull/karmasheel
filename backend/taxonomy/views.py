from django.db.models import Prefetch
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Category, SkillAlias, SkillTag, Subcategory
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
    get_similar_skill_suggestions,
    normalize_skill_phrase,
    preprocess_skill_phrase,
)


def _parse_int_query_param(request, name):
    """Return the int value of a query param, or None if absent.

    Raises a DRF ValidationError (400) if the param is present but not
    a valid integer, rather than letting the ORM raise on execution.
    """
    value = request.query_params.get(name)
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError({name: "Must be an integer."})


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

    def get_queryset(self):
        queryset = SkillTag.objects.filter(is_active=True).order_by("name", "id")

        subcategory_id = _parse_int_query_param(self.request, "subcategory")
        if subcategory_id is not None:
            queryset = queryset.filter(subcategory_id=subcategory_id)

        search = self.request.query_params.get("search")
        if search:
            queryset = queryset.filter(name__icontains=search)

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

    def post(self, request):
        request_serializer = JobTaxonomyInferenceRequestSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        request_data = request_serializer.validated_data

        required_skills = request_data["required_skills"]
        preferred_skills = request_data["preferred_skills"]
        title = request_data["title"]
        description = request_data["description"]

        scores = {}
        matched_terms = []
        suggested_terms = []

        def serialize_term(skill, term, source, result, *, is_confident_match):
            subcategory = skill.subcategory
            suggestions = []
            if result.method != "exact_name":
                for suggested_skill, suggestion_confidence in get_similar_skill_suggestions(
                    term,
                    limit=5,
                ):
                    suggestions.append(
                        {
                            "id": suggested_skill.id,
                            "name": suggested_skill.name,
                            "subcategory": str(suggested_skill.subcategory),
                            "confidence": round(suggestion_confidence, 2),
                        }
                    )
            return {
                "term": term,
                "source": source,
                "skill_id": skill.id,
                "skill_name": skill.name,
                "subcategory": subcategory.id,
                "subcategory_name": subcategory.name,
                "category": subcategory.category_id,
                "category_name": subcategory.category.name,
                "confidence": round(result.confidence, 2),
                "method": result.method,
                "suggestions": suggestions,
                "is_confident_match": is_confident_match,
            }

        def add_score(skill, weight, term, source, result):
            subcategory = skill.subcategory
            scores[subcategory.id] = scores.get(subcategory.id, 0) + weight
            matched_terms.append(serialize_term(skill, term, source, result, is_confident_match=True))

        def add_tentative_suggestion(term, source, result):
            if result.candidate is None:
                return
            ranked = get_similar_skill_suggestions(term, limit=2)
            if not ranked:
                return
            top_score = ranked[0][1]
            runner_up_score = ranked[1][1] if len(ranked) > 1 else 0.0
            # A tentative candidate is only useful when it is reasonably
            # close and clearly ahead of the next option. It never affects
            # automatic category selection; the employer must confirm it.
            if top_score < 75 or top_score - runner_up_score < 5:
                return
            suggested_terms.append(
                serialize_term(
                    result.candidate,
                    term,
                    source,
                    result,
                    is_confident_match=False,
                )
            )

        for phrase in required_skills:
            result = normalize_skill_phrase(phrase, record_unmatched=False)
            if result.skill is not None:
                add_score(result.skill, 3, phrase, "required_skill", result)
            else:
                add_tentative_suggestion(phrase, "required_skill", result)

        for phrase in preferred_skills:
            result = normalize_skill_phrase(phrase, record_unmatched=False)
            if result.skill is not None:
                add_score(result.skill, 2, phrase, "preferred_skill", result)
            else:
                add_tentative_suggestion(phrase, "preferred_skill", result)

        normalized_text = preprocess_skill_phrase(f"{title} {description}")
        if normalized_text:
            skills = SkillTag.objects.filter(is_active=True).select_related("subcategory__category")
            for skill in skills:
                normalized_name = preprocess_skill_phrase(skill.name)
                if normalized_name and normalized_name in normalized_text:
                    result = normalize_skill_phrase(skill.name, record_unmatched=False)
                    add_score(skill, 1, skill.name, "job_text", result)

            aliases = SkillAlias.objects.filter(skill__is_active=True).select_related(
                "skill__subcategory__category"
            )
            for alias in aliases:
                normalized_alias = preprocess_skill_phrase(alias.phrase)
                if normalized_alias and normalized_alias in normalized_text:
                    result = normalize_skill_phrase(alias.phrase, record_unmatched=False)
                    add_score(alias.skill, 1, alias.phrase, "job_text", result)

        if not scores:
            return Response(
                {
                    "category": None,
                    "category_name": None,
                    "subcategory": None,
                    "subcategory_name": None,
                    "matched_terms": [],
                    "suggested_terms": suggested_terms,
                    "confidence": 0,
                }
            )

        best_subcategory_id = max(scores, key=scores.get)
        best_subcategory = Subcategory.objects.select_related("category").get(pk=best_subcategory_id)
        total_score = sum(scores.values())

        return Response(
            {
                "category": best_subcategory.category_id,
                "category_name": best_subcategory.category.name,
                "subcategory": best_subcategory.id,
                "subcategory_name": best_subcategory.name,
                "matched_terms": matched_terms,
                "suggested_terms": suggested_terms,
                "confidence": round((scores[best_subcategory_id] / total_score) * 100, 2),
            }
        )


class OccupationalTextAnalysisView(APIView):
    """Analyze bounded occupational text without persisting model suggestions."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = OccupationalTextAnalysisRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            values = serializer.validated_data.copy()
            values.pop("privacy_confirmed")
            result = analyze_occupational_text(**values)
        except UnsafePersonalDataError as exc:
            raise ValidationError({"text": str(exc)}) from exc
        except ValueError as exc:
            raise ValidationError({"text": str(exc)}) from exc
        return Response(result)
