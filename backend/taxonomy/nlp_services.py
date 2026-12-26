"""Hybrid deterministic + provider-independent occupational normalization."""

import json
import re
import textwrap
from contextlib import nullcontext
from dataclasses import dataclass

from django.conf import settings

from .esco_services import exact_esco_concepts, latest_esco_release, search_esco_occupations, search_esco_skills
from .contextual_validation import (
    LEARNING_RE, clause_bounds, classify_occupation, classify_skill, esco_safety,
    contains_excluded_claim, is_negated, is_same_claim, is_unsupported_specialization, leaves_out_detail, predicate_scope,
    unresolved_qualifiers, validate_experience, validate_qualification,
)
from .equivalence import limit_equivalence, limit_occupation_equivalence
from .gemini_provider import GeminiProvider
from .nlp_provider import NLPProviderError
from .models import EscoSkill, LocalSkillEscoMapping, SkillAlias, SkillTag
from .occupational_lexicon import resolve_language
from .nlp_schemas import ExtractedSkill, MultilingualExtraction
from . import semantic_candidates
from .semantic_candidates import SkillCandidates
from .services import DEVANAGARI, SkillMatcher, SkillMatchResult, normalize_skill_phrase, preprocess_skill_phrase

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


# Bounds for one bundled disambiguation call. The selection schema accepts 20
# answers; the character limit leaves room for instructions and output within
# both providers' prompt and per-minute token limits.
MAX_DISAMBIGUATION_REQUESTS = 20
MAX_DISAMBIGUATION_CHARS = 9000
# Definitions share the tokens that Groq allows per minute with the extraction.
MAX_DEFINITION_CHARS, MAX_ALL_DEFINITION_CHARS = 140, 1400


# A known phrase in the text whose skill is more specific than the text. Unlike a
# negated or uncertain one, it does not block the skill for other phrases.
UNSUPPORTED = "unsupported_specialization"
SHARED = "shared_name"  # several skills have the stated name
MAX_LEXICAL_ESCO = 5  # lexical ESCO candidates per skill, exact names included
CONTRADICTION = "contradictory_provider_claims"
# Review-only: a denied claim may mean the same skill, or that could not be checked.
POSSIBLE_CONTRADICTION = "possible_contradiction"
UNCHECKED_CONTRADICTION = "contradiction_not_checked"
DENIALS = {"negated_worker_ability", "excluded_job_requirement"}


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


def _deterministic_phrases(text, matcher):
    source_text = text
    normalized = preprocess_skill_phrase(text)
    matches = []
    if not normalized:
        return matches, []
    suppressed = []
    source_folded = source_text.casefold()
    for skill, labels in matcher.entries:
        for label in labels:
            phrase, candidate = label.text, label.normalized
            if not label.occurs_in(normalized):
                continue
            pattern = re.escape(str(phrase).casefold())
            if DEVANAGARI.search(candidate):
                # Python's "\w" ends a word before a Devanagari vowel sign.
                pattern = rf"(?<![\w\u0900-\u097F]){pattern}(?![\w\u0900-\u097F])"
            source_occurrence = re.search(pattern, source_folded)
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
            if status == "positive" and (
                is_unsupported_specialization(source_text, str(phrase), skill.name)
                or leaves_out_detail(source_text, str(phrase), " ".join(label.text for label in labels))
            ):
                status = UNSUPPORTED
            if status == "positive" and candidate in matcher.shared_labels:
                status = SHARED
            if status == "positive":
                matches.append(_serialize_local(skill, "exact_text", phrase))
                break
            suppressed.append({"id": skill.pk, "name": skill.name, "phrase": phrase, "status": status})
        if any(item["id"] == skill.pk for item in matches):
            suppressed = [item for item in suppressed if item["id"] != skill.pk]
    # Only reorder a whole, standalone skill. Never combine words from
    # different clauses or bypass the assertion checks for prose.
    if not matches and not suppressed and len(text) <= 150:
        result = matcher.match(normalized)
        if result.method == "token_match" and _claim_status(text, 0, len(text)) == "positive":
            # The words are those of a name or alias, which may still say less than the skill.
            if is_unsupported_specialization(text, text, result.skill.name) or not _is_equivalent_name(text, result.skill):
                suppressed.append({"id": result.skill.pk, "name": result.skill.name, "phrase": text, "status": UNSUPPORTED})
            else:
                matches.append(_serialize_local(result.skill, result.method, text))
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


def _apply_contradictions(text, skills, validations, results):
    """Let a denial win when the provider returns the same claim both ways, in any order."""
    checked = []
    for item, validation, result in zip(skills, validations, results):
        denial = validation["assignment_eligible"] and next((
            other_validation for other, other_validation, other_result in zip(skills, validations, results)
            if other_validation["assertion_type"] in DENIALS and is_same_claim(
                text, item, other, same_skill=result.skill is not None and other_result.skill == result.skill,
            )
        ), None)
        checked.append({**denial, "reason": CONTRADICTION} if denial else validation)
    return checked


@dataclass
class _Offer:
    """A suggestion the user could confirm, with the claim that it rests on."""

    claim: ExtractedSkill
    concept: SkillTag | EscoSkill
    suggestion: dict
    index: int | None = None  # position in the extraction; None for the text scan


def _identities(concept):
    """A concept and its approved equivalents in the other taxonomy.

    An ESCO concept is identified by its URI, which is the same in every release.
    """
    mappings = LocalSkillEscoMapping.objects.filter(
        status=LocalSkillEscoMapping.Status.APPROVED, mapping_type=LocalSkillEscoMapping.MappingType.EQUIVALENT,
    )
    if isinstance(concept, SkillTag):
        return {("local", concept.pk), *(("esco", uri) for uri in mappings.filter(
            local_skill=concept).values_list("esco_skill__concept_uri", flat=True))}
    return {("esco", concept.concept_uri), *(("local", pk) for pk in mappings.filter(
        esco_skill__concept_uri=concept.concept_uri).values_list("local_skill_id", flat=True))}


@dataclass
class _Denial:
    claim: ExtractedSkill
    identities: set  # concepts that its name leads to, including a fuzzy match
    possible: set  # concepts that share its exact name, none of them certain
    settled: set  # taxonomies where exactly one concept has its exact name


def _exact_local_skills(names):
    """Map each normalized name to every active local skill with that name or alias."""
    wanted = {preprocess_skill_phrase(name) for name in names} - {""}
    if not wanted:
        return {}
    found = {}
    for pk, label in (
        *SkillTag.objects.filter(is_active=True).values_list("pk", "name"),
        *SkillAlias.objects.filter(skill__is_active=True).values_list("skill_id", "phrase"),
    ):
        normalized = preprocess_skill_phrase(label)
        if normalized in wanted:
            found.setdefault(normalized, set()).add(pk)
    records = SkillTag.objects.in_bulk({pk for pks in found.values() for pk in pks})
    return {name: [records[pk] for pk in sorted(pks)] for name, pks in found.items()}


def _is_denied(validation):
    """A denial of its own, not a positive claim that a denial overruled."""
    return validation["assertion_type"] in DENIALS and validation["reason"] != CONTRADICTION


def _denied_claims(skills, validations, results, exact_esco):
    """Denied entries, resolved from the database only and never sent to a provider."""
    exact_local = _exact_local_skills([
        item.normalized_english for item, validation in zip(skills, validations) if _is_denied(validation)
    ])
    denied = []
    for item, validation, result in zip(skills, validations, results):
        if _is_denied(validation):
            identities, possible = set(), set()
            name = preprocess_skill_phrase(item.normalized_english)
            for concepts in (exact_local.get(name, []), exact_esco.get(name, [])):
                found = set().union(*map(_identities, concepts))
                (identities if len(concepts) == 1 else possible).update(found)
            settled = {
                taxonomy for taxonomy in ("local", "esco")
                if sum(kind == taxonomy for kind, _ in identities | possible) == 1
                and any(kind == taxonomy for kind, _ in identities)
            }
            if result.skill is not None:
                identities |= _identities(result.skill)
            denied.append(_Denial(item, identities, possible, settled))
    return denied


def _confirmable_offers(text, offers, denied):
    """Final safeguard: split resolved offers into confirmable and contradicted.

    Runs after every pathway, because only then is it known which skill a claim
    leads to. A denial of the same skill counts only if it is the same claim.
    """
    kept, contradicted = [], []
    for offer in offers:
        identities = _identities(offer.concept) if denied else set()
        label = offer.concept.name if isinstance(offer.concept, SkillTag) else offer.concept.preferred_label
        conflict = any(
            is_same_claim(text, offer.claim, denial.claim, same_skill=bool(
                identities & denial.identities
                or preprocess_skill_phrase(label) == preprocess_skill_phrase(denial.claim.normalized_english)
            )) for denial in denied
        )
        (contradicted if conflict else kept).append(offer)
    return kept, contradicted


def _shares_identity(offer, denial):
    return bool(_identities(offer.concept) & (denial.identities | denial.possible))


def _is_known_conflict(text, offer, denial):
    """Whether a conflict is plausible without any lookup."""
    return _shares_identity(offer, denial) or contains_excluded_claim(text, offer.claim, denial.claim)


def _is_open(text, offer, denial):
    """Whether it is still open that a denial means this offer.

    Settled only by a taxonomy in which the denied name belongs to exactly one skill,
    and that is another one. Nothing settles it if the claim contains the denied words.
    """
    return _is_known_conflict(text, offer, denial) or not denial.settled & {kind for kind, _ in _identities(offer.concept)}


def _review_open_denials(text, offers, denied, known):
    """Split offers into confirmable ones and ``(offer, reason)`` pairs for review.

    A denied claim without a single exact identity may still name the offered skill.
    If neither their known identities nor their words already meet, local retrieval
    shows whether that is plausible: the offered skill is a candidate for the denied
    claim, or both claims share an ESCO candidate. That is never proof, so
    the offer is reviewed, not denied, and no similarity score is used. When a lookup
    is unavailable, incomplete or over budget the question stays open, and the offer
    is reviewed as well. ``known`` holds candidates already retrieved, by skill index.
    """
    open_denials = [[denial for denial in denied if _is_open(text, offer, denial)] for offer in offers]
    if not any(open_denials):
        return offers, [], "not_needed"

    def key(claim):
        return claim.phrase, claim.normalized_english

    found = {
        key(offer.claim): known[offer.index] for offer in offers if known.get(offer.index) is not None
    }
    lookups = [
        (offer.claim, denial.claim) for offer, denials in zip(offers, open_denials)
        for denial in denials if not _is_known_conflict(text, offer, denial)
    ]
    for claims in ([denied_claim for _, denied_claim in lookups], [claim for claim, _ in lookups]):
        # At most semantic_candidates.MAX_PHRASES are looked up in each round.
        pairs = [pair for pair in dict.fromkeys(map(key, claims)) if found.get(pair) is None]
        if pairs:
            found.update(zip(pairs, semantic_candidates.retrieve_skill_candidates(pairs)[1]))

    def judge(offer, denial):
        if _is_known_conflict(text, offer, denial):
            return POSSIBLE_CONTRADICTION
        own, other = found.get(key(offer.claim)), found.get(key(denial.claim))
        is_local = isinstance(offer.concept, SkillTag)
        own_uris, other_uris = ({concept.concept_uri for concept in c.esco} if c else set() for c in (own, other))
        if other and (offer.concept in other.local if is_local else offer.concept.concept_uri in other_uris):
            return POSSIBLE_CONTRADICTION
        if own_uris & other_uris:
            return POSSIBLE_CONTRADICTION
        # A missing or stale index leaves its list empty.
        if not own or not other or not own.esco or not other.esco or (is_local and not other.local):
            return UNCHECKED_CONTRADICTION
        return None

    kept, review = [], []
    for offer, denials in zip(offers, open_denials):
        reasons = {judge(offer, denial) for denial in denials}
        reason = next((r for r in (POSSIBLE_CONTRADICTION, UNCHECKED_CONTRADICTION) if r in reasons), None)
        if reason:
            review.append((offer, reason))
        else:
            kept.append(offer)
    incomplete = any(reason == UNCHECKED_CONTRADICTION for _, reason in review)
    return kept, review, "incomplete" if incomplete else "complete"


def _skill_request(key, phrase, allowed, normalized_english=None):
    request = {
        "request_key": key, "kind": "skill", "phrase": phrase,
        "candidates": [
            {"identifier": identifier,
             "label": candidate.name if isinstance(candidate, SkillTag) else candidate.preferred_label}
            for identifier, candidate in allowed.items()
        ],
    }
    if normalized_english:
        request["normalized_english"] = normalized_english
    return request


def _hybrid_allowlist(found, lexical_esco, blocked_ids):
    """Local candidates first, then ESCO, keyed by stable identifier."""
    local = {f"local_skill:{skill.pk}": skill for skill in found.local if skill.pk not in blocked_ids}
    esco = {concept.concept_uri: concept for concept in found.esco}
    for concept in lexical_esco:
        if len(esco) >= semantic_candidates.MAX_ESCO + 1:
            break
        esco.setdefault(concept.concept_uri, concept)
    return {**local, **esco}


def _fit_disambiguation(requests, details):
    """Return semantic additions to their lexical form until the call fits.

    Phrases that already have an exact ESCO match go first, then the last ones.
    """
    requests = list(requests)
    for key, detail in sorted(reversed(details.items()), key=lambda entry: "esco_exact" not in entry[1]):
        if (
            len(requests) <= MAX_DISAMBIGUATION_REQUESTS
            and len(json.dumps(requests, ensure_ascii=False)) <= MAX_DISAMBIGUATION_CHARS
        ):
            break
        if "lexical" not in detail:
            continue
        position = next(i for i, request in enumerate(requests) if request["request_key"] == key)
        if len(detail["lexical"]) > 1:
            detail["allowed"] = detail["lexical"]
            requests[position] = _skill_request(key, detail["item"].phrase, detail["lexical"])
        else:
            detail["allowed"] = {}
            del requests[position]
    return requests


def _is_equivalent_name(name, skill):
    return limit_equivalence(name, skill.name, [alias.phrase for alias in skill.aliases.all()]) == "equivalent"


def _checked_relation(text, item, selected, relation, *, context):
    """Lower a claimed equivalence that adds to, leaves out or differs from the source."""
    if relation != "equivalent":
        return relation
    if isinstance(selected, SkillTag):
        label, definition, is_knowledge = selected.name, "", False
        names = selected.aliases.values_list("phrase", flat=True)
    else:
        label, definition = selected.preferred_label, f"{selected.definition}\n{selected.description}"
        is_knowledge = selected.skill_type == EscoSkill.SkillType.KNOWLEDGE
        names = selected.labels.values_list("label", flat=True)
    checked = classify_skill(text, item.model_copy(update={"normalized_english": label[:200]}), context=context)
    if not checked["assignment_eligible"]:
        return "narrower"
    return limit_equivalence(item.normalized_english, label, names, definition, is_knowledge=is_knowledge)


def _add_definitions(requests, details):
    """Show the provider what the first candidates of each request mean, within a budget."""
    budget = min(MAX_ALL_DEFINITION_CHARS, MAX_DISAMBIGUATION_CHARS - len(json.dumps(requests, ensure_ascii=False)))
    ranked = sorted(
        ((position, request["request_key"], candidate) for request in requests
         for position, candidate in enumerate(request["candidates"])), key=lambda entry: entry[0],
    )
    for _, key, candidate in ranked:
        concept = details[key]["allowed"][candidate["identifier"]]
        if isinstance(concept, SkillTag):
            continue  # Local skills have no definition.
        text = " ".join((concept.definition or concept.description).split())
        definition = textwrap.shorten(text, MAX_DEFINITION_CHARS, placeholder=" ...")
        cost = len(json.dumps({"definition": definition}, ensure_ascii=False))
        if definition and cost <= budget:
            candidate["definition"] = definition
            budget -= cost


def _analyze_occupational_text(text, *, context="worker", provider=None):
    text = (text or "").strip()
    if not text:
        raise ValueError("Text cannot be empty.")
    validate_privacy_input(text)
    matcher = SkillMatcher()
    deterministic, deterministic_suppressed = _deterministic_phrases(text, matcher)
    provider_error = None
    try:
        extraction = provider.extract(text, context=context)
    except NLPProviderError as exc:
        extraction = _empty_extraction()
        provider_error = exc.code

    language = extraction.language if provider_error else resolve_language(text, extraction.language)
    skills = extraction.skills

    local_matches = {item["id"]: item for item in deterministic}
    offers = []
    esco_skills = []
    unresolved = [*extraction.unresolved_terms, *(item["phrase"] for item in deterministic_suppressed)]
    negated = []
    suppressed_by_id = {item["id"]: item for item in deterministic_suppressed if item["status"] not in (UNSUPPORTED, SHARED)}
    ambiguity_requests = []
    ambiguity_context = {}
    contextual_skills = []
    derived_qualifications = []

    # Validation and exact local resolution come first; only skills that pass one
    # and miss the other are eligible for semantic retrieval. An exact ESCO match
    # is kept but does not replace a local skill, so those are still looked up,
    # after the phrases that have no match at all.
    validations = [classify_skill(text, item, context=context) for item in skills]
    # The assertion checks above decide what is denied. A denied skill must still be
    # recognized here, so that it can be blocked.
    results = [
        normalize_skill_phrase(
            item.normalized_english, record_unmatched=False, matcher=matcher,
            for_denial=not validation["assignment_eligible"],
        )
        for item, validation in zip(skills, validations)
    ]
    validations = _apply_contradictions(text, skills, validations, results)
    # A name, alias or fuzzy match may lead to a skill more specific than the source,
    # and a reordered or fuzzy match also to a broader or different one. It is then only a candidate. A rejected item keeps its match, to block that skill.
    results = [
        SkillMatchResult(None, "unmatched", result.confidence, result.normalized_phrase, candidate=result.candidate)
        if validation["assignment_eligible"] and result.skill is not None
        and (is_unsupported_specialization(text, item.phrase, result.skill.name)
             or result.method in ("token_match", "fuzzy") and not _is_equivalent_name(item.normalized_english, result.skill)) else result
        for item, validation, result in zip(skills, validations, results)
    ]
    exact_esco = exact_esco_concepts([
        item.normalized_english for item, validation, result in zip(skills, validations, results)
        if _is_denied(validation) or (validation["assignment_eligible"] and result.skill is None)
    ])
    esco_lookups = {}
    release = latest_esco_release()
    for skill_index, item in enumerate(skills):
        if validations[skill_index]["assignment_eligible"] and results[skill_index].skill is None:
            # The complete set decides whether the name is unique; the candidates are bounded.
            exact = exact_esco.get(preprocess_skill_phrase(item.normalized_english), [])
            lexical = search_esco_skills(item.normalized_english, release=release, limit=MAX_LEXICAL_ESCO)
            merged = {concept.concept_uri: concept for concept in (*exact, *lexical)}
            esco_lookups[skill_index] = list(merged.values())[:MAX_LEXICAL_ESCO], [
                concept for concept in exact
                if len(exact) == 1 and not is_unsupported_specialization(text, item.phrase, concept.preferred_label)
            ]
    pending = sorted(esco_lookups, key=lambda index: len(esco_lookups[index][1]) == 1)
    semantic_status, found = semantic_candidates.retrieve_skill_candidates(
        [(skills[index].phrase, skills[index].normalized_english) for index in pending]
    )
    semantic = dict(zip(pending, found))
    # A rejected claim also blocks its skill, unless a separate positive claim has it.
    rejected_ids = [
        None if result.skill is None or validation["assignment_eligible"] or any(
            other_validation["assignment_eligible"] and other_result.skill == result.skill
            and not is_same_claim(text, other, item, same_skill=True)
            for other, other_validation, other_result in zip(skills, validations, results)
        ) else result.skill.pk
        for item, validation, result in zip(skills, validations, results)
    ]

    def blocked_ids(claim):
        """Skills that must not be offered for this claim. A denial blocks only the same claim."""
        return {*suppressed_by_id, *(
            pk for pk, item, validation in zip(rejected_ids, skills, validations)
            if pk is not None and (validation["assertion_type"] not in DENIALS
                                   or is_same_claim(text, claim, item, same_skill=True))
        )}

    local_review = []

    for skill_index, item in enumerate(skills):
        validation, result = validations[skill_index], results[skill_index]
        contextual_skills.append({**item.model_dump(), **validation, "unresolved_qualifiers": unresolved_qualifiers(text, item),
                                  # Always empty: kept so that API clients do not break.
                                  "restored_qualifiers": []})
        if not validation["assignment_eligible"]:
            local_matches.pop(rejected_ids[skill_index], None)
            if validation["assertion_type"] in DENIALS:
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
            offers.append(_Offer(item, result.skill, local_matches[result.skill.pk], skill_index))
            continue

        candidates, exact = esco_lookups[skill_index]
        selected = exact[0] if len(exact) == 1 else None
        relation = "equivalent"
        key = f"skill-{skill_index}"
        allowed = {candidate.concept_uri: candidate for candidate in candidates}
        found = semantic.get(skill_index)
        if selected is not None:
            esco_skills.append(
                _serialize_esco(selected, item.phrase, relation=relation)
                | {"requirement": requirement, "evidence": item.evidence}
            )
            offers.append(_Offer(item, selected, esco_skills[-1], skill_index))
            local_only = _hybrid_allowlist(SkillCandidates(local=found.local), [], blocked_ids(item)) if found else {}
            if local_only:
                ambiguity_requests.append(_skill_request(key, item.phrase, local_only, item.normalized_english))
                ambiguity_context[key] = {
                    "kind": "skill", "item": item, "index": skill_index, "allowed": local_only, "requirement": requirement,
                    "lexical": {}, "esco_exact": True,
                }
            continue
        hybrid = _hybrid_allowlist(found, candidates, blocked_ids(item)) if found else {}
        if hybrid:
            # Even a single candidate needs the provider's judgement.
            ambiguity_requests.append(_skill_request(key, item.phrase, hybrid, item.normalized_english))
            ambiguity_context[key] = {
                "kind": "skill", "item": item, "index": skill_index, "allowed": hybrid, "requirement": requirement, "lexical": allowed,
            }
            continue
        if len(candidates) > 1:
            ambiguity_requests.append(_skill_request(key, item.phrase, allowed))
            ambiguity_context[key] = {
                "kind": "skill", "item": item, "index": skill_index, "allowed": allowed, "requirement": requirement,
            }
            continue
        unresolved.append(item.phrase)

    occupations = []
    occupation_evidence = []
    for occupation_index, item in enumerate(extraction.occupations):
        validation = classify_occupation(text, item, context=context, skills=extraction.skills)
        occupation_evidence.append({**item.model_dump(), **validation})
        if not validation["suggestion_eligible"]:
            # A task already returned as a skill needs no second review.
            covered = validation["reason"] and any(
                skill.phrase.casefold() in item.phrase.casefold() or item.phrase.casefold() in skill.phrase.casefold()
                for skill in skills
            )
            if validation["assertion_type"] == "unsupported_occupation" and not covered:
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
            "concept": _serialize_esco(
                selected, item.phrase, relation=limit_occupation_equivalence(item.normalized_english, selected.preferred_label),
            ) if selected else None,
            "candidates": [_serialize_esco(c, item.phrase, relation="candidate") for c in candidates],
        })
        if key:
            ambiguity_context[key] = {
                "kind": "occupation", "item": item, "allowed": allowed,
                "occupation_index": len(occupations) - 1,
            }

    if ambiguity_requests:
        if semantic_status == semantic_candidates.USED:
            ambiguity_requests = _fit_disambiguation(ambiguity_requests, ambiguity_context)
        _add_definitions(ambiguity_requests, ambiguity_context)
        try:
            batch = provider.disambiguate_batch(ambiguity_requests, context=context) if ambiguity_requests else None
        except NLPProviderError:
            batch = None
        resolved_local = set()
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
            relation = choice.relation
            if detail["kind"] == "skill":
                relation = _checked_relation(text, item, selected, relation, context=context)
            if detail["kind"] == "skill" and relation == "equivalent":
                # A choice among same-named concepts counts only if all of them were shown.
                same_name = {c.concept_uri for c in exact_esco.get(preprocess_skill_phrase(item.normalized_english), [])}
                if choice.selected_identifier in same_name and not same_name <= detail["allowed"].keys():
                    relation = "related"
            if isinstance(selected, SkillTag):
                extra = {"requirement": detail["requirement"], "evidence": item.evidence}
                suggestion = _serialize_local(selected, "semantic_disambiguation", item.phrase) | extra
                if relation == "equivalent":
                    # An exact match for the same skill wins; only fill its gaps.
                    local_matches[selected.pk] = suggestion | local_matches.get(selected.pk, {})
                    offers.append(_Offer(item, selected, suggestion, detail["index"]))
                    resolved_local.add(choice.request_key)
                else:
                    local_review.append(suggestion | {"relation": relation, **esco_safety(relation)})
            elif detail["kind"] == "skill":
                suggestion = _serialize_esco(selected, item.phrase, relation=relation) | {
                    "requirement": detail["requirement"], "evidence": item.evidence,
                }
                esco_skills.append(suggestion)
                if suggestion["confirmation_eligible"]:
                    offers.append(_Offer(item, selected, suggestion, detail["index"]))
                else:
                    unresolved.append(item.phrase)
            else:
                if relation == "equivalent":
                    relation = limit_occupation_equivalence(item.normalized_english, selected.preferred_label)
                occupations[detail["occupation_index"]]["concept"] = _serialize_esco(
                    selected, item.phrase, relation=relation
                )
        for key, detail in ambiguity_context.items():
            if detail["kind"] == "skill" and key not in resolved_local and not any(
                suggestion["input_phrase"] == detail["item"].phrase for suggestion in esco_skills
            ):
                unresolved.append(detail["item"].phrase)

    contradiction_check = "not_needed"
    denied = _denied_claims(skills, validations, results, exact_esco)
    if denied:
        scanned = SkillTag.objects.in_bulk([match["id"] for match in deterministic if match["id"] in local_matches])
        offers += [
            _Offer(ExtractedSkill(phrase=match["input_phrase"], normalized_english=match["name"][:200],
                                  requirement="unspecified", evidence="explicit"), scanned[match["id"]], match)
            for match in deterministic if match["id"] in scanned
        ]
        kept, contradicted = _confirmable_offers(text, offers, denied)
        kept, plausible, contradiction_check = _review_open_denials(text, kept, denied, semantic)
        reviewed = {offer.concept for offer in contradicted}
        for offer, reason in [*((offer, CONTRADICTION) for offer in contradicted), *plausible]:
            flags = {"relation": "related", **esco_safety("related"), "review_reason": reason}
            if isinstance(offer.concept, SkillTag):
                # Another claim, not contradicted, may still support the same skill.
                other = next((o.suggestion for o in kept if o.concept == offer.concept), None)
                if other is None:
                    local_matches.pop(offer.concept.pk, None)
                    if offer.concept not in reviewed:
                        reviewed.add(offer.concept)
                        local_review.append(
                            {"requirement": "unspecified", "evidence": "explicit"} | offer.suggestion | flags
                        )
                elif offer.concept.pk in local_matches:
                    local_matches[offer.concept.pk] = other
            elif reason == CONTRADICTION:
                esco_skills = [suggestion for suggestion in esco_skills if suggestion is not offer.suggestion]
            else:
                offer.suggestion.update(flags)
            unresolved.append(offer.claim.phrase)
            if offer.index is not None and all(o.index != offer.index for o in kept):
                contextual_skills[offer.index].update(assignment_eligible=False, reason=reason)

    return {
        "language": language,
        "provider_language": extraction.language,
        "provider_used": provider_error is None,
        "provider_error": provider_error,
        "provider": getattr(provider, "provider_name", "unknown"),
        "provider_model": getattr(provider, "model_id", None),
        "extracted_skills": [item.model_dump() for item in extraction.skills],
        "extracted_occupations": [item.model_dump() for item in extraction.occupations],
        "local_skill_suggestions": list(local_matches.values()),
        "local_skill_review_suggestions": local_review,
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
        "semantic_retrieval": semantic_status,
        "contradiction_check": contradiction_check,
        "requires_confirmation": True,
    }
