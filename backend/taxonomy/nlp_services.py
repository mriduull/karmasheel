"""Hybrid deterministic + provider-independent occupational normalization."""

import re
from contextlib import nullcontext

from django.conf import settings

from .esco_services import search_esco_occupations, search_esco_skills
from .contextual_validation import (
    LEARNING_RE, clause_bounds, classify_occupation, classify_skill, esco_safety,
    is_negated, predicate_scope, validate_experience, validate_qualification,
)
from .gemini_provider import GeminiProvider
from .nlp_provider import NLPProviderError
from .models import SkillTag
from .nlp_schemas import MultilingualExtraction
from .services import normalize_skill_phrase, preprocess_skill_phrase

EMAIL_RE = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?977[- ]?)?9\d{9}(?!\d)")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
ADDRESS_RE = re.compile(
    r"\b(?:ward(?:\s+no\.?)?|street|road|tole|municipality|district)\s*[:#-]?\s*\d+",
    re.IGNORECASE,
)
AMBIGUITY_RE = re.compile(
    r"\b(?:not\s+sure|maybe|perhaps|ali\s*ali|aliali)\b|अलिअलि|सायद",
    re.IGNORECASE,
)


class UnsafePersonalDataError(ValueError):
    pass


def validate_privacy_input(text):
    if EMAIL_RE.search(text) or PHONE_RE.search(text) or URL_RE.search(text) or ADDRESS_RE.search(text):
        raise UnsafePersonalDataError(
            "Remove contact details, links, and exact address information before AI processing."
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
        **esco_safety(relation),
    }


def _claim_status(text, start, end):
    """Conservatively classify the clause around a deterministic phrase match."""
    clause_start, clause_end = clause_bounds(text, start, end)
    clause = text[clause_start:clause_end]
    scope_start, scope_end = predicate_scope(text, start, end)
    if is_negated(text, scope_start, scope_end):
        return "negated"
    if LEARNING_RE.search(clause):
        return "learning_interest"
    if AMBIGUITY_RE.search(clause):
        return "ambiguous"
    return "positive"


def _deterministic_phrases(text):
    source_text = text
    normalized = preprocess_skill_phrase(text)
    matches = []
    if not normalized:
        return matches, []
    suppressed = []
    skills = SkillTag.objects.filter(is_active=True).select_related("subcategory__category").prefetch_related("aliases")
    for skill in skills:
        phrases = [skill.name, *(alias.phrase for alias in skill.aliases.all())]
        for phrase in phrases:
            candidate = preprocess_skill_phrase(phrase)
            occurrence = re.search(rf"(?<!\w){re.escape(candidate)}(?!\w)", normalized)
            if not occurrence:
                continue
            source_folded = source_text.casefold()
            source_occurrence = re.search(re.escape(str(phrase).casefold()), source_folded)
            if source_occurrence is None:
                source_occurrence = re.search(re.escape(candidate.casefold()), source_folded)
            if source_occurrence is not None:
                status = _claim_status(source_folded, source_occurrence.start(), source_occurrence.end())
            elif is_negated(source_text):
                status = "negated"
            elif AMBIGUITY_RE.search(source_text):
                status = "ambiguous"
            else:
                status = "positive"
            if status == "positive":
                matches.append(_serialize_local(skill, "exact_text", phrase))
                break
            suppressed.append({"id": skill.pk, "name": skill.name, "phrase": phrase, "status": status})
        if any(item["id"] == skill.pk for item in matches):
            suppressed = [item for item in suppressed if item["id"] != skill.pk]
    unique_suppressed = {item["id"]: item for item in suppressed}
    return matches, list(unique_suppressed.values())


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


def get_nlp_provider(name=None, **kwargs):
    """Construct only the explicitly selected provider; never auto-fallback."""
    selected = (name or settings.NLP_PROVIDER).strip().lower()
    if selected == "gemini":
        return GeminiProvider(**kwargs)
    if selected == "groq":
        from .groq_provider import GroqProvider
        return GroqProvider(**kwargs)
    raise ValueError(f"Unsupported NLP provider: {selected}")


def analyze_occupational_text(text, *, context="worker", provider=None):
    provider = provider or get_nlp_provider()
    scope = provider.analysis_scope(2) if hasattr(provider, "analysis_scope") else nullcontext()
    with scope:
        return _analyze_occupational_text(text, context=context, provider=provider)


def _suggested_requirement(item, assertion_type):
    """Prefer the validated requirement over the provider's raw label, which
    clients use to choose between required and preferred skills."""
    return {
        "required_job_skill": "required", "preferred_job_skill": "preferred",
    }.get(assertion_type, item.requirement)


def _analyze_occupational_text(text, *, context="worker", provider=None):
    text = (text or "").strip()
    if not text:
        raise ValueError("Text cannot be empty.")
    validate_privacy_input(text)
    deterministic, deterministic_suppressed = _deterministic_phrases(text)
    provider_error = None
    try:
        extraction = provider.extract(text, context=context)
    except NLPProviderError as exc:
        extraction = _empty_extraction()
        provider_error = exc.code

    local_matches = {item["id"]: item for item in deterministic}
    esco_skills = []
    unresolved = [*extraction.unresolved_terms, *(item["phrase"] for item in deterministic_suppressed)]
    negated = []
    suppressed_by_id = {item["id"]: item for item in deterministic_suppressed}
    ambiguity_requests = []
    ambiguity_context = {}
    contextual_skills = []
    derived_qualifications = []

    for skill_index, item in enumerate(extraction.skills):
        validation = classify_skill(text, item, context=context)
        contextual_skills.append({**item.model_dump(), **validation})
        if not validation["assignment_eligible"]:
            result = normalize_skill_phrase(item.normalized_english, record_unmatched=False)
            if result.skill is not None:
                local_matches.pop(result.skill.pk, None)
            if validation["assertion_type"] in {"negated_worker_ability", "excluded_job_requirement"}:
                negated.append({**item.model_dump(), "negated": True, "safety_override": "contextual_clause_validation"})
            elif "qualification" in validation["assertion_type"]:
                derived_qualifications.append({
                    "phrase": item.phrase, "normalized_expression": item.normalized_english,
                    "source_evidence": validation["source_evidence"],
                    "source_evidence_literal": validation["source_evidence_literal"],
                    "assertion_type": validation["assertion_type"],
                    "verification_status": "job_requirement_unverified" if context == "job" else "self_reported_unverified",
                    "derived_from_skill_claim": True,
                })
            else:
                unresolved.append(item.phrase)
            continue
        requirement = _suggested_requirement(item, validation["assertion_type"])
        result = normalize_skill_phrase(item.normalized_english, record_unmatched=False)
        if result.skill is not None and result.skill.pk in suppressed_by_id:
            safety = suppressed_by_id[result.skill.pk]
            local_matches.pop(result.skill.pk, None)
            if safety["status"] == "negated":
                negated.append({**item.model_dump(), "negated": True, "safety_override": "deterministic_clause_negation"})
            unresolved.append(item.phrase)
            continue
        if result.skill is not None:
            local_matches[result.skill.pk] = _serialize_local(
                result.skill, result.method, item.phrase
            ) | {"requirement": requirement, "evidence": item.evidence}
            continue

        candidates = list(search_esco_skills(item.normalized_english, limit=5))
        exact = _exact_esco_candidates(candidates, item.normalized_english)
        selected = exact[0] if len(exact) == 1 else None
        relation = "equivalent"
        if selected is None and len(candidates) > 1:
            key = f"skill-{skill_index}"
            allowed = {candidate.concept_uri: candidate for candidate in candidates}
            ambiguity_requests.append({
                "request_key": key, "kind": "skill", "phrase": item.phrase,
                "candidates": [{"identifier": c.concept_uri, "label": c.preferred_label} for c in candidates],
            })
            ambiguity_context[key] = {
                "kind": "skill", "item": item, "allowed": allowed, "requirement": requirement,
            }
            continue
        if selected is not None:
            esco_skills.append(
                _serialize_esco(selected, item.phrase, relation=relation)
                | {"requirement": requirement, "evidence": item.evidence}
            )
        else:
            unresolved.append(item.phrase)

    occupations = []
    occupation_evidence = []
    for occupation_index, item in enumerate(extraction.occupations):
        validation = classify_occupation(text, item, context=context)
        occupation_evidence.append({**item.model_dump(), **validation})
        if not validation["suggestion_eligible"]:
            if validation["assertion_type"] == "unsupported_occupation":
                unresolved.append(item.phrase)
            continue
        candidates = list(search_esco_occupations(item.normalized_english, limit=5))
        exact = _exact_esco_candidates(candidates, item.normalized_english)
        selected = exact[0] if len(exact) == 1 else None
        key = None
        if selected is None and len(candidates) > 1:
            key = f"occupation-{occupation_index}"
            allowed = {candidate.concept_uri: candidate for candidate in candidates}
            ambiguity_requests.append({
                "request_key": key, "kind": "occupation", "phrase": item.phrase,
                "candidates": [{"identifier": c.concept_uri, "label": c.preferred_label} for c in candidates],
            })
        occupations.append({
            **item.model_dump(),
            **validation,
            "concept": _serialize_esco(selected, item.phrase) if selected else None,
            "candidates": [_serialize_esco(c, item.phrase, relation="candidate") for c in candidates],
        })
        if key:
            ambiguity_context[key] = {
                "kind": "occupation", "item": item, "allowed": allowed,
                "occupation_index": len(occupations) - 1,
            }

    if ambiguity_requests:
        try:
            batch = provider.disambiguate_batch(ambiguity_requests, context=context)
        except NLPProviderError:
            batch = None
        seen = set()
        for choice in batch.selections if batch else []:
            detail = ambiguity_context.get(choice.request_key)
            if detail is None or choice.request_key in seen:
                continue
            seen.add(choice.request_key)
            selected = detail["allowed"].get(choice.selected_identifier)
            if selected is None or choice.relation == "none":
                continue
            item = detail["item"]
            if detail["kind"] == "skill":
                suggestion = _serialize_esco(selected, item.phrase, relation=choice.relation) | {
                    "requirement": detail["requirement"], "evidence": item.evidence,
                }
                esco_skills.append(suggestion)
                if not suggestion["confirmation_eligible"]:
                    unresolved.append(item.phrase)
            else:
                occupations[detail["occupation_index"]]["concept"] = _serialize_esco(
                    selected, item.phrase, relation=choice.relation
                )
        for key, detail in ambiguity_context.items():
            if detail["kind"] == "skill" and not any(
                suggestion["input_phrase"] == detail["item"].phrase for suggestion in esco_skills
            ):
                unresolved.append(detail["item"].phrase)

    return {
        "language": extraction.language,
        "provider_used": provider_error is None,
        "provider_error": provider_error,
        "provider": getattr(provider, "provider_name", "unknown"),
        "provider_model": getattr(provider, "model_id", None),
        "extracted_skills": [item.model_dump() for item in extraction.skills],
        "extracted_occupations": [item.model_dump() for item in extraction.occupations],
        "local_skill_suggestions": list(local_matches.values()),
        "esco_skill_suggestions": esco_skills,
        "occupation_suggestions": occupations,
        "experience": [item.model_dump() for item in extraction.experience],
        "qualifications": [item.model_dump() for item in extraction.qualifications],
        "contextual_skills": contextual_skills,
        "occupation_evidence": occupation_evidence,
        "validated_experience": [validate_experience(text, item, context=context) for item in extraction.experience],
        "validated_qualifications": [
            *(validate_qualification(text, item, context=context) for item in extraction.qualifications),
            *derived_qualifications,
        ],
        "negated_skills": negated,
        "unresolved_terms": list(dict.fromkeys(unresolved)),
        "requires_confirmation": True,
    }
