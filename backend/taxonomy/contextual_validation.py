"""Conservative, provider-independent validation of occupational evidence.

These rules are safety gates, not comprehensive natural-language understanding.
They preserve source evidence and abstain when a clause is conflicting or too
ambiguous for positive taxonomy assignment.
"""

import re

from .occupational_lexicon import DEVANAGARI_RE, QUALIFIERS, names_activity, names_person


CLAUSE_SEPARATOR_RE = re.compile(
    r"[.!?;।\n]|\b(?:but|however|tara)\b|तर",
    re.IGNORECASE,
)
# "Not needed" / "needed" spellings, shared by every pattern below.
_NOT_NEEDED_ROMAN = r"cha+h?in?daina|chahinna"
_NOT_NEEDED_DEVANAGARI = r"चाहि[ँं]?दैन|चाहि[ँं]?न्न"
_NEEDED_ROMAN = r"cha+h?in?chh?a"
# Written over each member of a paired na...na by ``normalize_negation``.
PAIRED_NEGATOR = "¬"
NEGATION_RE = re.compile(
    PAIRED_NEGATOR + r"|\b(?:neither|nor|do\s+not|don't|does\s+not|doesn't|cannot|can't|not|never|no|"
    r"aaudaina|audaina|aauchhaina|chaina|hoina|hudaina|pardaina|" + _NOT_NEEDED_ROMAN + r")\b|"
    r"आउँदैन|आउदैन|छैन|होइन|गर्दिन|नजान्ने|अनिवार्य\s+छैन|" + _NOT_NEEDED_DEVANAGARI,
    re.IGNORECASE,
)
UNCERTAINTY_RE = re.compile(r"\b(?:not\s+sure|maybe|perhaps|ali\s*ali|aliali)\b|अलिअलि|सायद", re.IGNORECASE)
LEARNING_RE = re.compile(
    r"\b(?:want|would\s+like|hope)\s+to\s+learn\b|\b(?:sikna|sikhna)\b|सिक्न|सिक्न चाह",
    re.IGNORECASE,
)
FORMER_RE = re.compile(r"\b(?:formerly|used\s+to|previously|pahile)\b|पहिले|पूर्व", re.IGNORECASE)
ASPIRATION_RE = re.compile(r"\b(?:want|hope|plan)\s+to\s+(?:be|become)\b|\bbanna\s+chah|बन्न\s+चाह", re.IGNORECASE)
PREFERRED_RE = re.compile(r"\b(?:preferred|optional|ideally|bhaye\s+ramro|ramro)\b|भए\s+राम्रो|राम्रो", re.IGNORECASE)
REQUIRED_RE = re.compile(r"\b(?:required|must|need(?:ed)?|" + _NEEDED_ROMAN + r"|parcha|chahiyo)\b|अनिवार्य|चाहिन्छ|चाहियो|पर्छ", re.IGNORECASE)
LICENSE_RE = re.compile(r"\b(?:licen[cs]e|permit|authorization)\b|अनुमतिपत्र", re.IGNORECASE)
GRADE_TEN_NORMALIZED_RE = re.compile(r"\b(?:grade|class)\s*(?:ten|10)\b", re.IGNORECASE)
GRADE_TEN_SOURCE_RE = re.compile(r"\bclass\s*(?:ten|10)\b|कक्षा\s*(?:दस|१०)|१०\s*कक्षा", re.IGNORECASE)
SPECIFICITY_RULES = {
    "wiring": ("house", "ghar", "domestic", "building", "electrical accessories"),
    "painting": ("wall", "interior", "exterior", "spray"),
    "cooking": ("fish", "tandoor", "grill", "nepali", "indian"),
    "driving": ("car", "truck", "taxi", "bus"),
    "woodworking": ("furniture", "flooring", "cabinet", "door"),
}
YEAR_RE = re.compile(
    r"(?:\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"ek|dui|tin|char|panch)\s*(?:years?|barsa|barsha)\b|[०-९]+\s*वर्ष|"
    r"(?:एक|दुई|तीन|चार|पाँच|छ)\s*वर्ष)", re.IGNORECASE,
)

# --- Predicate scope -------------------------------------------------------
# Nepali is verb-final, so a finite verb (negative or affirmative) closes its
# own predicate and must stay on the left of any boundary. A scope boundary is
# added only when the text after it has a predicate or requirement of its own;
# otherwise the scope is ambiguous and the wider clause is kept.
_NOT_DEVANAGARI = r"(?![\u0900-\u097F])"
_CONTINUES_PREDICATE = r"(?!\s*(?:bhan|jasto|(?:ki|hola|hoina)\b|भन|जस्तो|(?:कि|होला|होइन)" + _NOT_DEVANAGARI + "))"
NEPALI_NEGATIVE_VERB = (
    r"(?:\b(?:aaudaina|audaina|aauchhaina|chaina|hoina|hudaina|pardaina|" + _NOT_NEEDED_ROMAN + r")\b|"
    r"(?:आउँदैन|आउदैन|छैन|होइन|गर्दिनँ?|" + _NOT_NEEDED_DEVANAGARI + ")" + _NOT_DEVANAGARI + ")"
)
NEPALI_POSITIVE_VERB = (
    r"(?:\b(?:\w+(?:ch+|x)u|aau(?:n?ch+a|xa)|ch+a|xa|ho|hu)\b|"
    r"(?:छु|आउँछ|(?<![\w\u0900-\u097F])(?:छ|हो|हुँ))" + _NOT_DEVANAGARI + ")"
)
FINITE_VERB_RE = re.compile(f"(?:{NEPALI_NEGATIVE_VERB}|{NEPALI_POSITIVE_VERB}){_CONTINUES_PREDICATE}", re.IGNORECASE)
CONJUNCTION_RE = re.compile(
    r",|\b(?:and|plus|ra|ani)\b|(?<![\w\u0900-\u097F])(?:र|अनि)" + _NOT_DEVANAGARI, re.IGNORECASE,
)
MARKER_RE = re.compile(f"{REQUIRED_RE.pattern}|{PREFERRED_RE.pattern}", re.IGNORECASE)
MARKER_AT_END_RE = re.compile(rf"(?:{MARKER_RE.pattern})\s*(?:ch+a\b|छ)?[\s,]*$", re.IGNORECASE)
POSTPOSED_MARKER_RE = re.compile(
    r"\b(?:required|preferred|optional|" + _NEEDED_ROMAN + r"|parcha|chahiyo|ramro)\b|अनिवार्य|चाहिन्छ|चाहियो|पर्छ|राम्रो",
    re.IGNORECASE,
)
QUALIFIER_RE = re.compile(r"\s*(?:(?:for|to|in|of|by|with)\b|ch+a\b|छ|\W*$)", re.IGNORECASE)
SUBJECT_RESTART_RE = re.compile(r"(?:,\s*(?:and\s+)?|\band\s+)(?=(?:I|we)\b)", re.IGNORECASE)
PLAIN_SUBJECT_RE = re.compile(r"\s(?=(?:I|we)\b)", re.IGNORECASE)
POSSESSION_RESTART_RE = re.compile(r"\band\s+(?=(?:have|has|hold)\b)", re.IGNORECASE)
NEGATED_IDENTITY_RE = re.compile(r"\b(?:not|nor)\s+an?\s+\w+(?:\s+\w+)?\s*$", re.IGNORECASE)
# "licence for/to ..." may govern everything after it, including later conjuncts.
LICENSE_COMPLEMENT_RE = re.compile(r"\b(?:for|to|of|in|with|including|such)\b|[:()\-–—]", re.IGNORECASE)


# --- Negation constructions ------------------------------------------------
_REQUIREMENT_WORD = r"(?:required|mandatory|necessary|needed|compulsory)"
# Negator words that do not negate: "not only X but also Y", "X matra hoina".
_NOT_ONLY_RE = re.compile(
    r"\b(not|don't|doesn't)\s+(?:only|just|merely)\b(?:[^.!?;।\n]*?\b(but)\b)?", re.IGNORECASE,
)
_NEPALI_NOT_ONLY_RE = re.compile(
    r"\bmatrai?\s+(hoina)\b|मात्रै?\s+(होइन)" + _NOT_DEVANAGARI, re.IGNORECASE,
)
# "not required but preferred": one elliptical, positive "preferred" statement.
_NOT_REQUIRED_BUT_PREFERRED_RE = re.compile(
    r"((?:\bnot\s+(?:\w+ly\s+)?" + _REQUIREMENT_WORD + r"|\b(?:anivarya\s+chh?aina|" + _NOT_NEEDED_ROMAN + r")"
    r"|अनिवार्य\s+छैन|" + _NOT_NEEDED_DEVANAGARI + r")\s*,?\s*(?:\b(?:but|tara)\b|तर)\s+"
    r"(?:(?:it\s+)?(?:is|would\s+be)\s+)?(?:(?:still|highly|strongly)\s+)?)"
    r"(?=(?:" + PREFERRED_RE.pattern + r")\s*(?:ch+a\b|hun?ch+a\b|छ|हुन्छ)?\s*(?:[.!?;,।\n]|$))",
    re.IGNORECASE,
)
# A lone "na" is usually a particle ("aaucha na"), so only a pair within one
# clause, each member followed by a word, counts as "neither ... nor".
_NA_RE = re.compile(r"(?<![\w\u0900-\u097F])(?:na|न)(?=\s+\w)", re.IGNORECASE)
_NEITHER_START_RE = re.compile(r"(?:,\s*(?:and\s+)?|\band\s+)(?=neither\b[^,]*\bnor\b)", re.IGNORECASE)
_COMPLETE_NA_PAIR_RE = re.compile(
    PAIRED_NEGATOR + rf"[^{PAIRED_NEGATOR}]*{NEPALI_POSITIVE_VERB}[^{PAIRED_NEGATOR}]*{PAIRED_NEGATOR}[^{PAIRED_NEGATOR}]*$",
    re.IGNORECASE,
)
NOT_MANDATORY_RE = re.compile(
    r"(?:\b(?:not?|neither)\b|n't\b|" + PAIRED_NEGATOR + r").*(?:\b(?:mandatory|necessary|compulsory)\b|" + REQUIRED_RE.pattern + ")"
    r"|\banivarya\s+chh?aina\b|अनिवार्य\s+छैन|\b(?:pardaina|" + _NOT_NEEDED_ROMAN + r")\b|" + _NOT_NEEDED_DEVANAGARI,
    re.IGNORECASE,
)
PROHIBITION_RE = re.compile(r"\bmust(?:\s+not\b|n't\b)|\bnot\s+(?:allowed|permitted)\b", re.IGNORECASE)


def normalize_negation(text):
    """Resolve multi-word negation into a same-length copy used for scoping.

    Offsets are preserved, so results index into the original text, which is
    still what gets reported as evidence.
    """
    characters = list(text)

    def blank(start, end):
        if start >= 0:
            characters[start:end] = ["z" if c.isalnum() else c for c in characters[start:end]]

    for pattern in (_NOT_ONLY_RE, _NEPALI_NOT_ONLY_RE, _NOT_REQUIRED_BUT_PREFERRED_RE):
        for match in pattern.finditer(text):
            for group in range(1, pattern.groups + 1):
                blank(*match.span(group))
    resolved = "".join(characters)
    boundaries = [0, *(m.end() for m in CLAUSE_SEPARATOR_RE.finditer(resolved)), len(resolved)]
    for start, end in zip(boundaries, boundaries[1:]):
        members = list(_NA_RE.finditer(resolved, start, end))
        if len(members) >= 2:
            for match in members:
                characters[match.start():match.end()] = PAIRED_NEGATOR.ljust(match.end() - match.start())
    return "".join(characters)


def is_negated(text, start=0, end=None):
    """Whether text[start:end] carries a negator, read in its full context."""
    return bool(NEGATION_RE.search(normalize_negation(text)[start:end]))


def negation_type(scope, *, context):
    """Audit detail for a negated skill; ``scope`` is already normalized."""
    if context != "job":
        return "ability"
    if NOT_MANDATORY_RE.search(scope) and not PROHIBITION_RE.search(scope):
        return "not_mandatory"
    return "excluded" if NEGATION_RE.search(scope) else "unspecified"


def clause_bounds(source, position, stop):
    source = normalize_negation(source)
    boundaries = list(CLAUSE_SEPARATOR_RE.finditer(source))
    start = max((m.end() for m in boundaries if m.end() <= position), default=0)
    end = min((m.start() for m in boundaries if m.start() >= stop), default=len(source))
    return start, end


def _has_predicate(text):
    return bool(FINITE_VERB_RE.search(text) or PAIRED_NEGATOR in text or MARKER_RE.search(text) or re.search(r"\b(?:I|we)\s+\w", text, re.IGNORECASE))


def _scope_cuts(clause):
    """Offsets in ``clause`` where a new, self-contained predicate begins."""
    events = [
        (match.start() if kind in {"conjunction", "restart", "plain", "possession", "neither"} else match.end(), match.end(), kind)
        for kind, pattern in (
            ("verb", FINITE_VERB_RE), ("marker", POSTPOSED_MARKER_RE), ("conjunction", CONJUNCTION_RE),
            ("restart", SUBJECT_RESTART_RE), ("plain", PLAIN_SUBJECT_RE), ("possession", POSSESSION_RESTART_RE),
            ("neither", _NEITHER_START_RE),
        )
        for match in pattern.finditer(clause)
    ]
    cuts, start = [], 0
    for left_end, right_start, kind in sorted(events):
        if left_end <= start:
            continue
        left, right = clause[start:left_end], clause[right_start:]
        if not re.search(r"\w", left):
            continue
        negated = NEGATION_RE.search(left)
        if kind == "verb":
            # Keep both members of a na...na pair in one scope.
            inside_pair = PAIRED_NEGATOR in left and right.lstrip().startswith(PAIRED_NEGATOR)
            split = _has_predicate(right) and not inside_pair
        elif kind == "restart":
            split = True
        elif kind == "plain":
            split = bool(NEGATED_IDENTITY_RE.search(left))
        elif kind == "neither":
            split = True
        elif kind == "possession":
            split = not negated
        elif kind == "conjunction":
            # Two requirements: "A required, B preferred". A preposed negation
            # ("must not do A, B preferred") may still govern B.
            split = bool(MARKER_RE.search(right)) and bool(
                MARKER_AT_END_RE.search(left) or (MARKER_RE.search(left) and not negated)
            )
            # "na A hu na B, C garchu": the pair is complete and C is separate.
            split = split or bool(
                _COMPLETE_NA_PAIR_RE.search(left) and FINITE_VERB_RE.search(right) and PAIRED_NEGATOR not in right
            )
        else:
            # Punctuation-free "A required B preferred": both postposed.
            before = POSTPOSED_MARKER_RE.sub("", left)
            split = (
                bool(re.search(r"\w", before)) and not QUALIFIER_RE.match(right)
                and bool(MARKER_AT_END_RE.search(right)) and not CONJUNCTION_RE.match(right.lstrip())
            )
        if split:
            cuts.append(right_start)
            start = right_start
    return cuts


def predicate_scope(source, position, stop):
    """Bounds of the narrowest predicate that contains source[position:stop]."""
    start, end = clause_bounds(source, position, stop)
    source = normalize_negation(source)
    cuts = [start + cut for cut in _scope_cuts(source[start:end])]
    return (
        max((cut for cut in cuts if cut <= position), default=start),
        min((cut for cut in cuts if cut >= stop), default=end),
    )


def _locate(text, phrase):
    source = text or ""
    needle = (phrase or "").strip().casefold()
    position = source.casefold().find(needle) if needle else -1
    return source, position, position + len(needle)


def source_clause(text, phrase):
    """Return the smallest conservative source clause containing phrase."""
    source, position, stop = _locate(text, phrase)
    if position < 0:
        return source.strip(), False
    start, end = clause_bounds(source, position, stop)
    return source[start:end].strip(" ,"), True


def source_scope(text, phrase):
    """Return (evidence, normalized scope) for the predicate holding phrase."""
    source, position, stop = _locate(text, phrase)
    if position < 0:
        return source.strip(), normalize_negation(source)
    start, end = predicate_scope(source, position, stop)
    evidence = re.sub(
        r"^(?:(?:ra|ani|and)\b|(?:र|अनि)(?=\s))\s*", "", source[start:end].strip(" ,"), flags=re.IGNORECASE,
    )
    return evidence, normalize_negation(source)[start:end]


# --- Qualifier fidelity ----------------------------------------------------
_ANY_QUALIFIER = "(?:" + "|".join(q.source.pattern for q in QUALIFIERS) + ")"
_QUALIFIERS_BEFORE_RE = re.compile(rf"(?:{_ANY_QUALIFIER}(?:\s+(?:ko|ka|ki)\b)?\s+)+$", re.IGNORECASE)
# English puts the object after the verb: "cook" + "Nepali food".
_OBJECT_AFTER_RE = re.compile(
    rf"\s+(?:(?:the|an?)\s+)?{_ANY_QUALIFIER}(?:\s+(?!(?:and|or|but|for|to|in|on|at|of|by|with|from|is|are)\b)[a-z-]+)?",
    re.IGNORECASE,
)
_WINDOW = 80  # characters inspected on either side of a phrase


def _occurrences(text, phrase):
    needle = (phrase or "").strip()
    if not needle:
        return []
    return [m.span() for m in re.finditer(rf"(?<!\w){re.escape(needle)}(?!\w)", text, re.IGNORECASE)]


def _whole_phrase(text, item, others, *, english):
    """Widen a phrase to the qualifiers directly attached to it in the text.

    Stays inside the predicate and outside other extracted phrases. A phrase that
    occurs more than once is left alone: its position is not known.
    """
    found = _occurrences(text, item.phrase)
    if len(found) != 1:
        return item.phrase
    start, stop = found[0]
    low, high = predicate_scope(text, start, stop)
    for other in others:
        for other_start, other_stop in _occurrences(text, other.phrase):
            if other_stop <= start:
                low = max(low, other_stop)
            elif other_start >= stop:
                high = min(high, other_start)
    before = text[max(low, start - _WINDOW):start]
    match = _QUALIFIERS_BEFORE_RE.search(before)
    if match:
        start -= len(before) - match.start()
    if english:
        match = _OBJECT_AFTER_RE.match(text[stop:min(high, stop + _WINDOW)])
        if match:
            stop += match.end()
    return text[start:stop]


def restore_qualifiers(text, item, others=(), *, language="unknown"):
    """Return ``(item, restored)`` with stated qualifiers the provider dropped.

    Only words present in the text are added, so the result is never more
    specific than its source. Requirement, evidence and negation are untouched.
    """
    phrase = _whole_phrase(text, item, others, english=language == "en")
    normalized = item.normalized_english
    if item.phrase.casefold() not in text.casefold():
        return item, []
    found = sorted(
        (match.start(), qualifier) for qualifier in QUALIFIERS
        if (match := qualifier.source.search(phrase)) and not qualifier.covers.search(normalized)
    ) if phrase else []
    restored = [qualifier.english for _, qualifier in found]
    if restored:
        normalized = " ".join([*restored, normalized])
    if len(phrase) > 200 or len(normalized) > 200:
        return item, []
    return item.model_copy(update={"phrase": phrase, "normalized_english": normalized}), restored


def _states_specific(clause, normalized, terms):
    """Whether ``clause`` states one of ``terms``, in either script."""
    return any(term in clause for term in terms) or any(
        qualifier.covers.search(normalized) and qualifier.source.search(clause)
        for qualifier in QUALIFIERS if any(qualifier.covers.search(term) for term in terms)
    )


def _license_governs(scope, phrase):
    """Whether a licence in ``scope`` covers ``phrase``; ambiguity means yes."""
    licenses = list(LICENSE_RE.finditer(scope))
    if not licenses:
        return False
    position = scope.casefold().find((phrase or "").strip().casefold())
    if position < 0 or licenses[-1].end() > position:
        return True  # "electrical and plumbing licence": may modify both.
    gap = scope[licenses[-1].end():position]
    if LICENSE_COMPLEMENT_RE.search(gap):
        return True
    separators = list(CONJUNCTION_RE.finditer(gap))
    if not separators:
        return True
    only_commas = all(match.group() == "," for match in separators)
    return only_commas and not (MARKER_RE.search(gap) or MARKER_RE.search(scope[position:]))


def classify_skill(text, item, *, context):
    clause, literal = source_clause(text, item.phrase)
    evidence, scope = source_scope(text, item.phrase)
    normalized = item.normalized_english
    if _license_governs(evidence, item.phrase) or LICENSE_RE.search(item.phrase) or LICENSE_RE.search(normalized):
        assertion = "required_qualification" if context == "job" and not NEGATION_RE.search(scope) and (item.requirement == "required" or REQUIRED_RE.search(scope)) else "qualification"
        return {"assertion_type": assertion, "assignment_eligible": False, "source_evidence": evidence,
                "source_evidence_literal": literal, "reason": "authorization_is_not_skill"}
    phrase_folded = item.phrase.casefold()
    clause_folded = clause.casefold()
    normalized_folded = normalized.casefold()
    for generic, specific_terms in SPECIFICITY_RULES.items():
        if literal and generic in phrase_folded and not _states_specific(clause_folded, normalized_folded, specific_terms) and any(term in normalized_folded for term in specific_terms):
            return {"assertion_type": "underspecified_concept", "assignment_eligible": False,
                    "source_evidence": clause, "source_evidence_literal": literal,
                    "reason": "normalized_concept_more_specific_than_source"}
    if item.negated or NEGATION_RE.search(scope):
        assertion = "excluded_job_requirement" if context == "job" else "negated_worker_ability"
        return {"assertion_type": assertion, "assignment_eligible": False, "source_evidence": evidence,
                "source_evidence_literal": literal, "reason": "negated_clause",
                "negation_type": negation_type(scope, context=context)}
    if LEARNING_RE.search(clause):
        return {"assertion_type": "learning_interest", "assignment_eligible": False, "source_evidence": clause,
                "source_evidence_literal": literal, "reason": "learning_is_not_possessed_skill"}
    if UNCERTAINTY_RE.search(clause):
        return {"assertion_type": "uncertain_ability", "assignment_eligible": False, "source_evidence": clause,
                "source_evidence_literal": literal, "reason": "uncertain_clause"}
    if context == "job":
        requirement_text = scope if MARKER_RE.search(scope) else clause
        if item.requirement == "preferred" or PREFERRED_RE.search(requirement_text):
            assertion = "preferred_job_skill"
        elif item.requirement == "required" or REQUIRED_RE.search(requirement_text):
            assertion = "required_job_skill"
        else:
            assertion = "job_skill_unspecified"
    else:
        assertion = "positive_worker_ability" if item.requirement in {"claimed", "unspecified"} else "worker_preference"
    return {"assertion_type": assertion, "assignment_eligible": True, "source_evidence": evidence,
            "source_evidence_literal": literal, "reason": None}


def _is_task(item, skills):
    """Whether an "occupation" is a task the text describes, not a stated title."""
    if names_activity(item.normalized_english) or names_activity(item.phrase):
        return True
    phrase = item.phrase.strip().casefold()
    return not names_person(phrase) and any(
        " " in skill.phrase.strip() and skill.phrase.strip().casefold() in phrase for skill in skills
    )


def classify_occupation(text, item, *, context, skills=()):
    """``skills`` are the tasks extracted from the same text."""
    clause, literal = source_clause(text, item.phrase)
    evidence, scope = source_scope(text, item.phrase)
    normalized = item.normalized_english.casefold()
    reason = None
    if NEGATION_RE.search(scope):
        assertion, eligible = "negated_occupation", False
    elif FORMER_RE.search(clause):
        assertion, eligible = "former_occupation", False
    elif ASPIRATION_RE.search(clause):
        assertion, eligible = "career_aspiration", False
    elif "machine work" in normalized or UNCERTAINTY_RE.search(clause):
        assertion, eligible = "unsupported_occupation", False
    elif _is_task(item, skills):
        assertion, eligible = "unsupported_occupation", False
        reason = "task_is_not_job_title"
    elif context == "job":
        assertion = "target_occupation" if item.explicit else "inferred_target_occupation"
        eligible = True
    elif item.explicit:
        assertion, eligible = "explicit_self_reported_occupation", True
    else:
        assertion, eligible = "inferred_occupation_suggestion", True
    detail = {"negation_type": "not_sought" if context == "job" else "identity"} if assertion == "negated_occupation" else {}
    return {"assertion_type": assertion, "suggestion_eligible": eligible, **detail,
            "reason": reason,
            "verified_identity": False, "source_evidence": evidence,
            "source_evidence_literal": literal}


def validate_experience(text, item, *, context):
    clause, literal = source_clause(text, item.phrase)
    supported_years = item.years if item.years is None or YEAR_RE.search(clause) else None
    if context == "job":
        evidence, scope = source_scope(text, item.phrase)
        if NEGATION_RE.search(scope):
            assertion, clause = "experience_not_mandatory", evidence
            if negation_type(scope, context=context) != "not_mandatory":
                assertion = "negated_experience"
        else:
            assertion = "preferred_experience" if PREFERRED_RE.search(clause) else "minimum_experience_requirement"
    else:
        assertion = "claimed_experience"
    return {**item.model_dump(), "normalized_expression": item.phrase,
            "source_evidence": clause, "source_evidence_literal": literal,
            "assertion_type": assertion, "validated_years": supported_years,
            "duration_supported": item.years is None or supported_years is not None,
            "verification_status": "self_reported_unverified" if context == "worker" else "job_requirement_unverified"}


def validate_qualification(text, item, *, context):
    clause, literal = source_clause(text, item.phrase)
    translation_supported = bool(
        not literal
        and GRADE_TEN_NORMALIZED_RE.search(item.phrase)
        and GRADE_TEN_SOURCE_RE.search(text)
    )
    if context == "job":
        _, scope = source_scope(text, item.phrase)
        requirement_text = scope if MARKER_RE.search(scope) else clause
        assertion = "unknown_qualification_requirement" if NEGATION_RE.search(scope) else "preferred_qualification" if PREFERRED_RE.search(requirement_text) else "required_qualification" if REQUIRED_RE.search(requirement_text) else "unknown_qualification_requirement"
    else:
        assertion = "explicit_qualification" if literal or translation_supported else "unknown_qualification"
    return {**item.model_dump(), "normalized_expression": item.phrase,
            "source_evidence": clause, "source_evidence_literal": literal,
            "translation_supported": translation_supported,
            "assertion_type": assertion,
            "verification_status": "self_reported_unverified" if context == "worker" else "job_requirement_unverified"}


def esco_safety(relation):
    equivalent = relation == "equivalent"
    return {
        "confirmation_eligible": equivalent,
        "exact_requirement_eligible": False,
        "mapping_status": "equivalent_pending_confirmation" if equivalent else "non_equivalent_review_only",
    }
