"""Curated Nepali (Devanagari) aliases of the local skills. See docs/NEPALI_SKILL_SEARCH.md.

An alias assigns a skill, so it must mean the same task. A display name
(``name_ne``) need not, and is never copied here. Phrases that are unclear, or
wider or narrower than a skill, are listed under ``review`` and never loaded.
"""

import json
import unicodedata
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.contrib.admin.models import DELETION, LogEntry
from django.db import transaction
from django.utils import timezone

from .contextual_validation import is_negated
from .models import DatasetAlias, SkillAlias, SkillTag, UnmatchedSkillTerm
from .occupational_lexicon import QUALIFIERS
from .services import DEVANAGARI, _tokens, preprocess_skill_phrase
from .translations import _clean, _key, _paths, format_path

DEFAULT_ALIASES_FILE = Path(__file__).resolve().parent / "data" / "skill_aliases_ne.json"
REVIEW_KINDS = ("ambiguous", "broader", "narrower", "unresolved")


class AliasDataError(ValueError):
    """The file or the taxonomy does not say clearly which skill gets which phrase."""


@dataclass
class AliasReport:
    dataset: str = ""
    load_id: uuid.UUID | None = None  # set when the load added aliases
    added: int = 0
    unchanged: int = 0
    skipped: list = field(default_factory=list)  # (phrase, skill path, reason)
    unknown: list = field(default_factory=list)  # paths in the file but not in the taxonomy
    review: list = field(default_factory=list)  # entries of the file's ``review`` list


def _phrase(value):
    return _clean(unicodedata.normalize("NFC", value))


def read_aliases(path=DEFAULT_ALIASES_FILE):
    """``(dataset, {key: (path, [(entry ID, phrase)])}, review)``. Refuses a file with any unclear entry."""
    repeated = []

    def unique(pairs):
        repeated.extend({key for i, (key, _) in enumerate(pairs) if key in dict(pairs[:i])})
        return dict(pairs)

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AliasDataError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("skills"), list) or not isinstance(data.get("review", []), list):
        raise AliasDataError("The file needs a list 'skills' and may have a list 'review'.")
    dataset = data.get("dataset")
    if not isinstance(dataset, str) or not 0 < len(dataset) <= DatasetAlias._meta.get_field("dataset").max_length:
        raise AliasDataError("The file needs a short name 'dataset'. Keep it the same in every version.")

    problems, review, held = [f"Used twice in one entry: {key}" for key in repeated], [], {}
    for entry in data.get("review", []):
        phrase = entry.get("phrase") if isinstance(entry, dict) else None
        if not isinstance(phrase, str) or not preprocess_skill_phrase(phrase) or entry.get("kind") not in REVIEW_KINDS:
            problems.append(f"A 'review' entry needs a 'phrase' and a 'kind' ({', '.join(REVIEW_KINDS)}).")
            continue
        review.append(entry)
        held[preprocess_skill_phrase(phrase)] = entry["kind"]

    skills, owners, seen, ids = {}, {}, set(), set()
    for entry in data["skills"]:
        names = [entry.get(k) for k in ("category", "subcategory", "skill")] if isinstance(entry, dict) else [None]
        phrases = entry.get("aliases") if isinstance(entry, dict) else None
        if not all(isinstance(n, str) and n.strip() for n in names) or not isinstance(phrases, dict):
            problems.append("An entry of 'skills' needs 'category', 'subcategory', 'skill' and 'aliases' ({ID: phrase}).")
            continue
        skill_path = tuple(map(_clean, names))
        where = format_path(skill_path)
        if _key(skill_path) in skills:
            problems.append(f"Listed more than once: {where}")
        skills[_key(skill_path)] = (skill_path, [])
        for entry_id, phrase in phrases.items():
            if not 0 < len(entry_id) <= DatasetAlias._meta.get_field("entry_id").max_length or entry_id in ids:
                problems.append(f"Empty, too long or repeated ID: {entry_id!r} ({where})")
            ids.add(entry_id)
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
            skills[_key(skill_path)][1].append((entry_id, phrase))
    if problems:
        raise AliasDataError("\n".join(problems))
    return dataset, skills, review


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


REJECTED_TERM = "an administrator rejected this term"
RESOLVED_ELSEWHERE = "an administrator resolved this term differently"


def _refusals():
    """``{normalized phrase: (skill ID or None, reason)}`` of terms that an administrator decided.

    A user can reopen such a term, which only resets its status. The decision stands
    until an administrator makes another one: ``rejected_at`` keeps a rejection.
    """
    decided = UnmatchedSkillTerm.objects.exclude(
        status=UnmatchedSkillTerm.Status.PENDING, resolved_by=None, rejected_at=None
    )
    refusals = {}
    for term, status, rejected_at, resolved in decided.values_list(
        "normalized_term", "status", "rejected_at", "resolved_skill_id"
    ):
        if rejected_at or status == UnmatchedSkillTerm.Status.REJECTED:
            resolved = None
        refusals[term] = resolved, RESOLVED_ELSEWHERE if resolved else REJECTED_TERM
    return refusals


def _refusal(refusals, phrase, skill_id):
    resolved, reason = refusals.get(preprocess_skill_phrase(phrase), (skill_id, ""))
    return "" if resolved == skill_id else reason


def _approved_since(refusals, record):
    """Whether an administrator has resolved the term to this skill after it was declined.

    That does not bring back an alias that was declined because somebody deleted it.
    """
    return (
        record.status == DatasetAlias.Status.DECLINED and record.skill_id is not None
        and record.reason in (REJECTED_TERM, RESOLVED_ELSEWHERE)
        and refusals.get(preprocess_skill_phrase(record.phrase), (None,))[0] == record.skill_id
    )


def _admin_change(record, alias):
    """What somebody did to an alias that the loader created, or an empty string."""
    if alias is None:
        return "this alias was deleted"
    if alias.skill_id != record.skill_id:
        return "this alias was given to another skill"
    if (alias.phrase, alias.language) != (record.phrase, SkillAlias.Language.NEPALI):
        return f"this alias was edited: {alias.phrase}"
    return ""


@transaction.atomic
def load_aliases(path=DEFAULT_ALIASES_FILE, *, dry_run=False):
    """Add the file's aliases. Never changes or deletes an alias. All or nothing.

    ``DatasetAlias`` remembers every entry, so an entry that somebody edited, moved,
    deleted or rejected is not added again.
    """
    dataset, entries, review = read_aliases(path)
    report = AliasReport(review=review, dataset=dataset)

    by_key = defaultdict(list)
    for skill, skill_path in _paths(SkillTag):
        by_key[_key(skill_path)].append(skill)
    ambiguous = [entries[key][0] for key, rows in by_key.items() if len(rows) > 1 and key in entries]
    if ambiguous:
        raise AliasDataError("\n".join(f"{format_path(p)} matches several skills." for p in ambiguous))

    # Every label counts, also of inactive skills: they can be activated again.
    owners, reordered, labels = defaultdict(set), defaultdict(set), defaultdict(list)
    aliases = SkillAlias.objects.in_bulk()
    for pk, label, language in (
        *((pk, name, None) for pk, name in SkillTag.objects.values_list("pk", "name")),
        *((alias.skill_id, alias.phrase, alias.language) for alias in aliases.values()),
    ):
        normalized = preprocess_skill_phrase(label)
        owners[normalized].add(pk)
        reordered[_tokens(normalized)].add(pk)
        if language != SkillAlias.Language.NEPALI:
            labels[pk].append(label)
    refusals, deleted = _refusals(), _deleted_in_admin()
    records = {record.entry_id: record for record in DatasetAlias.objects.filter(dataset=dataset)}
    # IDs must be stable, but a decision also survives a file that numbers its entries anew.
    decided = {
        (preprocess_skill_phrase(record.phrase), record.skill_id) for record in records.values()
        if record.status == DatasetAlias.Status.DECLINED and not _approved_since(refusals, record)
        or record.status == DatasetAlias.Status.CREATED and _admin_change(record, aliases.get(record.alias_id))
    }

    new, changed = [], []

    def remember(entry_id, status, phrase, skill, reason=""):
        record = records.get(entry_id) or DatasetAlias(dataset=dataset, entry_id=entry_id)
        values = {"status": status, "phrase": phrase, "skill_id": skill.pk, "reason": reason}
        if record.pk is None or any(getattr(record, name) != value for name, value in values.items()):
            for name, value in values.items():
                setattr(record, name, value)
            changed.append(record)
        return record

    for key, (skill_path, phrases) in entries.items():
        if key not in by_key:
            report.unknown.append(skill_path)
            continue
        skill = by_key[key][0]
        for entry_id, phrase in phrases:
            normalized, record = preprocess_skill_phrase(phrase), records.get(entry_id)
            status = record and record.status
            same_entry = record is not None and (record.phrase, record.skill_id) == (phrase, skill.pk)
            others = (owners.get(normalized, set()) | reordered.get(_tokens(normalized), set())) - {skill.pk}
            if status == DatasetAlias.Status.CREATED:
                reason = _admin_change(record, aliases.get(record.alias_id))
                if not reason and not same_entry:
                    reason = "the file changed this entry. Roll it back before loading the new version"
                if not reason:
                    report.unchanged += 1
                    continue
            elif skill.pk in owners.get(normalized, ()):
                report.unchanged += 1
                remember(entry_id, DatasetAlias.Status.EXISTING, phrase, skill)
                continue
            elif status == DatasetAlias.Status.DECLINED and not _approved_since(refusals, record):
                reason = record.reason
            elif status == DatasetAlias.Status.EXISTING and same_entry:
                reason = "the equal alias that existed before the first load was changed or deleted"
            elif reason := _refusal(refusals, phrase, skill.pk) or (
                "an administrator deleted this alias" if (normalized, skill.name) in deleted
                else "an administrator decided about this phrase under another entry ID" if (normalized, skill.pk) in decided
                else ""
            ):
                remember(entry_id, DatasetAlias.Status.DECLINED, phrase, skill, reason)
            elif not skill.is_active:
                reason = "the skill is inactive"
            elif others:
                reason = f"already leads to skill ID {', '.join(map(str, sorted(others)))}"
            elif details := added_details(phrase, labels[skill.pk]):
                reason = f"adds a detail to the skill: {', '.join(details)}"
            else:
                alias = SkillAlias(skill=skill, phrase=phrase, language=SkillAlias.Language.NEPALI)
                new.append((alias, remember(entry_id, DatasetAlias.Status.CREATED, phrase, skill)))
                continue
            report.skipped.append((phrase, skill_path, reason))
    report.added = len(new)
    if dry_run:
        return report
    if new:
        report.load_id = uuid.uuid4()
        SkillAlias.objects.bulk_create([alias for alias, _ in new])
        for alias, record in new:
            record.alias, record.load_id = alias, report.load_id
    known = [record for record in changed if record.pk is not None]
    DatasetAlias.objects.bulk_create([record for record in changed if record.pk is None])
    for record in known:
        record.save()
    return report


@dataclass
class RollbackReport:
    removed: list = field(default_factory=list)  # phrases
    kept: list = field(default_factory=list)  # (phrase as loaded, reason)


@transaction.atomic
def rollback_aliases(dataset, *, load_id=None, dry_run=False):
    """Delete the aliases that the loader created and nobody changed since. All or nothing.

    Ownership comes from ``DatasetAlias`` only, never from the language or the text.
    """
    records = DatasetAlias.objects.filter(dataset=dataset, load_id__isnull=False)
    if load_id is not None:
        records = records.filter(load_id=load_id)
    if not records.exists():
        raise AliasDataError(f"No load of {dataset!r} is recorded{f' with ID {load_id}' if load_id else ''}.")

    # Locked, so that an administrator's edit cannot slip in between check and deletion.
    records = list(records.filter(status=DatasetAlias.Status.CREATED).select_for_update().order_by("pk"))
    aliases = SkillAlias.objects.select_for_update().in_bulk([r.alias_id for r in records if r.alias_id])
    refusals, report, removable, now = _refusals(), RollbackReport(), [], timezone.now()
    for record in records:
        if reason := _admin_change(record, aliases.get(record.alias_id)):
            report.kept.append((record.phrase, reason))
            continue
        removable.append(record.alias_id)
        report.removed.append(record.phrase)
        # A term that was rejected while its alias existed must not come back with the next load.
        record.reason = _refusal(refusals, record.phrase, record.skill_id)
        record.status = DatasetAlias.Status.DECLINED if record.reason else DatasetAlias.Status.ROLLED_BACK
        record.alias, record.updated_at = None, now
    if not dry_run:
        SkillAlias.objects.filter(pk__in=removable).delete()
        DatasetAlias.objects.bulk_update(
            [record for record in records if record.status != DatasetAlias.Status.CREATED],
            ["status", "reason", "alias", "updated_at"],
        )
    return report
