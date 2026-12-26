"""Curated Nepali (Devanagari) aliases of the local skills. See docs/NEPALI_SKILL_SEARCH.md.

An alias assigns a skill, so it must mean the same task. A display name
(``name_ne``) need not, and is never copied here. Phrases that are unclear, or
wider or narrower than a skill, are listed under ``review`` and never loaded.
"""

import json
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.contrib.admin.models import DELETION, LogEntry
from django.db import transaction

from .contextual_validation import is_negated
from .models import SkillAlias, SkillTag, UnmatchedSkillTerm
from .occupational_lexicon import QUALIFIERS
from .services import DEVANAGARI, _tokens, preprocess_skill_phrase
from .translations import _clean, _key, _paths, format_path

DEFAULT_ALIASES_FILE = Path(__file__).resolve().parent / "data" / "skill_aliases_ne.json"
REVIEW_KINDS = ("ambiguous", "broader", "narrower", "unresolved")


class AliasDataError(ValueError):
    """The file or the taxonomy does not say clearly which skill gets which phrase."""


@dataclass
class AliasReport:
    added: int = 0
    unchanged: int = 0
    skipped: list = field(default_factory=list)  # (phrase, skill path, reason)
    unknown: list = field(default_factory=list)  # paths in the file but not in the taxonomy
    review: list = field(default_factory=list)  # entries of the file's ``review`` list


def _phrase(value):
    return _clean(unicodedata.normalize("NFC", value))


def read_aliases(path=DEFAULT_ALIASES_FILE):
    """``({key: (path, [phrase])}, review)``. Refuses a file with any unclear entry."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AliasDataError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("skills"), list) or not isinstance(data.get("review", []), list):
        raise AliasDataError("The file needs a list 'skills' and may have a list 'review'.")

    problems, review, held = [], [], {}
    for entry in data.get("review", []):
        phrase = entry.get("phrase") if isinstance(entry, dict) else None
        if not isinstance(phrase, str) or not preprocess_skill_phrase(phrase) or entry.get("kind") not in REVIEW_KINDS:
            problems.append(f"A 'review' entry needs a 'phrase' and a 'kind' ({', '.join(REVIEW_KINDS)}).")
            continue
        review.append(entry)
        held[preprocess_skill_phrase(phrase)] = entry["kind"]

    skills, owners, seen = {}, {}, set()
    for entry in data["skills"]:
        names = [entry.get(k) for k in ("category", "subcategory", "skill")] if isinstance(entry, dict) else [None]
        phrases = entry.get("aliases") if isinstance(entry, dict) else None
        if not all(isinstance(n, str) and n.strip() for n in names) or not isinstance(phrases, list):
            problems.append("An entry of 'skills' needs 'category', 'subcategory', 'skill' and a list 'aliases'.")
            continue
        skill_path = tuple(map(_clean, names))
        where = format_path(skill_path)
        if _key(skill_path) in skills:
            problems.append(f"Listed more than once: {where}")
        skills[_key(skill_path)] = (skill_path, [])
        for phrase in phrases:
            if not isinstance(phrase, str) or not DEVANAGARI.search(phrase):
                problems.append(f"Not a phrase in Devanagari: {phrase!r} ({where})")
                continue
            phrase, normalized = _phrase(phrase), preprocess_skill_phrase(phrase)
            if len(phrase) > SkillAlias._meta.get_field("phrase").max_length:
                problems.append(f"Too long: {phrase} ({where})")
            if is_negated(phrase):
                problems.append(f"Reads as a denial: {phrase} ({where})")
            if normalized in held:
                problems.append(f"Held for review as {held[normalized]}: {phrase} ({where})")
            other = owners.setdefault(_tokens(normalized), skill_path)
            if other != skill_path:
                problems.append(f"Used for two skills: {phrase} ({format_path(other)}; {where})")
            elif normalized in seen:
                problems.append(f"Listed more than once: {phrase} ({where})")
            seen.add(normalized)
            skills[_key(skill_path)][1].append(phrase)
    if problems:
        raise AliasDataError("\n".join(problems))
    return skills, review


def _deleted_in_admin():
    """``(phrase, skill name)`` of aliases that an administrator deleted, from the admin's log."""
    removed = set()

    def add(label):
        phrase, arrow, skill = str(label).rpartition(" → ")
        if arrow:
            removed.add((preprocess_skill_phrase(phrase), skill))

    log = LogEntry.objects.filter(content_type__app_label="taxonomy")
    for label in log.filter(content_type__model="skillalias", action_flag=DELETION).values_list("object_repr", flat=True):
        add(label)
    for message in log.filter(content_type__model="skilltag", change_message__contains='"deleted"').values_list(
        "change_message", flat=True
    ):
        try:
            changes = json.loads(message)
        except ValueError:
            continue
        for change in changes if isinstance(changes, list) else []:
            if isinstance(change, dict) and isinstance(change.get("deleted"), dict):
                add(change["deleted"].get("object", ""))
    return removed


def added_details(phrase, labels):
    """Details the phrase states that no name or alias of the skill does.

    The checks on English text read a skill's aliases to learn what it covers. An
    alias with one more detail would let "leaking tap" pass for any leak.
    """
    return [
        q.english for q in QUALIFIERS if q.source.search(phrase) and not any(q.source.search(label) for label in labels)
    ]


@transaction.atomic
def load_aliases(path=DEFAULT_ALIASES_FILE, *, dry_run=False):
    """Add the file's aliases. Never changes or deletes a row. All or nothing."""
    entries, review = read_aliases(path)
    report = AliasReport(review=review)

    by_key = defaultdict(list)
    for skill, skill_path in _paths(SkillTag):
        by_key[_key(skill_path)].append(skill)
    ambiguous = [entries[key][0] for key, rows in by_key.items() if len(rows) > 1 and key in entries]
    if ambiguous:
        raise AliasDataError("\n".join(f"{format_path(p)} matches several skills." for p in ambiguous))

    # Every label counts, also of inactive skills: they can be activated again.
    owners, reordered, labels = defaultdict(set), defaultdict(set), defaultdict(list)
    for pk, label, language in (
        *((pk, name, None) for pk, name in SkillTag.objects.values_list("pk", "name")),
        *SkillAlias.objects.values_list("skill_id", "phrase", "language"),
    ):
        normalized = preprocess_skill_phrase(label)
        owners[normalized].add(pk)
        reordered[_tokens(normalized)].add(pk)
        if language != SkillAlias.Language.NEPALI:
            labels[pk].append(label)
    reviewed = {
        term: (status, resolved) for term, status, resolved in UnmatchedSkillTerm.objects.exclude(
            status=UnmatchedSkillTerm.Status.PENDING
        ).values_list("normalized_term", "status", "resolved_skill_id")
    }
    deleted = _deleted_in_admin()

    new = []
    for key, (skill_path, phrases) in entries.items():
        if key not in by_key:
            report.unknown.append(skill_path)
            continue
        skill = by_key[key][0]
        for phrase in phrases:
            normalized = preprocess_skill_phrase(phrase)
            status, resolved = reviewed.get(normalized, (None, None))
            others = (owners.get(normalized, set()) | reordered.get(_tokens(normalized), set())) - {skill.pk}
            if skill.pk in owners.get(normalized, ()):
                report.unchanged += 1
                continue
            if not skill.is_active:
                reason = "the skill is inactive"
            elif others:
                reason = f"already leads to skill ID {', '.join(map(str, sorted(others)))}"
            elif status == UnmatchedSkillTerm.Status.REJECTED:
                reason = "an administrator rejected this term"
            elif status == UnmatchedSkillTerm.Status.RESOLVED and resolved != skill.pk:
                reason = "an administrator resolved this term differently"
            elif (normalized, skill.name) in deleted:
                reason = "an administrator deleted this alias"
            elif details := added_details(phrase, labels[skill.pk]):
                reason = f"adds a detail to the skill: {', '.join(details)}"
            else:
                new.append(SkillAlias(skill=skill, phrase=phrase, language=SkillAlias.Language.NEPALI))
                continue
            report.skipped.append((phrase, skill_path, reason))
    report.added = len(new)
    if not dry_run:
        SkillAlias.objects.bulk_create(new)
    return report
