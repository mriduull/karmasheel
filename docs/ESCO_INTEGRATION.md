# ESCO integration

## Dataset and provenance

Phase 1 uses the English ESCO v1.2.1 classification export. The release is
identified by the upstream extracted directory name; the CSV records do not
carry an independent release-version field. Checksums, byte sizes, raw and
unique counts, attribution, and this limitation are recorded in
`backend/taxonomy/data/esco/v1.2.1/dataset_manifest.json`.

The four raw exports total approximately 39.3 MB and are ignored by Git as
reproducible upstream artifacts. They belong in:

```text
backend/taxonomy/data/esco/v1.2.1/raw/
```

The manifest remains version-controlled. The distribution is attributed as:
“Includes information from ESCO (European Commission), used under CC BY 4.0.”

## Additive database model

`EscoDatasetRelease` stores provenance and an import manifest. Version-scoped
`EscoISCOGroup`, `EscoOccupation`, and `EscoSkill` records preserve stable ESCO
concept URIs. `EscoSkill.skill_type` distinguishes knowledge from
skill/competence concepts. `EscoOccupationSkillRelation` preserves essential
and optional relationship types. Alternative and hidden labels are normalized
into `EscoOccupationLabel` and `EscoSkillLabel`, with a language field so later
language exports do not require a schema rewrite.

ESCO concepts are deliberately separate from `Category`, `Subcategory`,
`SkillTag`, and `SkillAlias`. `LocalSkillEscoMapping` and
`LocalOccupationEscoMapping` provide explicit, reviewable links without forcing
ESCO's polyhierarchy into the local single-subcategory structure or changing
existing primary keys and many-to-many relationships.

## Import command

Use the repository-root virtual environment and an explicitly selected database:

```bash
cd backend
../.venv/bin/python manage.py import_esco \
  --settings=config.test_settings \
  --dataset-path taxonomy/data/esco/v1.2.1/raw \
  --release 1.2.1 \
  --dry-run
```

Remove `--dry-run` only for an approved disposable or target database. An
optional `--mapping-report /path/report.json` writes local mapping statistics.
The release can be inferred from a parent directory named `v1.2.1`; an explicit
release that conflicts with that path is rejected.

The command validates headers, UTF-8 CSV parsing, required values, URI shape,
enumerations, duplicates, ISCO references, and every occupation-skill foreign
reference before writing. It imports concepts before relationships inside one
transaction, uses batched inserts/updates, and is safe to repeat. Conflicting
duplicate concepts and malformed or missing references are fatal. The official
v1.2.1 files contain a small number of equivalent duplicate concept snapshots
that differ only by `modifiedDate`; these are reported and the newest snapshot
is retained rather than silently discarded.

## Conservative local mapping

The importer compares normalized local canonical names and reviewed aliases to
ESCO preferred, alternative, and hidden labels. A unique exact candidate is
created as `suggested`, never automatically approved. Multiple exact candidates
are created as `ambiguous`. Unmatched local skills remain valid local concepts.
Existing mappings—including approved and rejected decisions—are never
overwritten by a repeated import. Admin actions provide explicit approval and
rejection.

No fuzzy-only match is approved or suggested in this phase. Future tooling may
present fuzzy candidates for review, but similarity alone must never approve a
mapping.

## Retrieval services and administration

`taxonomy.esco_services` provides database-backed occupation and skill search,
essential/optional skills for an occupation, occupations related to a skill,
and resolution of approved local mappings. Queries use indexed preferred and
normalized labels and return bounded querysets rather than loading the corpus
on each request. Existing public taxonomy APIs and frontend selection menus are
unchanged.

Imported source concepts are read-only in Django admin and cannot be added or
deleted there. Dataset provenance and relationships are inspectable. Local
mapping records are searchable and support explicit approval/rejection.

## Integrity and limitations

- The import is additive and never deletes local or ESCO records.
- Raw source labels are English only in this release.
- Importing a corrected export under the same version updates source fields but
  does not remove records absent from the correction; removal requires a future
  explicit retirement policy.
- Preferred-label substring search is portable across SQLite and PostgreSQL.
  PostgreSQL full-text or trigram search can be evaluated later if needed.
- Local occupation mappings have an administrative schema but are not generated
  automatically in Phase 1; local subcategory labels are often broader or
  Nepal-specific and require review.

This schema supplies authoritative concept validation for Gemini extraction,
stable concepts for E5 embeddings and BGE reranking, and occupational adjacency
and missing-skill relationships for opportunity advisory. Those integrations
remain out of scope until their approved phases.
