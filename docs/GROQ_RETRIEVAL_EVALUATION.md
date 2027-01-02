# Groq-driven retrieval evaluation (Phase 2K.5D.4)

> **Provisional.** Scored against `quality-v6-r2`, which is pending human review and is a
> development set, not a held-out one. Do not quote these figures as final accuracy.

Offline evaluation of candidate retrieval using the phrases Groq actually returned.
No provider request, database write, index build or production integration is involved.

```bash
HF_HUB_OFFLINE=1 python manage.py evaluate_groq_retrieval \
  --state <groq-full-state.json> --output <new-report.json>
```

The command refuses to overwrite a report. The run described here is stored outside the
repository as `groq-retrieval-evaluation-2k5d4.json`, beside the historical artifacts, and
holds every query, rank, candidate and input checksum.

## Method

- **Replay.** Each stored extraction is passed through the current
  `analyze_occupational_text`, using a provider stub that returns the stored data.
- **Eligible concepts.** Positive gold skills with an `equivalent`, `existing` local skill:
  36 concepts, 9 per language, covering only 9 distinct skills.
- **Alignment.** A prediction matches a gold concept when its English equals an accepted
  expression. One declared exception (`ne-09`, "assembles clothing") is matched by source
  phrase, so its wrong English is scored as predicted, not corrected.
- **Queries.** *Actual* queries are Groq's `phrase` or `normalized_english`. *Oracle* queries
  are the first gold expression, as in `evaluate_embedding_retrieval`; they are not predictions.
- **Combined.** Reciprocal-rank fusion of the lexical and E5 top 10 lists for the Groq
  English, with k = 60 fixed in advance.
- **Conditional** recall covers concepts that were extracted and passed validation.
  **End-to-end** recall covers all 36.

## Replay limitations

- Raw response text, disambiguation responses and rationales were not stored. Ambiguous ESCO
  choices therefore cannot be replayed.
- Stored `unresolved_terms` mixes provider output with terms the pipeline added, so it was
  not replayed.
- The stored source pipeline revision is `unrecorded` for reused records.
- Missing predictions were left missing.

## Results

See the JSON for the by-language tables of every method.

| Method | Cond. R@1 / 3 / 5 / 10 (n=32) | MRR | End-to-end R@1 / 3 / 5 / 10 (n=36) | MRR |
|---|---|---|---|---|
| Lexical, Groq English | .594 / .688 / .719 / .750 | .652 | .528 / .611 / .639 / .667 | .580 |
| E5, raw phrase | .781 / .813 / .875 / .875 | .811 | .694 / .722 / .778 / .778 | .721 |
| E5, Groq English | .906 / 1.0 / 1.0 / 1.0 | .953 | .806 / .889 / .889 / .889 | .847 |
| Combined (RRF) | .719 / .875 / .969 / 1.0 | .820 | .639 / .778 / .861 / .889 | .729 |

The four end-to-end losses are not retrieval misses: three concepts were blocked by
validation (`ne-05`, `rn-05`, `mx-05`) and one was not extracted (`rn-06`).

The oracle E5 evaluation gives .917 / 1.0 / 1.0 / 1.0 on all 36 concepts. It skips both of
those failure types, so it overstates end-to-end recall.

## Safety observations

- **Cosine is not equivalence.** Top-1 cosine ranges overlap: correct matches .865-.935,
  negated phrases .840-.928, skills missing from the taxonomy .823-.909. No threshold
  separates them.
- **Comma clauses.** A comma does not end a clause in `source_clause`, so in "Driving licence
  required, first aid preferred" first aid is treated as part of the licence and blocked.
- **Negated occupation leak.** In `an-03`, "Ma plumber hoina ra ..." ("I am not a plumber"),
  `hoina ra` is itself a clause separator. The negation is cut off, and "plumber" is accepted
  as a self-reported occupation.
- **Specificity.** Generic "wiring" ranks House Wiring first (.901).
- **Taxonomy gaps** still return confident neighbours, e.g. motorcycle repair to Electrical
  Repair and masonry to Stone Fitting.

## ESCO

Only one ESCO skill URI is annotated (`ne-04`), no occupation URI is annotated, and no local
to ESCO mapping is approved. ESCO accuracy is therefore not measurable. Unannotated candidates
are listed as `label_identical` (same string as an ESCO label, which is still not proof of
equivalence) or `unjudged`.

## Other caveats

- The 36 concepts are nine skills repeated across parallel translations, so the effective
  sample is much smaller than 36.
- Some r2 accepted expressions closely mirror provider wording (e.g. "good at primary first
  aid"), which may favour alignment.
