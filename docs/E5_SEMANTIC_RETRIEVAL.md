# E5 semantic retrieval

Infrastructure that ranks existing local skills, ESCO skills and ESCO occupations by multilingual
embedding similarity. It is **disabled by default**. When enabled, it proposes candidates to the
occupational NLP pipeline; recommendations never use it. It returns ranked candidates only.

> **Cosine similarity never establishes equivalence and never assigns a skill.** In the Groq
> evaluation, correct matches scored .865-.935, negated phrases .840-.928 and skills absent from
> the taxonomy .823-.909. The ranges overlap, so no score threshold is safe. Any future use must
> keep contextual validation before retrieval and user confirmation after it.

## Architecture

| Module (`backend/taxonomy/embeddings/`) | Role |
|---|---|
| `config.py` | Resolves `settings.EMBEDDINGS` into an immutable config |
| `corpus.py` | Reads existing database rows into passages; never writes |
| `service.py` | Loads the model lazily, once per process, on CPU; applies prefixes |
| `index.py` | Saves, validates and loads an index; exact vectorized search |
| `errors.py` | Typed failures, all subclasses of `EmbeddingError` |

Search is exact cosine similarity. A concept scores as the **maximum** over its passages, and ties
break by `concept_id`. There is no FAISS, pgvector or approximate search. `search()` has no filter
argument.

### Model specification

- `intfloat/multilingual-e5-small`, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`
- 384 dimensions, 512-token limit, L2-normalized vectors
- Queries are prefixed `query: ` and passages `passage: `. Callers cannot bypass this.

### Configuration

| Variable | Default |
|---|---|
| `EMBEDDINGS_ENABLED` | `False` |
| `EMBEDDINGS_MODEL_ID` / `EMBEDDINGS_MODEL_REVISION` | as above |
| `EMBEDDINGS_DIM` / `EMBEDDINGS_MAX_SEQ_LENGTH` | `384` / `512` |
| `EMBEDDINGS_BATCH_SIZE` / `EMBEDDINGS_CPU_THREADS` | `32` / `4` |
| `EMBEDDINGS_MODEL_CACHE_DIR` | empty (Hugging Face default cache) |
| `EMBEDDINGS_INDEX_DIR` | `backend/var/embeddings_index` |

With the flag off, `get_service()` raises `EmbeddingDisabledError`. The management commands below
pass `force=True`; running one is the opt-in. A missing dependency or model raises
`EmbeddingModelUnavailableError`; there is no fallback model. The first use downloads the model;
set `HF_HUB_OFFLINE=1` afterwards to prevent network access.

### Use in the NLP pipeline

`taxonomy/semantic_candidates.py` is the only request-time entry point, and `EMBEDDINGS_ENABLED`
is its only switch.

1. Contextual validation and exact local matching run first. Only valid skills without a local match
   continue, up to 8 per analysis. An exact ESCO match is kept as a suggestion, and the provider is
   then offered local candidates only; phrases with no match at all take priority.
2. All queries are encoded in one batch. The provider's normalized English ranks first, then the
   original phrase, then lexical matches: at most 6 local and 5 ESCO candidates per skill.
   A query without Devanagari ignores local passages in Devanagari, so Nepali aliases do not change
   the results of English and Romanized queries (see `NEPALI_SKILL_SEARCH.md`).
3. The candidates join the existing single disambiguation call, capped at 20 requests and 9,000
   characters. Semantic additions are dropped first. An analysis still makes at most two provider
   requests, and answers outside the offered identifiers are ignored.
4. Only `equivalent` local choices enter `local_skill_suggestions`. Other relations go to
   `local_skill_review_suggestions` and stay unresolved. An `equivalent` that is more specific than
   the source text under the existing specificity rules is downgraded to `narrower`; one that leaves
   out a stated detail or names another task is downgraded too (see `EXTRACTION_PROMPT.md`).

Occupations still use lexical candidates only. The response field `semantic_retrieval` is
`disabled`, `not_needed`, `used` or `unavailable`.

A missing package, uncached model, or missing, damaged or stale index leaves the lexical path in
charge. Requests never download the model. A failed model load is retried after five minutes, and
an index is reloaded when its files change. Staleness is checked per request: by content hash for
local skills, and by release and concept count for ESCO.

**Before enabling:** loading the model and indexes takes about 40 seconds of CPU time per process
here. Without the warm-up below, the first analysis in each process waits for it.

### Warm-up and readiness

`EMBEDDINGS_PRELOAD=True` loads the ESCO labels, both indexes and the model in a background thread
when a server process starts, then runs one synthetic query (`taxonomy/semantic_warmup.py`). It is
off by default and does nothing while `EMBEDDINGS_ENABLED` is false. Requests that need E5 before it
finishes wait for the same load. A failure is logged and leaves the lexical path in charge.

`/api/readiness/` reports `semantic` for the process that answers. It never changes the HTTP status:

| Value | Meaning |
|---|---|
| `disabled` | `EMBEDDINGS_ENABLED` is false |
| `loading` | No attempt has finished. Without the warm-up, it stays so until an analysis first needs E5 |
| `ready` | The latest attempt worked. One usable index is enough; the log names a skipped one |
| `failed` | The latest attempt did not work. It changes once a later analysis succeeds |

| Server | Where the warm-up starts |
|---|---|
| `runserver` | The serving process, from `config/wsgi.py`. Every code change restarts it and loads again |
| Gunicorn, started in the repository root | Each worker, from `post_worker_init` in `gunicorn.conf.py` |
| Gunicorn started elsewhere | Not started, unless you pass `--config` with the path of `gunicorn.conf.py` |

Tests and other management commands never start it. Each Gunicorn worker holds its own copy, about
1.4 GiB, so use one worker unless memory allows more. **Never load or run the model in Gunicorn's
master process:** PyTorch's threads do not survive a fork, and the workers hang. The hook avoids this
even with `--preload`, but `--preload` saves no model memory and is not a supported configuration.

### Optional installation

PyTorch and sentence-transformers are not in `requirements.txt`, and the application does not need
them. Install them only to embed text or build indexes, from the repository root:

```bash
python -m pip install -r requirements.txt -r requirements-embeddings.txt -c constraints.txt
```

This installs the CPU build of PyTorch from an extra package index. NumPy stays in
`requirements.txt` because index loading, search and their tests use it without a model. The Render
build installs only `requirements.txt`. `constraints.txt` fixes the indirect dependencies at tested
versions; it does not install anything.

### Library compatibility

Tested on 2026-12-22 against the versions that built the indexes (torch 2.9.1, transformers 4.57.6,
sentence-transformers 5.1.2):

| | Result with torch 2.15.0, transformers 5.27.1, sentence-transformers 6.3.0, kernels 0.19.3 |
|---|---|
| Token IDs of all 152,982 indexed passages | Identical |
| Vector difference (L2), 194 queries and 1,190 sampled passages | At most 0.00000055; the limit was 0.0001 |
| Retrieval metrics and pipeline candidate sets | Identical |
| Top-10 lists | 6 of 582 differ, all between candidates tied within 0.00000012 |

**The existing indexes are kept.** Rebuilding would give the same vectors apart from rounding.
`metadata.json` does not record library versions, so repeat this comparison before changing one of
these packages or `tokenizers`. Rebuild if passage tokens change or the limit is exceeded. The unit
tests use a fake model and cannot detect either.

Transformers 5 tokenizes two kinds of query differently. Neither occurs in an indexed passage:

- **Invisible characters at the end**, such as a zero-width space, which trimming does not remove. They
  no longer change the result: 28 of 28 Nepali phrases kept the top 4 local skills of the clean text,
  against 12 before.
- **Literal special tokens** surrounded by spaces, such as `</s>` or `<mask>`. Candidates can differ.

**Accepted for local development only (2026-12-22).** Production memory is still a
[deployment blocker](DEPLOYMENT.md#open-deployment-blockers).

| Per process | Before | Now | Change |
|---|---|---|---|
| Import and load the model | 14.8 s | 20.5 s | +39% |
| Memory with the model | 717 MiB | 820 MiB | +14% |
| Memory after queries, without indexes | 838 MiB | 937 MiB | +12% |
| Memory with all three indexes | 1,417 MiB | 1,505 MiB | +6% |

Query and search times did not change measurably.

**To go back**, restore the earlier `requirements-embeddings.txt` from Git and install it in a new
virtual environment without `constraints.txt`. The indexes work with both sets.

## Corpora and indexes

Each concept yields one passage per label, alias and distinct description field.

| Corpus | Concepts | Passages | On disk |
|---|---|---|---|
| `local_skill` (active skills, names and aliases) | 376 | 912 | 1.6 MB |
| `esco_skill` (ESCO 1.2.1) | 13,939 | 115,537 | 206 MB |
| `esco_occupation` (ESCO 1.2.1) | 3,039 | 36,679 | 67 MB |

Run from `backend/`:

```bash
python manage.py build_embedding_index --corpus local_skill
python manage.py build_embedding_index --corpus esco_skill
python manage.py build_embedding_index --corpus esco_occupation
# Counts and content hash only; no model, no files written:
python manage.py build_embedding_index --corpus esco_skill --dry-run
```

Each index is `<EMBEDDINGS_INDEX_DIR>/<corpus>/` with `vectors.npy`, `documents.json` and
`metadata.json`. `backend/var/` is Git-ignored. Files are replaced atomically and metadata is
written last. Pickled data is never loaded.

### Integrity and rebuild conditions

| Condition | Result |
|---|---|
| No `metadata.json` | `IndexNotFoundError` |
| Unreadable or missing artifact, wrong shape, type or corpus, unknown format | `IndexCorruptedError` |
| Malformed passage entry, or passage or concept count differs from metadata | `IndexCorruptedError` |
| Passages do not match the recorded content hash | `IndexCorruptedError` |
| NaN or infinite vector value | `IndexCorruptedError` |
| Different dimension or prefix strategy | `IndexStaleError`, always |
| Different model or revision | `IndexStaleError` unless `allow_stale=True` |
| Corpus hash differs from `expected_corpus_hash` | `IndexStaleError` unless `allow_stale=True` |

Rebuild after changing the model, revision or passage construction, after adding, renaming,
deactivating or re-aliasing local skills, and after importing an ESCO release.

`load_index` always checks the stored passages against the recorded hash. It detects a **changed
database** only when the caller passes `expected_corpus_hash`. The NLP pipeline makes its own check;
the commands currently do not. Compare the `--dry-run` hash with `corpus_content_hash` in `metadata.json`.
Concept IDs contain database primary keys, so an index is valid only for the database it was built
from. The hash covers concept ID, passage kind, text and source URI, not
passage order, display names or vectors; finite but altered vectors are not detected.

## Measurements

Intel i5-8265U laptop, four CPU threads, with other work running, with the earlier library versions.
Treat as indicative.

| Operation | Median | p95 |
|---|---|---|
| Embed one query (warm) | 66 ms | 131 ms |
| Search `local_skill` | 1.0 ms | 1.3 ms |
| Search `esco_skill` | 36 ms | 42 ms |
| Search `esco_occupation` | 11 ms | 13 ms |

Before vectorization the ESCO skill median was 659 ms; results are identical.

### Build measurements (measured)

Historical measurements of the original builds, recorded with `/usr/bin/time -v` and four threads
on 2026-12-20. The ESCO logs are in `backend/var/logs/` (local, Git-ignored); the `local_skill`
figures come from the output of its original build session.

| Corpus | Passages | Total wall time | Embedding only | Per passage | Peak RSS |
|---|---|---|---|---|---|
| `local_skill` | 766 | 41.69 s | 34.11 s | 44.53 ms | 914,288 KiB (0.87 GiB) |
| `esco_skill` | 115,537 | 37 m 55.96 s | 2,248.85 s | 19.46 ms | 2,064,968 KiB (1.97 GiB) |
| `esco_occupation` | 36,679 | 14 m 27.84 s | 854.49 s | 23.30 ms | 1,422,100 KiB (1.36 GiB) |

The totals include reading the database, loading the model and writing the index.

**Do not estimate build time from these rates.** They ranged from 19 to 45 ms per passage. An earlier
13-second estimate for `local_skill`, extrapolated from a later 256-passage sample, was wrong.

## Deployment considerations

- **Build memory.** Plan for 2 GiB free to build `esco_skill`; see the measured peaks above.
- **Serving memory.** About 820 MiB with the model and 1.5 GiB with all three indexes, against 73 MiB
  for Django alone. This is **per worker process**.
- **Cold start.** The first query took 25.7 s in one run and 32.9 s in an earlier one, including imports
  and model load. Loading indexes
  took a further 6.5 s for ESCO skills, 1.9 s for occupations and 0.02 s for local skills. Neither
  should happen inside a web request.
- **Disk.** Model cache 471 MB, indexes about 275 MB, PyTorch about 725 MB.
- These requirements are likely to exceed small hosting plans. A separate process or
  a local-skills-only index would reduce them.
- A deployment that embeds queries must also install `requirements-embeddings.txt`.

## Evaluation

> **Provisional.** The `quality-v6-r2` annotations are pending human review and are a development
> set. The 36 scored concepts are 9 distinct skills repeated in four language styles.

- **Oracle**: queries are gold expressions, as in `evaluate_embedding_retrieval`. This is the best
  case and hides extraction and validation errors.
- **Actual**: queries are what Groq returned, as in `evaluate_groq_retrieval`.
- **Conditional** recall covers concepts that were extracted and passed validation;
  **end-to-end** covers all 36.

| E5, local skills | n | R@1 | R@3 | R@10 | MRR |
|---|---|---|---|---|---|
| Oracle English | 36 | .917 | 1.0 | 1.0 | .958 |
| Oracle, full raw sentence | 36 | .583 | .889 | .889 | .727 |
| Actual Groq English, conditional | 35 | .914 | 1.0 | 1.0 | .957 |
| Actual Groq English, end to end | 36 | .889 | .972 | .972 | .931 |
| Actual raw phrase, end to end | 36 | .778 | .806 | .861 | .804 |
| Lexical, Groq English, end to end | 36 | .611 | .694 | .750 | .663 |

The one end-to-end loss is an extraction error (`rn-06`). Equal-weight lexical fusion lowered R@1.

**ESCO diagnostics.** Only one ESCO skill is annotated (ranked first with Groq English) and no
occupation is, so ESCO accuracy is unmeasured. Raw Nepali phrases often retrieve unrelated ESCO
concepts.

```bash
python manage.py semantic_retrieval_diagnostics --corpus esco_skill --top-k 5
python manage.py evaluate_embedding_retrieval --top-k 10
python manage.py evaluate_groq_retrieval --state <groq-full-state.json> --output <new.json>
```

Method and replay limits: [GROQ_RETRIEVAL_EVALUATION.md](GROQ_RETRIEVAL_EVALUATION.md).

## Known limitations

- **Taxonomy gaps.** No local equivalent was annotated for motorcycle repair, engine fault
  diagnosis, colour mixing, masonry, room disinfection or momo making. Retrieval still returns a
  confident neighbour, such as Electrical Repair for motorcycle repair.
- **Specificity.** Generic "wiring" ranks House Wiring first.
- **Negation.** Embeddings do not represent negation; contextual validation must run first. Its
  own gaps are listed in [CONTEXTUAL_NLP_SAFETY.md](CONTEXTUAL_NLP_SAFETY.md).
- No held-out set exists, and no Nepali speaker has reviewed the annotations or negation forms.

## Tests

```bash
python manage.py test taxonomy.test_embeddings taxonomy.test_embedding_index \
  taxonomy.test_groq_retrieval_evaluation --settings=config.test_settings
```

`taxonomy.test_semantic_integration` covers the NLP pipeline. All use a fake model and synthetic
indexes. No download, ESCO index or external service is needed,
and they also pass without the optional packages. CI runs them both ways.
