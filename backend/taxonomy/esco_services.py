"""Indexed ESCO retrieval and conservative local-taxonomy mapping services."""

from django.db.models import Q

from .models import (
    EscoOccupation,
    EscoOccupationSkillRelation,
    EscoSkill,
    LocalSkillEscoMapping,
)
from .services import preprocess_skill_phrase


def search_esco_occupations(query, *, release=None, limit=20):
    normalized = preprocess_skill_phrase(query)
    if not normalized or limit <= 0:
        return EscoOccupation.objects.none()
    queryset = EscoOccupation.objects.filter(
        Q(preferred_label__icontains=normalized)
        | Q(labels__normalized_label__icontains=normalized)
    ).select_related("release", "isco_group").distinct()
    if release is not None:
        queryset = queryset.filter(release=release)
    return queryset.order_by("preferred_label")[:limit]


def search_esco_skills(query, *, release=None, limit=20):
    normalized = preprocess_skill_phrase(query)
    if not normalized or limit <= 0:
        return EscoSkill.objects.none()
    queryset = EscoSkill.objects.filter(
        Q(preferred_label__icontains=normalized)
        | Q(labels__normalized_label__icontains=normalized)
    ).select_related("release").distinct()
    if release is not None:
        queryset = queryset.filter(release=release)
    return queryset.order_by("preferred_label")[:limit]


def skills_for_occupation(occupation, *, relation_type=None):
    queryset = EscoOccupationSkillRelation.objects.filter(
        occupation=occupation
    ).select_related("skill")
    if relation_type is not None:
        queryset = queryset.filter(relation_type=relation_type)
    return queryset.order_by("relation_type", "skill__preferred_label")


def occupations_for_skill(skill, *, relation_type=None):
    queryset = EscoOccupationSkillRelation.objects.filter(skill=skill).select_related(
        "occupation", "occupation__isco_group"
    )
    if relation_type is not None:
        queryset = queryset.filter(relation_type=relation_type)
    return queryset.order_by("relation_type", "occupation__preferred_label")


def approved_esco_skills_for_local_skill(local_skill):
    return EscoSkill.objects.filter(
        local_mappings__local_skill=local_skill,
        local_mappings__status=LocalSkillEscoMapping.Status.APPROVED,
    ).order_by("preferred_label")
