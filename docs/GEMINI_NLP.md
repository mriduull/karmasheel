# Gemini multilingual occupational NLP

## Status and model

Phase 2 uses the official Google GenAI Python SDK and the exact model identifier
`gemini-4-hydrogen`. The feature is disabled by default. No fallback model or
paid billing path is configured.

Official references:

- [Gemini models](https://ai.google.dev/gemini-api/docs/models)
- [Structured outputs](https://ai.google.dev/gemini-api/docs/structured-output)
- [Google GenAI SDKs](https://ai.google.dev/gemini-api/docs/libraries)
- [Gemini API pricing and data handling](https://ai.google.dev/gemini-api/docs/pricing#gemini-4-hydrogen)

The free tier is listed as free of charge, but Google states that free-tier
inputs and outputs may be used to improve its products. Real user processing
must remain disabled until product/privacy review is complete.

## Server configuration

Install dependencies in the repository-root `.venv`, copy values from
`.env.example`, and place the secret only in the repository-root `.env`:

```dotenv
GEMINI_NLP_ENABLED=False
GEMINI_API_KEY=
GEMINI_MODEL=gemini-4-hydrogen
```

The remaining settings bound timeout, retries, input/output sizes, requests per
minute, and requests per day. Never put the key in `frontend/.env`, a `VITE_`
variable, logs, fixtures, or Git. Enabling the flag without a key fails safely.
SDK retries are explicitly disabled and automatic continuation is explicitly
off. The adapter owns the bounded retry loop so each outbound extraction,
disambiguation, and retry attempt is quota-checked and counted.

## Pipeline

1. Reject empty input and text containing email addresses or Nepal-format phone
   numbers.
2. Preserve deterministic local names, reviewed aliases, and existing fuzzy
   taxonomy behavior.
3. Ask Gemini for schema-constrained extraction of English, Nepali Devanagari,
   Romanized Nepali, or mixed text.
4. Preserve explicit/inferred evidence, negation, required/preferred status,
   experience, and qualifications.
5. Search only bounded local/ESCO candidates. Exact candidates are selected
   deterministically; Gemini may disambiguate only the bounded list.
6. Reject every identifier not present in that exact candidate set. Suggestions
   always require user confirmation; unresolved terms remain visible.

The complete ESCO dataset is never sent to Gemini. Provider output is untrusted,
validated against strict Pydantic schemas, and never treated as permission to
create a local `SkillTag`. ESCO-only frontend suggestions remain reviewable text;
the current profile/job serializers can persist them only through the existing
local matching and unmatched-term review workflow.

## Failure and privacy behavior

Timeouts, malformed JSON, missing configuration, and local/provider quotas are
classified and return deterministic local matches where possible. The UI keeps
manual entry available. Prompt instructions treat user content as data, and all
returned database identifiers are server-validated. Do not submit names,
contact details, identity documents, credentials, or exact residential
coordinates. Automated detection is defense-in-depth, not a complete DLP system.

## Mapping assistance

Preview a resumable, bounded local-to-ESCO batch without making writes:

```bash
cd backend
../.venv/bin/python manage.py suggest_esco_mappings --limit 10 --after-id 0
```

`--execute-live` is the only mode that calls Gemini or creates suggestions. It
requires explicit approval, enabled configuration, and a small bound (maximum
25). Created rows are `SUGGESTED`, never `APPROVED`; existing decisions are
skipped. Relations are equivalent, broader, narrower, related, or no suitable
mapping, preserving Nepal-specific skills with no ESCO equivalent.

## Evaluation

The versioned fixture `backend/taxonomy/data/nlp_evaluation_v1.json` contains 50
manually labelled synthetic samples: 10 each for English, Nepali Devanagari,
Romanized Nepali, mixed language, and ambiguous/negated inputs. Expected labels
are separate from prediction files.

Offline scoring is the default and cannot call Gemini:

```bash
cd backend
../.venv/bin/python manage.py evaluate_nlp --predictions /path/to/predictions.json
```

Select arbitrary samples without calling Gemini:

```bash
../.venv/bin/python manage.py evaluate_nlp \
  --predictions /path/to/predictions.json \
  --sample-id en-01 --sample-id an-01 \
  --output /tmp/karmasheel-evaluation-offline.json
```

The approved five-sample multilingual smoke test is:

```bash
cd backend
../.venv/bin/python manage.py evaluate_nlp \
  --live \
  --representative \
  --request-budget 15 \
  --minimum-attempt-interval 15.1 \
  --state /tmp/karmasheel-gemini-smoke-state.json \
  --output /tmp/karmasheel-gemini-smoke-report.json
```

`--representative` selects `en-01`, `ne-01`, `rn-01`, `mx-01`, and `an-01`.
Alternatively, repeat `--sample-id ID` for an explicit ordered selection. Live
mode requires `--state`; the state is atomically updated after each sample.
Rerunning the same command skips completed samples and retries only pending or
interrupted samples, including after the next daily quota window. Partial errors
remain in the state file for review.

The `--request-budget` is an absolute cap for the state file and includes
extraction, disambiguation, and adapter retries across resumed processes. Its
counter is atomically persisted immediately before each outbound attempt.
`--minimum-attempt-interval 15.1` independently keeps the smoke test within four
attempts per rolling minute. RPM and RPD counters
use Django's cache and are checked before each attempt; RPD resets at midnight
Pacific to match Google. They are shared across processes only when Django uses
a shared cache such as Redis. The default local-memory cache shares counters
only inside one server process, so production deployment requires a shared
cache for cross-worker enforcement. Google project quotas remain the final
upstream limit.

The report and state retain per-sample predictions, latency, actual request
attempts, local/ESCO matches, negation, unresolved terms, and token usage when
the Interactions response supplies it. Reports include skill precision/recall/
F1, occupation accuracy, ESCO mapping accuracy where labelled, and JSON
validity. Mocked tests verify control flow and validation; they are not evidence
of model quality.

## Known limitations

- PostgreSQL ESCO v1.2.1 is activated locally; other deployment databases still
  require independent migration and import verification.
- Free-tier availability and data-handling terms can change and must be reviewed
  before enabling real user input.
- Text PII detection cannot identify every form of personal data.
- ESCO-only concepts are not silently promoted into the local taxonomy.
- No live quality or latency figures exist until a user-authorized bounded run.
