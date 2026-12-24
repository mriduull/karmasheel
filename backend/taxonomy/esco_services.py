"""Indexed ESCO retrieval and conservative local-taxonomy mapping services."""

from django.db.models import Count, Max, Q

from .models import (
    EscoDatasetRelease,
    EscoOccupation,
    EscoOccupationSkillRelation,
    EscoSkill,
    EscoSkillLabel,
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


_preferred_index = None  # (signature, {normalized preferred label: {skill pk}})


def reset_preferred_index():
    """Forget the loaded labels. Test-only helper."""
    global _preferred_index
    _preferred_index = None


def _preferred_labels(release):
    """Normalized preferred labels of ``release``, read once per process.

    They have no normalized column to query. Only ``import_esco`` changes them, in one
    transaction that also updates ``imported_at``, so a new import reloads them.
    """
    global _preferred_index
    skills = EscoSkill.objects.filter(release=release)
    counts = skills.aggregate(count=Count("pk"), last=Max("pk"))
    signature = (release.pk, release.version, release.imported_at, counts["count"], counts["last"])
    loaded = _preferred_index
    if loaded is None or loaded[0] != signature:
        labels = {}
        for pk, label in skills.order_by().values_list("pk", "preferred_label"):
            labels.setdefault(preprocess_skill_phrase(label), set()).add(pk)
        loaded = _preferred_index = (signature, labels)
    return loaded[1]


def latest_esco_release():
    return EscoDatasetRelease.objects.order_by("-version").first()


def exact_esco_concepts(names):
    """Map each normalized name to every ESCO skill of the latest release that has it.

    Preferred, alternative and hidden labels count alike. There is no result limit, so
    a single match is the only one. Alternative labels are stored normalized and indexed.
    """
    wanted = {preprocess_skill_phrase(name) for name in names} - {""}
    release = latest_esco_release() if wanted else None
    if release is None:
        return {}
    preferred = _preferred_labels(release)
    found = {name: set(preferred[name]) for name in wanted if name in preferred}
    for pk, name in EscoSkillLabel.objects.filter(
        skill__release=release, normalized_label__in=wanted,
    ).values_list("skill_id", "normalized_label"):
        found.setdefault(name, set()).add(pk)
    records = EscoSkill.objects.select_related("release").in_bulk({pk for pks in found.values() for pk in pks})
    return {name: [records[pk] for pk in sorted(pks) if pk in records] for name, pks in found.items()}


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
