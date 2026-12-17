"""Hybrid deterministic + Gemini multilingual occupational normalization."""

import re

from .esco_services import search_esco_occupations, search_esco_skills
from .gemini_provider import GeminiProvider, GeminiProviderError
from .models import SkillTag
from .nlp_schemas import MultilingualExtraction
from .services import normalize_skill_phrase, preprocess_skill_phrase

EMAIL_RE = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?977[- ]?)?9\d{9}(?!\d)")


class UnsafePersonalDataError(ValueError):
    pass


def validate_privacy_input(text):
    if EMAIL_RE.search(text) or PHONE_RE.search(text):
        raise UnsafePersonalDataError(
            "Remove phone numbers and email addresses before AI processing."
        )


def _empty_extraction():
    return MultilingualExtraction(language="unknown")


def _serialize_local(skill, method, phrase):
    return {
        "id": skill.pk,
        "name": skill.name,
        "category": skill.subcategory.category.name,
        "subcategory": skill.subcategory.name,
        "method": method,
        "input_phrase": phrase,
    }


def _serialize_esco(concept, phrase, *, relation="equivalent"):
    return {
        "concept_uri": concept.concept_uri,
        "preferred_label": concept.preferred_label,
        "input_phrase": phrase,
        "relation": relation,
    }


def _deterministic_phrases(text):
    normalized = preprocess_skill_phrase(text)
    matches = []
    if not normalized:
        return matches
    skills = SkillTag.objects.filter(is_active=True).select_related("subcategory__category").prefetch_related("aliases")
    for skill in skills:
        phrases = [skill.name, *(alias.phrase for alias in skill.aliases.all())]
        for phrase in phrases:
            candidate = preprocess_skill_phrase(phrase)
            if candidate and re.search(rf"(?<!\w){re.escape(candidate)}(?!\w)", normalized):
                matches.append(_serialize_local(skill, "exact_text", phrase))
                break
    return matches


def _exact_esco_candidates(candidates, phrase):
    normalized = preprocess_skill_phrase(phrase)
    exact = []
    for candidate in candidates:
        labels = [candidate.preferred_label]
        if hasattr(candidate, "labels"):
            labels.extend(candidate.labels.values_list("label", flat=True))
        if any(preprocess_skill_phrase(label) == normalized for label in labels):
            exact.append(candidate)
    return exact


def analyze_occupational_text(text, *, context="worker", provider=None):
    text = (text or "").strip()
    if not text:
        raise ValueError("Text cannot be empty.")
    validate_privacy_input(text)
    provider = provider or GeminiProvider()
    deterministic = _deterministic_phrases(text)
    provider_error = None
    try:
        extraction = provider.extract(text, context=context)
    except GeminiProviderError as exc:
        extraction = _empty_extraction()
        provider_error = exc.code

    local_matches = {item["id"]: item for item in deterministic}
    esco_skills = []
    unresolved = list(extraction.unresolved_terms)
    negated = []

    for item in extraction.skills:
        if item.negated:
            negated.append(item.model_dump())
            result = normalize_skill_phrase(item.normalized_english, record_unmatched=False)
            if result.skill is not None:
                local_matches.pop(result.skill.pk, None)
            continue
        result = normalize_skill_phrase(item.normalized_english, record_unmatched=False)
        if result.skill is not None:
            local_matches[result.skill.pk] = _serialize_local(
                result.skill, result.method, item.phrase
            ) | {"requirement": item.requirement, "evidence": item.evidence}
            continue

        candidates = list(search_esco_skills(item.normalized_english, limit=5))
        exact = _exact_esco_candidates(candidates, item.normalized_english)
        selected = exact[0] if len(exact) == 1 else None
        relation = "equivalent"
        if selected is None and candidates:
            try:
                choice = provider.disambiguate(
                    item.phrase,
                    [{"identifier": c.concept_uri, "label": c.preferred_label} for c in candidates],
                    context=context,
                )
                allowed = {candidate.concept_uri: candidate for candidate in candidates}
                selected = allowed.get(choice.selected_identifier)
                relation = choice.relation
            except GeminiProviderError:
                selected = None
        if selected is not None:
            esco_skills.append(
                _serialize_esco(selected, item.phrase, relation=relation)
                | {"requirement": item.requirement, "evidence": item.evidence}
            )
        else:
            unresolved.append(item.phrase)

    occupations = []
    for item in extraction.occupations:
        candidates = list(search_esco_occupations(item.normalized_english, limit=5))
        exact = _exact_esco_candidates(candidates, item.normalized_english)
        selected = exact[0] if len(exact) == 1 else None
        if selected is None and candidates:
            try:
                choice = provider.disambiguate(
                    item.phrase,
                    [{"identifier": c.concept_uri, "label": c.preferred_label} for c in candidates],
                    context=context,
                )
                selected = {c.concept_uri: c for c in candidates}.get(choice.selected_identifier)
            except GeminiProviderError:
                selected = None
        occupations.append({
            **item.model_dump(),
            "concept": _serialize_esco(selected, item.phrase) if selected else None,
            "candidates": [_serialize_esco(c, item.phrase, relation="candidate") for c in candidates],
        })

    return {
        "language": extraction.language,
        "provider_used": provider_error is None,
        "provider_error": provider_error,
        "extracted_skills": [item.model_dump() for item in extraction.skills],
        "extracted_occupations": [item.model_dump() for item in extraction.occupations],
        "local_skill_suggestions": list(local_matches.values()),
        "esco_skill_suggestions": esco_skills,
        "occupation_suggestions": occupations,
        "experience": [item.model_dump() for item in extraction.experience],
        "qualifications": [item.model_dump() for item in extraction.qualifications],
        "negated_skills": negated,
        "unresolved_terms": list(dict.fromkeys(unresolved)),
        "requires_confirmation": True,
    }
