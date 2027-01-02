"""Nepali display names of the local taxonomy. See docs/LOCALIZATION.md.

``name_ne`` is only text to show. Matching, search and embeddings read the
English names and aliases, so nothing here may feed them.
"""

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction

from .models import Category, SkillTag, Subcategory

DEFAULT_TRANSLATIONS_FILE = Path(__file__).resolve().parent / "data" / "taxonomy_ne.json"

LEVELS = ((Category, "categories"), (Subcategory, "subcategories"), (SkillTag, "skills"))


class TranslationDataError(ValueError):
    """The file or the taxonomy does not say clearly which entry gets which name."""


@dataclass
class LevelReport:
    total: int = 0
    translated: int = 0
    added: int = 0
    replaced: int = 0
    unchanged: int = 0
    kept: list = field(default_factory=list)  # paths whose own name differs from the file
    missing: list = field(default_factory=list)  # paths without a Nepali name afterwards
    unknown: list = field(default_factory=list)  # paths in the file but not in the taxonomy


def _clean(value):
    return " ".join(value.split())


def _key(path):
    return tuple(_clean(name).casefold() for name in path)


def format_path(path):
    return " > ".join(path)


def read_translations(path):
    """``{model: {key: (path, name_ne)}}``. A key is the full path from the
    category down, because a skill name alone need not be unique."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TranslationDataError(f"Cannot read {path}: {exc}") from exc

    result = {model: {} for model, _ in LEVELS}
    problems = []

    def read(entries, parent, depth):
        model, group = LEVELS[depth]
        where = format_path(parent) or "the file"
        if not isinstance(entries, list):
            problems.append(f"'{group}' of {where} must be a list.")
            return
        for entry in entries:
            name = entry.get("name") if isinstance(entry, dict) else None
            name_ne = entry.get("name_ne", "") if isinstance(entry, dict) else None
            if not isinstance(name, str) or not _clean(name) or not isinstance(name_ne, str):
                problems.append(f"An entry of '{group}' in {where} needs a 'name' and a text 'name_ne'.")
                continue
            path = (*parent, _clean(name))
            name_ne = _clean(name_ne)
            if len(name_ne) > model._meta.get_field("name_ne").max_length:
                problems.append(f"The Nepali name is too long: {format_path(path)}")
            if _key(path) in result[model]:
                problems.append(f"Listed more than once: {format_path(path)}")
            result[model][_key(path)] = (path, name_ne)
            if depth + 1 < len(LEVELS):
                read(entry.get(LEVELS[depth + 1][1], []), path, depth + 1)

    read(data.get("categories") if isinstance(data, dict) else None, (), 0)
    if problems:
        raise TranslationDataError("\n".join(problems))
    return result


def _paths(model):
    if model is Category:
        return [(row, (row.name,)) for row in model.objects.order_by("pk")]
    if model is Subcategory:
        rows = model.objects.select_related("category").order_by("pk")
        return [(row, (row.category.name, row.name)) for row in rows]
    rows = model.objects.select_related("subcategory__category").order_by("pk")
    return [(row, (row.subcategory.category.name, row.subcategory.name, row.name)) for row in rows]


@transaction.atomic
def load_translations(path=DEFAULT_TRANSLATIONS_FILE, *, replace=False, dry_run=False):
    """Fill empty Nepali names from the file, and with ``replace`` also change
    existing ones. Returns a ``LevelReport`` per model. All or nothing."""
    translations = read_translations(path)
    reports = {}
    for model, _ in LEVELS:
        entries = translations[model]
        rows_by_key = defaultdict(list)
        for row, row_path in _paths(model):
            rows_by_key[_key(row_path)].append((row, row_path))
        ambiguous = [rows for key, rows in rows_by_key.items() if len(rows) > 1 and key in entries]
        if ambiguous:
            raise TranslationDataError("\n".join(
                f"{format_path(rows[0][1])} matches several entries: IDs "
                f"{', '.join(str(row.pk) for row, _ in rows)}."
                for rows in ambiguous
            ))

        report = reports[model] = LevelReport()
        report.unknown = [path for key, (path, _) in entries.items() if key not in rows_by_key]
        for key, rows in rows_by_key.items():
            for row, row_path in rows:
                current, wanted = row.name_ne, entries.get(key, (None, ""))[1]
                report.total += 1
                if wanted and wanted != current and (replace or not current):
                    # The condition keeps a name an administrator saved meanwhile.
                    if dry_run or model.objects.filter(pk=row.pk, name_ne=current).update(name_ne=wanted):
                        if current:
                            report.replaced += 1
                        else:
                            report.added += 1
                        current = wanted
                    else:
                        current = model.objects.values_list("name_ne", flat=True).get(pk=row.pk)
                        report.kept.append(row_path)
                elif wanted and wanted != current:
                    report.kept.append(row_path)
                elif wanted:
                    report.unchanged += 1
                if current:
                    report.translated += 1
                else:
                    report.missing.append(row_path)
    return reports


def with_nepali_names(analysis):
    """An analysis result whose local skills also have their Nepali names.

    Added to the finished result, so the analysis itself never sees them.
    ESCO labels are official text and stay as they are.
    """
    groups = ("local_skill_suggestions", "local_skill_review_suggestions")
    ids = {item["id"] for group in groups for item in analysis.get(group, [])}
    skills = SkillTag.objects.select_related("subcategory__category").in_bulk(ids) if ids else {}

    def names(item):
        skill = skills.get(item["id"])
        return {
            "name_ne": skill.name_ne if skill else "",
            "category_ne": skill.subcategory.category.name_ne if skill else "",
            "subcategory_ne": skill.subcategory.name_ne if skill else "",
        }

    return {
        **analysis,
        **{
            group: [{**item, **names(item)} for item in analysis[group]]
            for group in groups
            if group in analysis
        },
    }
