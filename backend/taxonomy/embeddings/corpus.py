"""Read-only occupational embedding corpus construction.

Builds three logical, separately-indexable corpora directly from existing
database records - local :class:`~taxonomy.models.SkillTag` concepts, ESCO
skills, and ESCO occupations. This module never writes to the database,
never creates taxonomy records or ESCO mappings, and never reads evaluation
expected answers or model predictions.

Each concept (a local skill, an ESCO skill, or an ESCO occupation) becomes
one or more *passages* - the canonical label, each existing alias/alternative
label, and each non-blank description field - sharing one stable
``concept_id``. Passages are indexed and searched independently; retrieval
then aggregates by ``concept_id`` using the *maximum* similarity across a
concept's passages (see ``taxonomy.embeddings.index``). This deliberately
avoids two biases a single concatenated document would introduce:

- concatenating many alt labels into one truncated blob, which would bury
  or drop later aliases once the model's 512-token limit is hit; and
- rewarding concepts with many aliases just for having more chances to
  match (sum/mean pooling would do this; max pooling does not).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

CORPUS_DOCUMENT_VERSION = "corpus-doc-v1"

LOCAL_SKILL = "local_skill"
ESCO_SKILL = "esco_skill"
ESCO_OCCUPATION = "esco_occupation"

LABEL = "label"
ALIAS = "alias"
HIDDEN_ALIAS = "hidden_alias"
DESCRIPTION = "description"


@dataclass(frozen=True)
class CorpusDocument:
    """One indexable passage belonging to one concept.

    ``concept_id`` is stable within a database/ESCO release and is what
    retrieval results are aggregated and reported by - never the passage
    row itself, which is an implementation detail of how the concept was
    represented for embedding.
    """

    concept_id: str
    concept_type: str
    passage_kind: str
    text: str
    display_name: str
    source_pk: int
    source_uri: str = ""
    context: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _clean(value) -> str:
    return " ".join(str(value or "").split())


def build_local_skill_corpus() -> list[CorpusDocument]:
    """Build passages for every active local SkillTag.

    Reads :class:`~taxonomy.models.SkillTag`, its subcategory/category, and
    its :class:`~taxonomy.models.SkillAlias` rows (English, Romanized Nepali and
    Nepali) exactly as already stored - no new aliases are added.
    """

    from taxonomy.models import SkillTag

    documents: list[CorpusDocument] = []
    skills = (
        SkillTag.objects.filter(is_active=True)
        .select_related("subcategory__category")
        .prefetch_related("aliases")
        .order_by("id")
    )
    for skill in skills:
        concept_id = f"{LOCAL_SKILL}:{skill.pk}"
        context = f"{skill.subcategory.category.name} / {skill.subcategory.name}"
        name = _clean(skill.name)
        if name:
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=LOCAL_SKILL,
                    passage_kind=LABEL,
                    text=name,
                    display_name=skill.name,
                    source_pk=skill.pk,
                    context=context,
                )
            )
        for alias in skill.aliases.all():
            phrase = _clean(alias.phrase)
            if not phrase:
                continue
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=LOCAL_SKILL,
                    passage_kind=ALIAS,
                    text=phrase,
                    display_name=skill.name,
                    source_pk=skill.pk,
                    context=context,
                )
            )
    return documents


def _description_passages(*fields: str) -> list[str]:
    seen: set[str] = set()
    passages: list[str] = []
    for field in fields:
        text = _clean(field)
        if text and text not in seen:
            seen.add(text)
            passages.append(text)
    return passages


def build_esco_skill_corpus(release=None) -> list[CorpusDocument]:
    """Build passages for every ESCO skill in ``release`` (latest if omitted).

    Reads :class:`~taxonomy.models.EscoSkill` and its
    :class:`~taxonomy.models.EscoSkillLabel` (alternative and hidden)
    rows, exactly as imported by ``import_esco`` - no new labels are added.
    """

    from taxonomy.models import EscoDatasetRelease, EscoSkill

    release = release or EscoDatasetRelease.objects.order_by("-version").first()
    documents: list[CorpusDocument] = []
    if release is None:
        return documents

    skills = (
        EscoSkill.objects.filter(release=release)
        .prefetch_related("labels")
        .order_by("id")
    )
    for skill in skills:
        concept_id = f"{ESCO_SKILL}:{skill.pk}"
        context = skill.skill_type or ""
        label = _clean(skill.preferred_label)
        if label:
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=ESCO_SKILL,
                    passage_kind=LABEL,
                    text=label,
                    display_name=skill.preferred_label,
                    source_pk=skill.pk,
                    source_uri=skill.concept_uri,
                    context=context,
                )
            )
        for alt_label in skill.labels.all():
            phrase = _clean(alt_label.label)
            if not phrase:
                continue
            kind = ALIAS if alt_label.kind == "alternative" else HIDDEN_ALIAS
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=ESCO_SKILL,
                    passage_kind=kind,
                    text=phrase,
                    display_name=skill.preferred_label,
                    source_pk=skill.pk,
                    source_uri=skill.concept_uri,
                    context=context,
                )
            )
        for text in _description_passages(skill.definition, skill.description, skill.scope_note):
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=ESCO_SKILL,
                    passage_kind=DESCRIPTION,
                    text=text,
                    display_name=skill.preferred_label,
                    source_pk=skill.pk,
                    source_uri=skill.concept_uri,
                    context=context,
                )
            )
    return documents


def build_esco_occupation_corpus(release=None) -> list[CorpusDocument]:
    """Build passages for every ESCO occupation in ``release`` (latest if omitted).

    Reads :class:`~taxonomy.models.EscoOccupation` and its
    :class:`~taxonomy.models.EscoOccupationLabel` rows exactly as imported.
    """

    from taxonomy.models import EscoDatasetRelease, EscoOccupation

    release = release or EscoDatasetRelease.objects.order_by("-version").first()
    documents: list[CorpusDocument] = []
    if release is None:
        return documents

    occupations = (
        EscoOccupation.objects.filter(release=release)
        .select_related("isco_group")
        .prefetch_related("labels")
        .order_by("id")
    )
    for occupation in occupations:
        concept_id = f"{ESCO_OCCUPATION}:{occupation.pk}"
        context = occupation.isco_group.preferred_label if occupation.isco_group_id else ""
        label = _clean(occupation.preferred_label)
        if label:
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=ESCO_OCCUPATION,
                    passage_kind=LABEL,
                    text=label,
                    display_name=occupation.preferred_label,
                    source_pk=occupation.pk,
                    source_uri=occupation.concept_uri,
                    context=context,
                )
            )
        for alt_label in occupation.labels.all():
            phrase = _clean(alt_label.label)
            if not phrase:
                continue
            kind = ALIAS if alt_label.kind == "alternative" else HIDDEN_ALIAS
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=ESCO_OCCUPATION,
                    passage_kind=kind,
                    text=phrase,
                    display_name=occupation.preferred_label,
                    source_pk=occupation.pk,
                    source_uri=occupation.concept_uri,
                    context=context,
                )
            )
        for text in _description_passages(
            occupation.definition, occupation.description, occupation.scope_note
        ):
            documents.append(
                CorpusDocument(
                    concept_id=concept_id,
                    concept_type=ESCO_OCCUPATION,
                    passage_kind=DESCRIPTION,
                    text=text,
                    display_name=occupation.preferred_label,
                    source_pk=occupation.pk,
                    source_uri=occupation.concept_uri,
                    context=context,
                )
            )
    return documents


CORPUS_BUILDERS = {
    LOCAL_SKILL: build_local_skill_corpus,
    ESCO_SKILL: build_esco_skill_corpus,
    ESCO_OCCUPATION: build_esco_occupation_corpus,
}


def corpus_content_hash(documents: list[CorpusDocument]) -> str:
    """Deterministic hash of a corpus's content, for stale-index detection.

    Order-independent (sorted by concept_id/passage_kind/text) so that an
    unrelated queryset ordering change doesn't spuriously invalidate an
    index whose actual content is unchanged.
    """

    return hash_content_rows(
        (doc.concept_id, doc.passage_kind, doc.text, doc.source_uri)
        for doc in documents
    )


def hash_content_rows(rows) -> str:
    """Hash ``(concept_id, passage_kind, text, source_uri)`` rows, in any order."""

    canonical = sorted(rows)
    payload = json.dumps(canonical, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
