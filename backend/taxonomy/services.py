"""Resolve skill names and aliases against one request-local taxonomy snapshot."""

import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property, lru_cache

from django.conf import settings
from django.db.models import F
from django.utils import timezone
from rapidfuzz import fuzz

from .contextual_validation import is_negated
from .models import SkillAlias, SkillTag, UnmatchedSkillTerm

DEFAULT_SKILL_MATCH_THRESHOLD = 85.0
DEFAULT_SKILL_MATCH_MIN_MARGIN = 5.0
EXACT_ACTION_PREFIXES = ("install ",)
# Only ignore linking words when comparing complete multi-word labels.
# Never discard negation, trade-specific words or the number of occurrences.
# "गर्ने" only turns a noun into a verb: "घर सफा" and "घर सफा गर्ने" are one task.
CONNECTORS = frozenset({"at", "in", "of", "the", "a", "an", "for", "ko", "ma", "गर्ने", "गर्नु", "गर्न"})
# Punctuation removal splits English contractions before the shared negation check.
EXTRA_NEGATION = re.compile(r"\b(?:without|can ?t|don ?t|doesn ?t|won ?t|didn ?t|sakdina|सक्दिन)\b")
MIN_REVIEW_SIMILARITY = 80.0
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
# Invisible hints for drawing a conjunct. "भर्‍याङ" is one word with or without them.
JOINERS = dict.fromkeys(map(ord, "\u200c\u200d"))
# "लुगा धुने मेसिन" is a machine that washes clothes, not the task of washing them.
THING_AFTER_TASK = re.compile(
    r" (?:मेसिन|मेशिन|मिसिन|औजार|उपकरण|सामान|साबुन|पाउडर|धागो)(?:हरू|हरु)?(?:को|का|की|मा|ले|लाई)? "
)


def preprocess_skill_phrase(phrase: str) -> str:
    """Lowercase and treat punctuation, underscores and whitespace as separators."""
    # Python's regex word class drops vowel signs in Devanagari.
    text = unicodedata.normalize("NFC", (phrase or "").lower().translate(JOINERS))
    words = "".join(
        ch if ch.isalnum() or unicodedata.category(ch).startswith("M") else " "
        for ch in text
    )
    return " ".join(words.split())


def _tokens(normalized):
    return tuple(sorted(word for word in normalized.split() if word not in CONNECTORS))


@dataclass
class SkillMatchResult:
    skill: SkillTag | None
    method: str
    confidence: float
    normalized_phrase: str
    candidate: SkillTag | None = None


@dataclass(frozen=True)
class _Label:
    text: str
    normalized: str
    tokens: tuple[str, ...]
    nepali: bool = False

    @classmethod
    @lru_cache(maxsize=8192)
    def from_text(cls, text):
        """Cached by its text, so an edited name is parsed anew. For taxonomy names only,
        never for what a person typed."""
        normalized = preprocess_skill_phrase(text)
        return cls(text, normalized, _tokens(normalized), bool(DEVANAGARI.search(normalized)))

    def occurs_in(self, normalized_text):
        """Whether the label stands in the text as whole words, naming the task itself."""
        if not self.normalized:
            return False
        text, words = f" {normalized_text} ", f" {self.normalized} "
        if not self.nepali:
            return words in text
        start = text.find(words)
        while start >= 0:
            if not THING_AFTER_TASK.match(text, start + len(words) - 1):
                return True
            start = text.find(words, start + 1)
        return False


@dataclass(frozen=True)
class _Candidate:
    skill: SkillTag
    score: float
    review_score: float


class SkillMatcher:
    """Reuse the same active labels and ranking across a batch of phrases.

    This object lives only for the current request. An admin edit or deactivation
    is visible on the next request without a cache invalidation protocol.
    """

    def __init__(self):
        self._rankings = {}

    @cached_property
    def entries(self):
        aliases, established = defaultdict(list), defaultdict(int)
        for skill_id, phrase, language in SkillAlias.objects.filter(skill__is_active=True).order_by(
            "id"
        ).values_list("skill_id", "phrase", "language"):
            aliases[skill_id].append(_Label.from_text(phrase))
            established[skill_id] += language != SkillAlias.Language.NEPALI

        skills = SkillTag.objects.filter(is_active=True).select_related(
            "subcategory__category"
        ).order_by("id")
        entries = [(skill, [_Label.from_text(skill.name), *aliases[skill.id]]) for skill in skills]
        # Only the order of lists: most aliases first, then oldest ID. It never decides
        # which skill a shared name leads to. Nepali aliases do not count, so adding
        # them cannot reorder existing results.
        entries.sort(key=lambda entry: -established[entry[0].id])
        return entries

    @cached_property
    def shared_labels(self):
        """Normalized names and aliases that belong to more than one active skill."""
        owners = defaultdict(set)
        for skill, labels in self.entries:
            for label in labels:
                owners[label.normalized].add(skill.pk)
        return {label for label, skills in owners.items() if len(skills) > 1}

    @cached_property
    def _exact(self):
        lookup = {}
        for skill, labels in self.entries:
            lookup.setdefault(labels[0].normalized, (skill, "exact_name"))
        for skill, labels in self.entries:
            for alias in labels[1:]:
                lookup.setdefault(alias.normalized, (skill, "exact_alias"))
        return lookup

    @cached_property
    def _entries_without_nepali(self):
        return [(skill, [label for label in labels if not label.nepali]) for skill, labels in self.entries]

    def _comparable_entries(self, normalized):
        """Labels worth comparing by spelling. Text in Latin letters is never like one in Devanagari."""
        return self.entries if DEVANAGARI.search(normalized) else self._entries_without_nepali

    def search(self, phrase, *, subcategory_id=None):
        """Every search fragment must occur in the same name or alias.

        For people who choose from the results. Text in Devanagari also finds the
        Nepali display names, which ``match`` never sees.
        """
        normalized = preprocess_skill_phrase(phrase)
        parts = _tokens(normalized)
        if not parts:
            return []
        by_display_name = bool(DEVANAGARI.search(normalized))
        matches = []
        for skill, labels in self.entries:
            if subcategory_id is not None and skill.subcategory_id != subcategory_id:
                continue
            if by_display_name and skill.name_ne:
                labels = [*labels, _Label.from_text(skill.name_ne)]
            if any(
                normalized in label.normalized
                or all(any(token.startswith(part) for token in label.tokens) for part in parts)
                for label in labels
            ):
                matches.append(skill)
        return sorted(matches, key=lambda skill: (skill.name.casefold(), skill.pk))

    def text_matches(self, normalized_text):
        """Count a skill once, even if both its name and alias appear in a job.

        A label that several skills share says nothing about which one is meant.
        """
        for skill, labels in self.entries:
            for index, label in enumerate(labels):
                if label.occurs_in(normalized_text):
                    if label.normalized in self.shared_labels:
                        continue
                    yield skill, label.text, "exact_alias" if index else "exact_name"
                    break

    def shared_labels_in(self, normalized_text):
        """Labels in the text that several skills have. A person must choose the skill."""
        return sorted({
            label.normalized for _, labels in self.entries for label in labels
            if label.normalized in self.shared_labels and label.occurs_in(normalized_text)
        })

    @staticmethod
    def _score_label(normalized, tokens, words, label):
        """Return separate assignment and manual-review scores for one label."""
        if normalized == label.normalized or (len(tokens) >= 2 and tokens == label.tokens):
            return 100.0, 100.0

        score = fuzz.ratio(normalized, label.normalized)
        common = len(words.intersection(label.tokens))
        related = 0.0
        if common:
            # Containment is useful for browsing, but a missing qualifier can
            # change the trade. "Electrical wiring" need not mean panel wiring.
            if len(tokens) != len(label.tokens) and common == min(len(tokens), len(label.tokens)):
                score = min(score, 80.0)
            coverage = 2 * common / (len(tokens) + len(label.tokens))
            related = 50 + 25 * coverage
            if common == len(tokens):
                related = 75 + 10 * coverage
            if len(tokens) == len(label.tokens) and len(tokens) >= 2:
                # Reordered typos are worth showing for review. Do not boost
                # the automatic score for anything short of token equality.
                related = max(related, fuzz.ratio(" ".join(tokens), " ".join(label.tokens)))
        elif len(tokens) == 1 and len(tokens[0]) >= 3:
            word = tokens[0]
            if any(token.startswith(word) for token in label.tokens):
                related = 65.0
            elif any(fuzz.ratio(word, token) >= 85 for token in label.tokens):
                related = 70.0

        if DEVANAGARI.search(normalized):
            # One sign can change the trade: "कपडा काट्ने" cuts cloth and "कपाल
            # काट्ने" cuts hair. ``match`` never assigns by such a score; this
            # only orders the suggestions. A label with all the words (75 and up)
            # comes before one that only looks similar.
            if common < len(tokens):
                related = min(max(related, score if score >= MIN_REVIEW_SIMILARITY else 0), 74.0)
            score = min(score, 80.0 if common == len(tokens) else 74.0)

        return score, max(score if score >= MIN_REVIEW_SIMILARITY else 0, related)

    def _rank(self, normalized, *, for_denial=False):
        if not for_denial and (EXTRA_NEGATION.search(normalized) or is_negated(normalized)):
            return []
        key = normalized, for_denial
        if key in self._rankings:
            return self._rankings[key]

        tokens = _tokens(normalized)
        if not tokens:
            return []

        ranked = []
        words = {word for word in tokens if len(word) >= 2}
        for skill, labels in self._comparable_entries(normalized):
            score = review_score = 0.0
            for label in labels:
                similarity, related = self._score_label(normalized, tokens, words, label)
                if for_denial:
                    similarity = max(similarity, fuzz.ratio(normalized, label.normalized))
                score = max(score, similarity)
                review_score = max(review_score, related)
            ranked.append(_Candidate(skill, score, review_score))

        ranked.sort(key=lambda row: (-row.score, row.skill.name.casefold(), row.skill.pk))
        self._rankings[key] = ranked
        return ranked

    def suggestions(self, phrase, *, limit=5, subcategory_id=None):
        """One row per skill. Review options can include partial token matches."""
        normalized = preprocess_skill_phrase(phrase)
        if not normalized or limit <= 0:
            return []
        ranked = self._rank(normalized)
        if subcategory_id is not None:
            ranked = [row for row in ranked if row.skill.subcategory_id == subcategory_id]
        matched = self.match(normalized).skill
        choices = [
            (row.skill, row.review_score)
            for row in ranked
            if row.review_score and (
                not matched
                or row.skill.subcategory_id == matched.subcategory_id
                or row.review_score >= DEFAULT_SKILL_MATCH_THRESHOLD
            )
        ]
        choices.sort(key=lambda item: (item[0] != matched, -item[1]))
        return choices[:limit]

    def match(self, normalized, *, threshold=None, for_denial=False):
        """Best skill for a phrase.

        ``for_denial`` asks which skill an already denied phrase is about. It
        accepts negated and partial wording, because missing the skill would leave
        it unblocked. Never assign a skill from it.
        """
        if not normalized:
            return SkillMatchResult(None, "unmatched", 0.0, normalized)

        # A shared name is left to a person, without a leading candidate that an
        # administrator could confirm by accident.
        undecided = SkillMatchResult(None, "unmatched", 100.0, normalized)
        if normalized in self.shared_labels:
            return undecided
        exact = self._exact.get(normalized)
        if exact:
            skill, method = exact
            return SkillMatchResult(skill, method, 100.0, normalized, skill)

        for prefix in EXACT_ACTION_PREFIXES:
            if normalized.startswith(prefix):
                named = normalized.removeprefix(prefix).strip()
                if named in self.shared_labels:
                    return undecided
                action = self._exact.get(named)
                if action:
                    return SkillMatchResult(action[0], "exact_action_phrase", 100.0, normalized, action[0])

        ranked = self._rank(normalized, for_denial=for_denial)
        if not ranked:
            return SkillMatchResult(None, "unmatched", 0.0, normalized)
        best = ranked[0]
        runner_up = ranked[1].score if len(ranked) > 1 else 0.0
        if threshold is None:
            threshold = getattr(settings, "SKILL_MATCH_THRESHOLD", DEFAULT_SKILL_MATCH_THRESHOLD)
        same_words = best.score == 100  # Only equal words score 100, see _score_label.
        if same_words and runner_up == 100:
            return undecided
        # Similar spelling never assigns a phrase with Devanagari, whatever the
        # threshold: one sign can change the trade. A denial may still block by it.
        may_assign = same_words or for_denial or not DEVANAGARI.search(normalized)
        if may_assign and best.score >= threshold and best.score - runner_up >= DEFAULT_SKILL_MATCH_MIN_MARGIN:
            method = "token_match" if same_words else "fuzzy"
            return SkillMatchResult(best.skill, method, best.score, normalized, best.skill)
        # Give reviewers the same leading suggestion the worker saw. Keep the
        # closest lexical candidate for diagnostics when no option was shown.
        # Several skills in first place have no leader. There is one row per skill.
        by_review = any(row.review_score for row in ranked)
        scores = [row.review_score if by_review else row.score for row in ranked]
        top = max(scores)
        leaders = [row.skill for row, score in zip(ranked, scores) if math.isclose(score, top)]
        return SkillMatchResult(None, "unmatched", top, normalized, leaders[0] if len(leaders) == 1 else None)


def _record_unmatched_term(
    *,
    raw_term,
    normalized_term,
    candidate,
    score,
    user,
    reopen_for_review=False,
):
    term, created = UnmatchedSkillTerm.objects.get_or_create(
        normalized_term=normalized_term,
        defaults={
            "raw_term": raw_term,
            "best_candidate": candidate,
            "best_candidate_score": score,
            "submitted_by": user,
        },
    )

    if not created:
        updates = {
            "occurrence_count": F("occurrence_count") + 1,
            "raw_term": raw_term,
            "best_candidate": candidate,
            "best_candidate_score": score,
            "updated_at": timezone.now(),
        }
        if reopen_for_review:
            updates["status"] = UnmatchedSkillTerm.Status.PENDING

        UnmatchedSkillTerm.objects.filter(pk=term.pk).update(**updates)
    return term


def get_similar_skill_suggestions(phrase, *, limit=5, subcategory_id=None):
    """Closest skills by plain spelling similarity, each with its best label.

    Semantic retrieval adds these to the E5 results, and the retrieval evaluations
    were measured with this ranking. Keep it independent of the rules by which
    ``SkillMatcher`` assigns skills and suggests matches to people.
    """
    normalized = preprocess_skill_phrase(phrase)
    if not normalized or limit <= 0:
        return []
    ranked = [
        (skill, max(fuzz.ratio(normalized, label.normalized) for label in labels))
        for skill, labels in SkillMatcher()._comparable_entries(normalized)
        if subcategory_id is None or skill.subcategory_id == subcategory_id
    ]
    ranked.sort(key=lambda row: (-row[1], row[0].name.casefold(), row[0].pk))
    return ranked[:limit]


def record_skill_for_review(phrase, *, user=None, matcher=None):
    """Reopen even a confident match without overwriting prior review attribution."""
    normalized = preprocess_skill_phrase(phrase)
    if not normalized:
        return None
    result = (matcher or SkillMatcher()).match(normalized)
    return _record_unmatched_term(
        raw_term=phrase,
        normalized_term=normalized,
        candidate=result.candidate,
        score=result.confidence,
        user=user,
        reopen_for_review=True,
    )


def normalize_skill_phrase(
    phrase, *, threshold=None, user=None, record_unmatched=True, matcher=None, for_denial=False
) -> SkillMatchResult:
    """Resolve exact names, aliases, action phrases, reordered tokens and typos."""
    normalized = preprocess_skill_phrase(phrase)
    result = (matcher or SkillMatcher()).match(
        normalized, threshold=threshold, for_denial=for_denial
    )
    if normalized and result.skill is None and record_unmatched:
        _record_unmatched_term(
            raw_term=phrase,
            normalized_term=normalized,
            candidate=result.candidate,
            score=result.confidence,
            user=user,
        )
    return result


def normalize_skill_phrases(
    phrases, *, threshold=None, user=None, record_unmatched=True, matcher=None
):
    """Resolve multiple phrases into matched skills and unmatched raw inputs."""
    matcher = matcher or SkillMatcher()
    matched = []
    unmatched = []
    for phrase in phrases:
        result = normalize_skill_phrase(
            phrase, threshold=threshold, user=user, record_unmatched=record_unmatched,
            matcher=matcher,
        )
        if result.skill is not None:
            matched.append(result.skill)
        else:
            unmatched.append(phrase)
    return matched, unmatched
