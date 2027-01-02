"""Conservative, provider-independent validation of occupational evidence.

These rules are safety gates, not comprehensive natural-language understanding.
They preserve source evidence and abstain when a clause is conflicting or too
ambiguous for positive taxonomy assignment.
"""

import re

from .occupational_lexicon import (
    COOKING_RE, CUISINE_GROUP_RE, LEAKING, MATERIALS, NATIONALITIES, PEOPLE, QUALIFIERS, names_activity,
    names_person,
)


CLAUSE_SEPARATOR_RE = re.compile(
    r"[.!?;।\n]|\b(?:but|however|tara)\b|तर",
    re.IGNORECASE,
)
# "Not needed" / "needed" spellings, shared by every pattern below.
_NOT_NEEDED_ROMAN = r"cha+h?in?daina|chahinna"
_NOT_NEEDED_DEVANAGARI = r"चाहि[ँं]?दैन|चाहि[ँं]?न्न"
_NEEDED_ROMAN = r"cha+h?in?chh?a"
# "sakdina", "jandaina", "aaundina", "chhaina", "सक्दिन", "पकाउँदिन": the Nepali
# negative present. The Devanagari stem mark keeps out words ending in दिन (day).
_NEGATIVE_VERB_ROMAN = r"\w{2,}d(?:inn?a|ainn?a)|sakinn?a|chh?aina|xaina|(?:na)(?:sak|jan|gar)ne"
_NEGATIVE_VERB_DEVANAGARI = (
    r"[\u0900-\u097F]*(?:[\u094D\u0901\u0902](?:दिनँ?|दैनँ?|दैनन्?)|सकिनँ?|िनँ)(?![\u0900-\u097F])|नसक्ने|नगर्ने"
)
_CANNOT = (
    r"(?:ca|do|does|did|is|are|was|were|wo|would|could|should|have|has)n['’]?t|"
    # "care for people unable to walk" does not deny the speaker's ability.
    r"(?<!people )(?<!persons )(?<!patients )(?<!those )(?<!children )(?<!anyone )unable|incapable|inability|"
    r"lack(?:s|ed|ing)?\s+(?:the\s+|any\s+)?(?:\w+\s+)?(?:ability|abilities|skills?|knowledge)"
)
# Written over each member of a paired na...na by ``normalize_negation``.
PAIRED_NEGATOR = "¬"
NEGATION_RE = re.compile(
    PAIRED_NEGATOR + r"|\b(?:neither|nor|cannot|not|never|no|" + _CANNOT + r"|"
    r"aauchhaina|hoina|" + _NEGATIVE_VERB_ROMAN + "|" + _NOT_NEEDED_ROMAN + r")\b|"
    r"आउँदैन|आउदैन|छैन|होइन|गर्दिन|नजान्ने|असमर्थ|अनिवार्य\s+छैन|" + _NEGATIVE_VERB_DEVANAGARI + "|" + _NOT_NEEDED_DEVANAGARI,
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
    r"(?:\b(?:aauchhaina|hoina|" + _NEGATIVE_VERB_ROMAN + "|" + _NOT_NEEDED_ROMAN + r")\b|"
    r"(?:आउँदैन|आउदैन|छैन|होइन|गर्दिनँ?|" + _NEGATIVE_VERB_DEVANAGARI + "|" + _NOT_NEEDED_DEVANAGARI + ")" + _NOT_DEVANAGARI + ")"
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
_MARKER_START_RE = re.compile(f"(?=(?:{MARKER_RE.pattern}))", re.IGNORECASE)
MARKER_AT_END_RE = re.compile(rf"(?:{MARKER_RE.pattern})\s*(?:ch+a\b|छ)?[\s,]*$", re.IGNORECASE)
POSTPOSED_MARKER_RE = re.compile(
    r"\b(?:required|preferred|optional|" + _NEEDED_ROMAN + r"|parcha|chahiyo|ramro)\b|अनिवार्य|चाहिन्छ|चाहियो|पर्छ|राम्रो",
    re.IGNORECASE,
)
QUALIFIER_RE = re.compile(r"\s*(?:(?:for|to|in|of|by|with)\b|ch+a\b|छ|\W*$)", re.IGNORECASE)
SUBJECT_RESTART_RE = re.compile(r"(?:,\s*(?:and\s+)?|\band\s+)(?=(?:I|we)\b)", re.IGNORECASE)
PLAIN_SUBJECT_RE = re.compile(r"\s(?=(?:I|we)\b)", re.IGNORECASE)
POSSESSION_RESTART_RE = re.compile(r"\band\s+(?=(?:have|has|hold)\b)", re.IGNORECASE)
# "... is preferred, and cooking is not part of the job": a new subject with its own
# negation. A pronoun would point back to what was just required.
OWN_NEGATED_SUBJECT_RE = re.compile(
    r"\s*(?:and\s+)?(?!(?:and|it|its|this|that|these|those|they|he|she|such|same|the\s+same|which|who|both|all|either|neither|none|"
    r"is|are|was|were|will|should)\b)(?:[\w'’-]+\s+){1,4}?"
    r"(?:(?:is|are|was|were|will|should|would)\s+not\b|(?:is|are|was|were)n['’]?t\b)", re.IGNORECASE,
)
NEGATED_IDENTITY_RE = re.compile(r"\b(?:not|nor)\s+an?\s+\w+(?:\s+\w+)?\s*$", re.IGNORECASE)
# "licence for/to ..." may govern everything after it, including later conjuncts.
LICENSE_COMPLEMENT_RE = re.compile(r"\b(?:for|to|of|in|with|including|such)\b|[:()\-–—]", re.IGNORECASE)


# --- Negation constructions ------------------------------------------------
_REQUIREMENT_WORD = r"(?:required|mandatory|necessary|needed|compulsory)"
# Negator words that do not negate: "not only X but also Y", "X matra hoina".
_NOT_ONLY_RE = re.compile(
    r"\b(not|don['’]t|doesn['’]t)\s+(?:only|just|merely)\b(?:[^.!?;।\n]*?\b(but)\b)?", re.IGNORECASE,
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
    r"(?:\b(?:not?|neither)\b|n['’]t\b|" + PAIRED_NEGATOR + r").*(?:\b(?:mandatory|necessary|compulsory)\b|" + REQUIRED_RE.pattern + ")"
    r"|\banivarya\s+chh?aina\b|अनिवार्य\s+छैन|पर्दैन|\b(?:pardaina|" + _NOT_NEEDED_ROMAN + r")\b|" + _NOT_NEEDED_DEVANAGARI,
    re.IGNORECASE,
)
PROHIBITION_RE = re.compile(r"\bmust(?:\s+not\b|n['’]t\b)|\bnot\s+(?:allowed|permitted)\b", re.IGNORECASE)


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
    # Where a marker can start, found once. Searching all the text on both sides of
    # every conjunction made long lists quadratic.
    markers = [match.start() for match in _MARKER_START_RE.finditer(clause)]
    cuts, start = [], 0
    for left_end, right_start, kind in sorted(events):
        if left_end <= start:
            continue
        left, right = clause[start:left_end], clause[right_start:]
        if not re.search(r"\w", left):
            continue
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
            split = not NEGATION_RE.search(left)
        elif kind == "conjunction":
            # Two requirements: "A required, B preferred". A preposed negation
            # ("must not do A, B preferred") may still govern B.
            # Cutting the text can also let a marker start at the cut itself, hence 0.
            split = False
            if (markers and markers[-1] >= right_start) or MARKER_RE.match(right):
                on_left = [0, *(marker - start for marker in markers if start <= marker < left_end)]
                split = any(MARKER_AT_END_RE.match(left, at) for at in on_left) or (
                    any(MARKER_RE.match(left, at) for at in on_left) and not NEGATION_RE.search(left)
                )
            # "A is preferred, and B is not part of the job": A is complete.
            split = split or bool(OWN_NEGATED_SUBJECT_RE.match(right) and MARKER_AT_END_RE.search(left))
            # "na A hu na B, C garchu": the pair is complete and C is separate.
            split = split or PAIRED_NEGATOR in left and bool(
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
# "Everything except leaking taps", "Nepali khana bahek": the words between the
# marker and the qualifier are its noun and verb. "matra hoina" (not only) is not one.
_EXCLUDED_BEFORE_RE = re.compile(
    r"(?:\b(?:non|not|no|never|without)[\s-]+(?:an?\s+|the\s+)?"
    r"|\b(?:except(?:ing)?|excluding|besides|(?:other|rather)\s+than|apart\s+from|instead\s+of)\s+(?:[^\s,.;।]+\s+){0,3})$",
    re.IGNORECASE,
)
_EXCLUDED_AFTER_RE = re.compile(
    r"(?:\s+(?!matra|मात्र)[^\s,.;।]+){0,3}?\s+(?:baa?hek|chh?ode(?:ra|r)|siwaya?|sivaya?|excluded|excepted|"
    r"(?:बाहेक|छोडेर|सिवाय)[\u0900-\u097F]*)(?![\w\u0900-\u097F])"
    r"|(?:\s+(?!matra|मात्र)[^\s,.;।]+)?\s+(?:nabh?a(?:y?e)ko|hoina|नभएको|होइन)(?![\w\u0900-\u097F])", re.IGNORECASE,
)
# Where the work happens is not what it is done to: "paint windows at a house",
# "घरमा झ्याल रङ्गाउँछु", "weld frames in a steel factory". Without an article, "in
# house wiring" and "in car repair" name the work itself.
_WORK_WORD = r"(?:work|repairs?|maintenance|installation|service|[a-z]+ing|kaam|marmat|jadan|safai|काम|मर्मत|जडान|सफाइ|सफाई|वायरिङ)"
_PLACE_WORD = r"\b(?:in|at|near|next\s+to|close\s+to|in\s+front\s+of|inside|outside|beside|behind|under|around|from|(?<!work )(?<!works )(?<!working )(?<!repairs )on)\s+"
_AT_THE_RE = re.compile(_PLACE_WORD + r"(?:an?|the|my|our|your|his|her|their|this|that|\w+['’]s?)\s+(?:[^\s,.;।]+\s+){0,2}$", re.IGNORECASE)
_AT_RE = re.compile(_PLACE_WORD + r"(?:(?![a-z]+ing\b)[^\s,.;।]+\s+)?$", re.IGNORECASE)
_WORK_AFTER_RE = re.compile(rf"(?:\s+(?!(?:and|or|ra|र)\s)[^\s,.;।]+)?\s+{_WORK_WORD}(?![\w\u0900-\u097F])", re.IGNORECASE)
_NOUN_AFTER_RE = re.compile(r"\s+(?!(?:and|or|ra|ani|र)(?!\S))[^\s,.;।]+", re.IGNORECASE)
_LOCATIVE_RE = re.compile(r"(?:मा|बाट)$")
_LOCATIVE_AFTER_RE = re.compile(
    rf"\s+(?:ma|bata)\b|(?:\s+ko)?\s+(?!{_WORK_WORD}(?![\w\u0900-\u097F]))[^\s,.;।]+(?:\s+(?:ma|bata)\b|(?:मा|बाट)(?![\u0900-\u097F]))",
    re.IGNORECASE,
)
_PART_OF_RE = re.compile(rf"({_ANY_QUALIFIER})\s+(?:of|in|on)\s+(?:(?:an?|the|my|our|their)\s+)?$", re.IGNORECASE)
_PART_AFTER_RE = re.compile(rf"(?:\s+ko)?\s+({_ANY_QUALIFIER})", re.IGNORECASE)
_STATED = rf"(?:\bnon[\s-]?)?{_ANY_QUALIFIER}(?:\s+(?:ko|ka|ki|ma)\b)?"
_STATED_RE = re.compile(_STATED, re.IGNORECASE)
_STATED_BEFORE_RE = re.compile(rf"{_STATED}\s+$", re.IGNORECASE)
_STATED_AFTER_RE = re.compile(rf"\s+(?:(?:the|an?)\s+)?({_STATED})", re.IGNORECASE)
_SUBORDINATOR_RE = re.compile(r"\b(?:while|when|before|after|then|where|because|although|since)\b", re.IGNORECASE)
# "silk [sari] ironing", but not "silk and ironing" or "silk shop at ironing".
_DETAIL_BEFORE_RE = re.compile(
    r"(?:\s+(?!(?:in|at|near|for|with|from|to|by|on|of|and|or|but|then|ma|bata|ra|ani|tara|मा|बाट|र|अनि|तर)\s)[^\s,.;।]+){0,2}\s+", re.IGNORECASE,
)
_NEAR = 60  # characters inspected beside a word; keeps long input linear
_FOLLOWED_BY_PEOPLE_RE = re.compile(rf"\s+{PEOPLE}(?![\w\u0900-\u097F])", re.IGNORECASE)
_PEOPLE_RE = re.compile(rf"\b{PEOPLE}\b", re.IGNORECASE)


def _occurrences(text, phrase):
    needle = r"\s+".join(map(re.escape, (phrase or "").split()))
    if not needle:
        return []
    return [m.span() for m in re.finditer(rf"(?<!\w){needle}(?!\w)", text, re.IGNORECASE)]


def _own_words(text, phrase):
    """The part of the predicate that can describe ``phrase``.

    Coordinated tasks do not describe each other: in "clean the house and do
    wiring", "house" says nothing about the wiring. "Nepali and Indian food" is
    one description and stays whole.
    """
    source, position, stop = _locate(text, phrase)
    if position < 0:
        return source
    low, high = predicate_scope(source, position, stop)
    for match in (*CONJUNCTION_RE.finditer(source, low, high), *_SUBORDINATOR_RE.finditer(source, low, high)):
        before = source[max(low, match.start() - _NEAR):match.start()].rstrip() + " "
        after = " " + source[match.end():min(high, match.end() + _NEAR)].lstrip()
        if _STATED_BEFORE_RE.search(before) and _STATED_AFTER_RE.match(after):
            continue
        if match.end() <= position:
            low = max(low, match.end())
        elif match.start() >= stop:
            high = min(high, match.start())
    return source[low:high]


def _excluded(words, start, end):
    return bool(
        _EXCLUDED_BEFORE_RE.search(words[max(0, start - _NEAR):start]) or _EXCLUDED_AFTER_RE.match(words, end)
    )


def _affirmed(pattern, words):
    """Mentions in ``words`` that are not excluded ("non-leaking", "Nepali khana bahek")."""
    return [match for match in pattern.finditer(words) if not _excluded(words, *match.span())]


def _names_a_place(words, match, *, needs_noun):
    """Whether a mention only says where the work is.

    ``needs_noun``: a material or cuisine names a place only through a noun ("in a
    steel factory"); "frames in steel" describes the frames.
    """
    if _LOCATIVE_RE.search(match.group()) or _LOCATIVE_AFTER_RE.match(words, match.end()):
        return True
    if needs_noun and not _NOUN_AFTER_RE.match(words, match.end()):
        return False
    before = words[max(0, match.start() - _NEAR):match.start()]
    return bool(_AT_THE_RE.search(before) or (_AT_RE.search(before) and not _WORK_AFTER_RE.match(words, match.end())))


def _describes_another_part(words, match, qualifier, name):
    """"House windows" and "windows of a house" are windows: no evidence for a name
    that mentions the house and not the windows."""
    parts = (
        _PART_AFTER_RE.match(words, match.end()),
        _PART_OF_RE.search(words[max(0, match.start() - _NEAR):match.start()]),
    )
    return any(
        part and not any(
            other is qualifier or other.claims.search(name) for other in QUALIFIERS if other.source.search(part.group(1))
        ) for part in parts
    )


def _is_supported(qualifier, name, words):
    """Whether ``words`` affirm that ``qualifier`` describes the work in ``name``."""
    if qualifier in NATIONALITIES and COOKING_RE.search(name):
        # The language spoken or the people served do not name a cuisine.
        return any(
            qualifier.source.search(group.group()) and not _names_a_place(words, group, needs_noun=True)
            for group in _affirmed(CUISINE_GROUP_RE, words)
        )
    affirmed = _affirmed(qualifier.source, words)
    if qualifier in NATIONALITIES and not _PEOPLE_RE.search(name):
        affirmed = [match for match in affirmed if not _FOLLOWED_BY_PEOPLE_RE.match(words, match.end())]
    if qualifier in NATIONALITIES or qualifier in MATERIALS or qualifier in LEAKING:
        return any(not _names_a_place(words, match, needs_noun=True) for match in affirmed)
    return any(
        not _names_a_place(words, match, needs_noun=False) and not _describes_another_part(words, match, qualifier, name)
        for match in affirmed
    )


def is_stated_qualifier(qualifier, name):
    """Whether an English task name itself states ``qualifier`` as a detail of the work."""
    return bool(qualifier.claims.search(name)) and _is_supported(qualifier, name, name)


def _is_same_place(qualifier, name, words):
    """Whether ``name`` mentions ``qualifier`` only as a place that ``words`` state too.

    "Rodent extermination in homes" claims no speciality of homes. "House wiring" does.
    """
    needs_noun = qualifier in NATIONALITIES or qualifier in MATERIALS or qualifier in LEAKING
    return bool(_affirmed(qualifier.source, words)) and all(
        _names_a_place(name, match, needs_noun=needs_noun) for match in qualifier.claims.finditer(name)
    )


def leaves_out_detail(text, phrase, described):
    """Whether every mention of ``phrase`` carries a detail that ``described`` lacks.

    For a skill name found in the text: "silk ironing" and "silk sari ironing" are not
    just "ironing". A detail is a material, a cuisine or "leaking", right before the
    name, at most two words away, or right after it. A place ("ironing in a steel
    factory") or setting ("home AC service") is none.
    """
    def has_detail(start, stop):
        low = max(0, start - 2 * _NEAR)  # A detail is near; long input stays linear.
        words = text[low:stop + 2 * _NEAR]
        start, stop = start - low, stop - low
        return any(
            (_DETAIL_BEFORE_RE.fullmatch(words, match.end(), start) if match.end() <= start
             else match.start() >= stop and not words[stop:match.start()].strip())
            and not qualifier.source.search(described)
            and not _names_a_place(words, match, needs_noun=True)
            and not (qualifier in NATIONALITIES and _FOLLOWED_BY_PEOPLE_RE.match(words, match.end()))
            for qualifier in (*MATERIALS, *NATIONALITIES, *LEAKING) for match in _affirmed(qualifier.source, words)
        )

    found = _occurrences(text, phrase)
    return bool(found) and all(has_detail(*span) for span in found)


def is_unsupported_specialization(text, phrase, name):
    """Whether ``name`` states a recognized qualifier that the text does not affirm.

    Applies to English names from the provider and to local or ESCO skills. A lack
    of contradiction is not evidence. A phrase that is not literal is judged by the
    whole text, because its position is unknown.
    """
    claimed = [qualifier for qualifier in QUALIFIERS if qualifier.claims.search(name)]
    if not claimed:
        return False
    words = _own_words(text, phrase)
    return not all(_is_supported(q, name, words) or _is_same_place(q, name, words) for q in claimed)


def unresolved_qualifiers(text, item):
    """Stated qualifiers beside the phrase that the English name leaves out, as written.

    They are only reported. The provider's wording is never rewritten: whether such
    a word is a specialization, place, recipient or condition is for a person to say.
    """
    found = _occurrences(text, item.phrase)
    if len(found) != 1 or not _STATED_RE.search(text):
        return []
    start, stop = found[0]
    low, high = predicate_scope(text, start, stop)
    name = item.normalized_english
    before = _STATED_BEFORE_RE.search(text[max(low, start - _NEAR):start])
    after = _STATED_AFTER_RE.match(text, stop, high)
    spans = [(start - len(before.group()), start - 1)] if before else []
    spans += [match.span() for match in _STATED_RE.finditer(text, start, stop)]
    spans += [after.span(1)] if after else []
    unresolved = []
    for first, last in spans:
        words = text[first:last].strip()
        exclusion = _EXCLUDED_AFTER_RE.match(text, last, high)
        if exclusion:
            words = text[first:exclusion.end()]  # Keep "bahek" with what it excludes.
        elif leading := _EXCLUDED_BEFORE_RE.search(text[max(low, first - _NEAR):first]):
            words = leading.group() + words
        elif not words.casefold().startswith("non") and any(
            q.source.search(words) and q.claims.search(name) for q in QUALIFIERS
        ):
            continue
        unresolved.append(words)
    return [
        words for words in dict.fromkeys(unresolved)
        if not any(words != other and words in other for other in unresolved)
    ]


def _is_separate_claim(text, positive, denied):
    """Whether a denied claim is about something other than the positive one.

    "I cook, but not Nepali food" is separate: another part of the text, another
    predicate, and a stated detail that the positive claim does not have. Any one of
    these alone is not enough, because the provider may simply contradict itself.
    """
    first, second = _occurrences(text, positive.phrase), _occurrences(text, denied.phrase)
    if len(first) != 1 or len(second) != 1:
        return False
    (start, stop), (other_start, other_stop) = first[0], second[0]
    if start < other_stop and other_start < stop:
        return False
    if predicate_scope(text, start, stop) == predicate_scope(text, other_start, other_stop):
        return False
    details = {word.casefold() for word in unresolved_qualifiers(text, denied)}
    return bool(details - {word.casefold() for word in unresolved_qualifiers(text, positive)})


def _claimed_spans(text, phrase, *, denied):
    """Where ``phrase`` occurs, preferring predicates whose polarity fits the claim."""
    spans = _occurrences(text, phrase)
    if len(spans) < 2:
        return spans
    return [span for span in spans if is_negated(text, *predicate_scope(text, *span)) is denied] or spans


def is_same_claim(text, positive, denied, *, same_skill=False):
    """Whether two provider entries make the same claim, so that a denial wins.

    Entries that rest on the same words conflict whatever they are called: "repair
    leaking taps" and "leaking taps". Entries on different words conflict only if
    they name the same skill and nothing in the text sets them apart.
    """
    def folded(value):
        return " ".join(value.casefold().split())

    if folded(positive.phrase) == folded(denied.phrase):
        return True
    spans = _claimed_spans(text, positive.phrase, denied=False)
    denied_spans = _claimed_spans(text, denied.phrase, denied=True)
    if not spans or not denied_spans:
        # Not literal, so there is no position to compare: use the words.
        words, denied_words = set(folded(positive.phrase).split()), set(folded(denied.phrase).split())
        if words <= denied_words or denied_words <= words:
            return True
    overlaps = [
        (span, other) for span in spans for other in denied_spans if span[0] < other[1] and other[0] < span[1]
    ]
    if overlaps:
        # "All locks except steel locks" may set the denied part aside. That leaves the
        # conflict unproven, not settled: see :func:`contains_excluded_claim`.
        return not all(
            span[0] <= other[0] and other[1] <= span[1] and _excluded(text, *other) for span, other in overlaps
        )
    same_name = same_skill or folded(positive.normalized_english) == folded(denied.normalized_english)
    return same_name and not _is_separate_claim(text, positive, denied)


def contains_excluded_claim(text, positive, denied):
    """Whether the positive phrase contains the denied words behind an exclusion.

    This never confirms the positive claim. In "everything except plumbing and weld
    frames", a claim of welding that spans the sentence rests on the excluded words.
    """
    return not is_same_claim(text, positive, denied, same_skill=True) and not _is_separate_claim(text, positive, denied)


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
    if item.negated or NEGATION_RE.search(scope):
        assertion = "excluded_job_requirement" if context == "job" else "negated_worker_ability"
        return {"assertion_type": assertion, "assignment_eligible": False, "source_evidence": evidence,
                "source_evidence_literal": literal, "reason": "negated_clause",
                "negation_type": negation_type(scope, context=context)}
    if is_unsupported_specialization(text, item.phrase, normalized):
        return {"assertion_type": "underspecified_concept", "assignment_eligible": False,
                "source_evidence": clause, "source_evidence_literal": literal,
                "reason": "normalized_concept_more_specific_than_source"}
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


_WORKER_AFTER_RE = re.compile(
    r"\s+(?:garne\s+|गर्ने\s+)?(?:workers?|staff|helpers?|person|manche|manchhe|kamdar|मान्छे|मानिस|कामदार)(?![\w\u0900-\u097F])", re.IGNORECASE,
)


def _is_task(text, item, skills):
    """Whether an "occupation" is clearly a task, not a stated title."""
    if names_person(item.phrase) and not names_activity(item.phrase):
        return names_activity(item.normalized_english) and not names_person(item.normalized_english)
    if names_activity(item.phrase) or names_activity(item.normalized_english):
        _, position, stop = _locate(text, item.phrase)
        # "House painting worker needed": the phrase is only part of the title.
        return not (names_person(item.normalized_english) and position >= 0 and _WORKER_AFTER_RE.match(text[stop:]))
    phrase = item.phrase.strip().casefold()
    return " " in phrase and any(skill.phrase.strip().casefold() == phrase for skill in skills)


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
    elif _is_task(text, item, skills):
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
