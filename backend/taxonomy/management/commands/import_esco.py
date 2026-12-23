"""Validate and transactionally import a versioned ESCO CSV release."""

import csv
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.dateparse import parse_datetime

from taxonomy.models import (
    EscoDatasetRelease,
    EscoISCOGroup,
    EscoOccupation,
    EscoOccupationLabel,
    EscoOccupationSkillRelation,
    EscoSkill,
    EscoSkillLabel,
    LocalSkillEscoMapping,
    SkillTag,
)
from taxonomy.services import preprocess_skill_phrase

FILES = {
    "occupations": "occupations_en.csv",
    "skills": "skills_en.csv",
    "relations": "occupationSkillRelations_en.csv",
    "isco": "ISCOGroups_en.csv",
}
REQUIRED_HEADERS = {
    "occupations": {"conceptUri", "iscoGroup", "preferredLabel", "altLabels", "hiddenLabels", "status", "modifiedDate"},
    "skills": {"conceptUri", "skillType", "reuseLevel", "preferredLabel", "altLabels", "hiddenLabels", "status", "modifiedDate"},
    "relations": {"occupationUri", "relationType", "skillType", "skillUri"},
    "isco": {"conceptUri", "code", "preferredLabel", "status"},
}
VALID_RELATION_TYPES = {"essential", "optional"}
VALID_SKILL_TYPES = {"", "knowledge", "skill/competence"}


class EscoDataError(Exception):
    pass


def _read_csv(path, required_headers):
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames is None:
                raise EscoDataError(f"{path.name}: missing CSV header")
            missing = required_headers - set(reader.fieldnames)
            if missing:
                raise EscoDataError(f"{path.name}: missing headers: {', '.join(sorted(missing))}")
            return [(line, row) for line, row in enumerate(reader, start=2)]
    except (OSError, UnicodeError, csv.Error) as exc:
        raise EscoDataError(f"Could not read {path}: {exc}") from exc


def _require(row, field, filename, line):
    value = (row.get(field) or "").strip()
    if not value:
        raise EscoDataError(f"{filename}:{line}: {field} is required")
    return value


def _uri(row, field, filename, line):
    value = _require(row, field, filename, line)
    if not value.startswith(("http://", "https://")):
        raise EscoDataError(f"{filename}:{line}: malformed {field}: {value!r}")
    return value


def _deduplicate(rows, filename):
    """Keep the newest equivalent snapshot and reject conflicting duplicates."""
    grouped = defaultdict(list)
    for line, row in rows:
        grouped[_uri(row, "conceptUri", filename, line)].append((line, row))
    result = {}
    duplicate_rows = 0
    for uri, values in grouped.items():
        if len(values) > 1:
            duplicate_rows += len(values) - 1
            comparable = [{k: v for k, v in row.items() if k != "modifiedDate"} for _, row in values]
            if any(item != comparable[0] for item in comparable[1:]):
                lines = ", ".join(str(line) for line, _ in values)
                raise EscoDataError(f"{filename}: conflicting duplicate concept URI {uri} on lines {lines}")
        result[uri] = max(values, key=lambda item: item[1].get("modifiedDate", ""))[1]
    return result, duplicate_rows


def _split_labels(value):
    # ESCO classification exports encode one label per physical CSV line.
    return [label.strip() for label in (value or "").splitlines() if label.strip()]


def inspect_dataset(dataset_path):
    paths = {key: dataset_path / name for key, name in FILES.items()}
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise EscoDataError("Missing required ESCO file(s): " + ", ".join(missing))

    raw = {key: _read_csv(path, REQUIRED_HEADERS[key]) for key, path in paths.items()}
    occupations, occupation_duplicates = _deduplicate(raw["occupations"], paths["occupations"].name)
    skills, skill_duplicates = _deduplicate(raw["skills"], paths["skills"].name)

    isco = {}
    for line, row in raw["isco"]:
        uri = _uri(row, "conceptUri", paths["isco"].name, line)
        code = _require(row, "code", paths["isco"].name, line)
        if uri in isco or any(existing["code"] == code for existing in isco.values()):
            raise EscoDataError(f"{paths['isco'].name}:{line}: duplicate ISCO URI or code")
        _require(row, "preferredLabel", paths["isco"].name, line)
        isco[uri] = row
    isco_codes = {row["code"] for row in isco.values()}

    for uri, row in occupations.items():
        _require(row, "preferredLabel", paths["occupations"].name, 0)
        if row["iscoGroup"] not in isco_codes:
            raise EscoDataError(f"Occupation {uri} references missing ISCO code {row['iscoGroup']!r}")
    for uri, row in skills.items():
        _require(row, "preferredLabel", paths["skills"].name, 0)
        if row["skillType"] not in VALID_SKILL_TYPES:
            raise EscoDataError(f"Skill {uri} has invalid skillType {row['skillType']!r}")

    relation_keys = set()
    relations = []
    for line, row in raw["relations"]:
        occupation_uri = _uri(row, "occupationUri", paths["relations"].name, line)
        skill_uri = _uri(row, "skillUri", paths["relations"].name, line)
        relation_type = _require(row, "relationType", paths["relations"].name, line)
        if occupation_uri not in occupations:
            raise EscoDataError(f"{paths['relations'].name}:{line}: unknown occupation URI {occupation_uri}")
        if skill_uri not in skills:
            raise EscoDataError(f"{paths['relations'].name}:{line}: unknown skill URI {skill_uri}")
        if relation_type not in VALID_RELATION_TYPES:
            raise EscoDataError(f"{paths['relations'].name}:{line}: invalid relationType {relation_type!r}")
        if row["skillType"] not in VALID_SKILL_TYPES:
            raise EscoDataError(f"{paths['relations'].name}:{line}: invalid skillType {row['skillType']!r}")
        key = (occupation_uri, skill_uri, relation_type)
        if key in relation_keys:
            raise EscoDataError(f"{paths['relations'].name}:{line}: duplicate relationship {key}")
        relation_keys.add(key)
        relations.append(row)

    checksums = {}
    for key, path in paths.items():
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        checksums[path.name] = digest.hexdigest()
    return {
        "paths": paths,
        "raw_counts": {key: len(rows) for key, rows in raw.items()},
        "occupations": occupations,
        "skills": skills,
        "isco": isco,
        "relations": relations,
        "duplicate_rows": {"occupations": occupation_duplicates, "skills": skill_duplicates},
        "checksums": checksums,
    }


def _modified(value):
    return parse_datetime(value) if value else None


def _bulk_sync(model, release, keyed_rows, key_field, make_object, update_fields):
    existing = {getattr(obj, key_field): obj for obj in model.objects.filter(release=release)}
    creates, updates = [], []
    for key, row in keyed_rows.items():
        candidate = make_object(row)
        current = existing.get(key)
        if current is None:
            creates.append(candidate)
            continue
        changed = False
        for field in update_fields:
            value = getattr(candidate, field)
            if getattr(current, field) != value:
                setattr(current, field, value)
                changed = True
        if changed:
            updates.append(current)
    if creates:
        model.objects.bulk_create(creates, batch_size=1000)
    if updates:
        model.objects.bulk_update(updates, update_fields, batch_size=1000)
    return len(creates), len(updates), len(keyed_rows) - len(creates) - len(updates)


def _add_labels(model, parent_field, parents, source_rows, language):
    existing = set(model.objects.filter(**{f"{parent_field}__in": parents.values()}).values_list(
        f"{parent_field}_id", "kind", "normalized_label"
    ))
    creates = []
    for uri, row in source_rows.items():
        parent = parents[uri]
        for source_field, kind in (("altLabels", "alternative"), ("hiddenLabels", "hidden")):
            for label in _split_labels(row.get(source_field, "")):
                normalized = preprocess_skill_phrase(label)
                key = (parent.pk, kind, normalized)
                if normalized and key not in existing:
                    creates.append(model(**{parent_field: parent}, language=language, kind=kind, label=label, normalized_label=normalized))
                    existing.add(key)
    if creates:
        model.objects.bulk_create(creates, batch_size=1000)
    return len(creates)


def build_local_skill_mappings(release):
    label_index = defaultdict(set)
    evidence_index = defaultdict(lambda: defaultdict(set))
    for skill in EscoSkill.objects.filter(release=release).only("id", "preferred_label"):
        normalized = preprocess_skill_phrase(skill.preferred_label)
        if normalized:
            label_index[normalized].add(skill.pk)
    for skill_id, label in EscoSkillLabel.objects.filter(skill__release=release).values_list("skill_id", "label"):
        normalized = preprocess_skill_phrase(label)
        if normalized:
            label_index[normalized].add(skill_id)

    existing_pairs = set(LocalSkillEscoMapping.objects.values_list("local_skill_id", "esco_skill_id"))
    creates = []
    stats = {"exact": 0, "suggested": 0, "ambiguous": 0, "unmapped": 0, "preserved_existing": len(existing_pairs)}
    for local in SkillTag.objects.prefetch_related("aliases").all():
        phrases = [local.name, *(alias.phrase for alias in local.aliases.all())]
        candidates = set()
        for phrase in phrases:
            normalized = preprocess_skill_phrase(phrase)
            for skill_id in label_index.get(normalized, set()):
                candidates.add(skill_id)
                evidence_index[local.pk][skill_id].add(phrase)
        if not candidates:
            stats["unmapped"] += 1
            continue
        status = LocalSkillEscoMapping.Status.SUGGESTED if len(candidates) == 1 else LocalSkillEscoMapping.Status.AMBIGUOUS
        stats["exact"] += int(len(candidates) == 1)
        stats["suggested"] += int(len(candidates) == 1)
        stats["ambiguous"] += int(len(candidates) > 1)
        for skill_id in candidates:
            if (local.pk, skill_id) not in existing_pairs:
                creates.append(LocalSkillEscoMapping(
                    local_skill=local,
                    esco_skill_id=skill_id,
                    status=status,
                    match_method="exact_normalized_label",
                    evidence="; ".join(sorted(evidence_index[local.pk][skill_id], key=str.casefold)),
                ))
    if creates:
        LocalSkillEscoMapping.objects.bulk_create(creates, batch_size=1000)
    stats["created_rows"] = len(creates)
    return stats


class Command(BaseCommand):
    help = "Validate and import official ESCO classification CSV files"

    def add_arguments(self, parser):
        parser.add_argument("--dataset-path", required=True)
        parser.add_argument("--release")
        parser.add_argument("--language", default="en")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--mapping-report")

    def handle(self, *args, **options):
        dataset_path = Path(options["dataset_path"]).expanduser().resolve()
        inferred_release = dataset_path.parent.name if dataset_path.name == "raw" else dataset_path.name
        match = re.fullmatch(r"v?(\d+\.\d+(?:\.\d+)?)", inferred_release)
        release_version = options["release"] or (match.group(1) if match else None)
        if not release_version:
            raise CommandError("Release could not be verified from the path; pass --release explicitly.")
        if options["release"] and match and options["release"].lstrip("v") != match.group(1):
            raise CommandError(f"Explicit release {options['release']!r} conflicts with dataset path {inferred_release!r}.")
        release_version = release_version.lstrip("v")
        try:
            dataset = inspect_dataset(dataset_path)
        except EscoDataError as exc:
            raise CommandError(str(exc)) from exc

        summary = {
            "release": release_version,
            "raw_rows": dataset["raw_counts"],
            "unique_concepts": {
                "occupations": len(dataset["occupations"]),
                "skills": len(dataset["skills"]),
                "isco_groups": len(dataset["isco"]),
            },
            "relationships": len(dataset["relations"]),
            "duplicate_snapshot_rows": dataset["duplicate_rows"],
            "checksums": dataset["checksums"],
        }
        if options["dry_run"]:
            self.stdout.write("ESCO validation succeeded (dry run; no database writes).")
            self.stdout.write(json.dumps(summary, indent=2, sort_keys=True))
            return

        with transaction.atomic():
            release, _ = EscoDatasetRelease.objects.update_or_create(
                version=release_version,
                defaults={
                    "language": options["language"],
                    "source_name": f"ESCO dataset - v{release_version} - classification - {options['language']} - csv",
                    "source_url": "https://esco.ec.europa.eu/en/use-esco/download",
                    "license_name": "CC BY 4.0",
                    "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "manifest": summary,
                },
            )
            isco_by_code = {}
            for row in dataset["isco"].values():
                obj, _ = EscoISCOGroup.objects.update_or_create(
                    release=release, concept_uri=row["conceptUri"],
                    defaults={"code": row["code"], "preferred_label": row["preferredLabel"], "status": row["status"], "description": row.get("description", "")},
                )
                isco_by_code[obj.code] = obj

            occ_counts = _bulk_sync(
                EscoOccupation, release, dataset["occupations"], "concept_uri",
                lambda row: EscoOccupation(
                    release=release, concept_uri=row["conceptUri"], isco_group=isco_by_code[row["iscoGroup"]],
                    preferred_label=row["preferredLabel"], status=row["status"], modified_at=_modified(row["modifiedDate"]),
                    definition=row.get("definition", ""), description=row.get("description", ""), scope_note=row.get("scopeNote", ""), code=row.get("code", ""),
                ),
                ["isco_group", "preferred_label", "status", "modified_at", "definition", "description", "scope_note", "code"],
            )
            skill_counts = _bulk_sync(
                EscoSkill, release, dataset["skills"], "concept_uri",
                lambda row: EscoSkill(
                    release=release, concept_uri=row["conceptUri"], preferred_label=row["preferredLabel"], skill_type=row["skillType"],
                    reuse_level=row["reuseLevel"], status=row["status"], modified_at=_modified(row["modifiedDate"]),
                    definition=row.get("definition", ""), description=row.get("description", ""), scope_note=row.get("scopeNote", ""),
                ),
                ["preferred_label", "skill_type", "reuse_level", "status", "modified_at", "definition", "description", "scope_note"],
            )
            occupations = {obj.concept_uri: obj for obj in EscoOccupation.objects.filter(release=release)}
            skills = {obj.concept_uri: obj for obj in EscoSkill.objects.filter(release=release)}
            occupation_labels = _add_labels(EscoOccupationLabel, "occupation", occupations, dataset["occupations"], options["language"])
            skill_labels = _add_labels(EscoSkillLabel, "skill", skills, dataset["skills"], options["language"])

            existing_relations = set(EscoOccupationSkillRelation.objects.filter(release=release).values_list(
                "occupation_id", "skill_id", "relation_type"
            ))
            relation_creates = []
            for row in dataset["relations"]:
                key = (occupations[row["occupationUri"]].pk, skills[row["skillUri"]].pk, row["relationType"])
                if key not in existing_relations:
                    relation_creates.append(EscoOccupationSkillRelation(
                        release=release, occupation_id=key[0], skill_id=key[1], relation_type=key[2], skill_type=row["skillType"]
                    ))
            if relation_creates:
                EscoOccupationSkillRelation.objects.bulk_create(relation_creates, batch_size=1000)
            mapping_stats = build_local_skill_mappings(release)
            summary["database_changes"] = {
                "occupations": {"created": occ_counts[0], "updated": occ_counts[1], "unchanged": occ_counts[2]},
                "skills": {"created": skill_counts[0], "updated": skill_counts[1], "unchanged": skill_counts[2]},
                "occupation_labels_created": occupation_labels,
                "skill_labels_created": skill_labels,
                "relationships_created": len(relation_creates),
            }
            summary["local_skill_mapping"] = mapping_stats

        if options["mapping_report"]:
            Path(options["mapping_report"]).write_text(json.dumps(summary["local_skill_mapping"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.stdout.write(self.style.SUCCESS("ESCO import complete."))
        self.stdout.write(json.dumps(summary, indent=2, sort_keys=True))
