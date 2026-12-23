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
GEMINI_THINKING_LEVEL=low
```

The remaining settings bound timeout, retries, input/output sizes, requests per
minute, and requests per day. Never put the key in `frontend/.env`, a `VITE_`
variable, logs, fixtures, or Git. Enabling the flag without a key fails safely.
SDK retries are explicitly disabled and automatic continuation is explicitly
off. The adapter owns the bounded retry loop so each outbound extraction,
disambiguation, and retry attempt is quota-checked and counted.

Hydrogen supports `low`, `medium`, `high`, and `xhigh` thinking levels. The
provider sends the configured level explicitly for both extraction and
disambiguation; `low` is the default for this bounded normalization task. An
unsupported value fails Django configuration at startup. The synchronous
application timeout remains 30 seconds: successful diagnostics at roughly
1.6-2.6 seconds do not justify lengthening user-facing waits. The diagnostic
command's separate 90-second timeout is evidence collection only.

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

The user-operated five-sample multilingual smoke-test resume command is:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py evaluate_nlp \
  --live \
  --representative \
  --request-budget 15 \
  --daily-request-limit 15 \
  --requests-per-minute 4 \
  --minimum-attempt-interval 15.1 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-smoke-state.json \
  --output $HOME/karmasheel-evaluation/gemini-smoke-report.json \
  --allow-config-transition \
  --verbose-progress
```

`--representative` selects `en-01`, `ne-01`, `rn-01`, `mx-01`, and `an-01`.
Alternatively, repeat `--sample-id ID` for an explicit ordered selection. Live
mode requires `--state`; the state is atomically updated after each sample.
Rerunning the same command skips completed samples and retries only pending or
interrupted samples, including after the next daily quota window. Partial errors
remain in the state file for review.

`--allow-config-transition` is required once when resuming the historical smoke
state after adopting explicit low thinking. It never resets the 15-attempt
lifetime ceiling or its recorded attempts. Instead, it appends old/new
configuration hashes and a timestamp to `configuration_history`, annotates old
records as incompatible, and excludes them from current quality metrics. A
resume without this explicit flag fails closed. Once transitioned, the same
command remains safely resumable; no further transition is created when hashes
already match.

The full 50-sample evaluation uses a separate 150-attempt lifetime ceiling and
the same shared daily ledger. Compatible completed smoke predictions are reused
with provenance and are never requested twice:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py evaluate_nlp \
  --live \
  --request-budget 150 \
  --daily-request-limit 15 \
  --requests-per-minute 4 \
  --minimum-attempt-interval 15.1 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --reuse-state $HOME/karmasheel-evaluation/gemini-smoke-state.json \
  --state $HOME/karmasheel-evaluation/gemini-full-state.json \
  --output $HOME/karmasheel-evaluation/gemini-full-report.json \
  --verbose-progress
```

Press `Ctrl+C` once to stop. The command catches the interruption, atomically
saves state, and prints a resume notice. Resume after interruption or after the
daily reset by rerunning the exact same command. It does not sleep until the
next day. Inspect partial/final evidence with a local editor or, for example,
`python -m json.tool $HOME/karmasheel-evaluation/gemini-full-report.json`.

### Controlled production-schema validation

The provider receives a compact schema without Pydantic-generated titles,
defaults, bounds, or `$defs`/`$ref`. It retains all fields, enums, required
properties, nested object boundaries, `additionalProperties: false`, and the
nullable experience-years value. The unchanged Pydantic models then enforce
the stricter length, count, numeric, and semantic constraints locally. This
reduces schema complexity; it does not establish that any removed keyword was
the cause of the historical HTTP 400. That response body was not persisted.

Run only the corrected synthetic `en-01` production extraction with a hard
one-attempt ceiling for this invocation:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py evaluate_nlp \
  --live \
  --sample-id en-01 \
  --request-budget 15 \
  --run-request-budget 1 \
  --max-adapter-retries 0 \
  --daily-request-limit 15 \
  --requests-per-minute 4 \
  --minimum-attempt-interval 15.1 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-smoke-state.json \
  --output $HOME/karmasheel-evaluation/gemini-smoke-report.json \
  --allow-config-transition \
  --verbose-progress
```

`--run-request-budget 1` blocks extraction retries and any later
disambiguation request before it reaches Google. `--max-adapter-retries 0`
also makes the adapter fail immediately. The SDK itself remains configured for
one total SDK attempt and automatic continuation remains disabled. The schema
and retry policy are included in the evaluation configuration hash, so the
existing seven attempts and records are preserved under their prior provenance
and excluded from metrics for the new configuration.

### Progressive Hydrogen schema compatibility

`progress_gemini_schema` uses a separate state file and the same project-wide
quota ledger. Its nine-attempt lifetime ceiling must be explicitly acknowledged
on every invocation. Each invocation executes only the named stage and can make
at most one outbound request. It never advances automatically. The externally
verified scalar schema is recorded as the zero-request baseline.

Stages are ordered as follows:

1. `A_verified_scalar` — preserved external baseline; never re-requested.
2. `B_arrays` — English electrician baseline with occupation and skill arrays.
3. `C_phrases_language` — Romanized/mixed Nepali plumber vocabulary, original
   phrases, normalized English, language, and explicit occupation evidence.
4. `D_classification_negation` — mixed Nepali mason vocabulary, inferred
   occupation, brick/plaster skills, and negated tile fitting.
5. `E_experience_nullable` — mixed carpenter vocabulary, four years of
   experience, furniture, wood cutting, door fitting, and polishing.
6. `F_complete_compact` — mixed motorcycle-mechanic vocabulary, CTEVT
   qualification, servicing skills, and negated EFI tuning.
7. `G_production_prompt` — employer cook request with required momo/Nepali-food
   skills, preferred tandoor experience, and two required years.
8. `H_production_disambiguation` — mixed welder vocabulary and bounded real
   local taxonomy/ESCO welding candidates.

HTTP 500, 502, 503, 504, network failures, and timeouts are recorded as
inconclusive and stop the progression. HTTP 400 is recorded as a rejection with
sanitized details. A stage can run only after its predecessor completed.

The first authorized Stage B command is:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py progress_gemini_schema \
  --stage B_arrays \
  --authorize-progression-budget 9 \
  --timeout-seconds 90 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-schema-progression-state.json
```

Stage C supersedes one preserved, inconclusive HTTP 503 attempt made with the
old electrician prompt. The command therefore requires an explicit definition
transition. Before sending anything, it moves the old record unchanged into
`stage_attempt_history`, records both old/new prompt and schema hashes, and
preserves the current progression counter. It never modifies Stage A or the
completed Stage B record:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py progress_gemini_schema \
  --stage C_phrases_language \
  --authorize-progression-budget 9 \
  --authorize-stage-transition \
  --timeout-seconds 90 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-schema-progression-state.json
```

Progressive stages are compatibility diagnostics, not the 50-sample quality
evaluation. Equivalent English occupation/skill labels are accepted by bounded
semantic assertions. The state records expected language, occupation evidence,
skills, negation, experience, qualifications, and requirement classification
beside the actual synthetic prediction.

If a process stops with `status: running`, the command distinguishes two cases.
An explicitly marked unreserved/not-started record can resume only with
`--resume-unstarted`. A reserved, outbound-started, or legacy-uncertain record
is never resent automatically. Retrying it requires
`--authorize-uncertain-retry`; the command archives the running record without
refunding its attempt and then spends at most one new attempt. For the preserved
Stage C record whose third attempt was reserved before lifecycle markers were
available, use:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py progress_gemini_schema \
  --stage C_phrases_language \
  --authorize-progression-budget 9 \
  --authorize-uncertain-retry \
  --timeout-seconds 90 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-schema-progression-state.json
```

The original nine-attempt progression ceiling can be extended exactly once to
15. The command rejects silent extension, ceiling reduction, and values above
15. Extension requires the new ceiling, an explicit authorization flag, and a
non-empty reason. It appends `previous_ceiling`, `new_ceiling`, `reason`,
`extended_at`, and `preserved_request_attempts` to `budget_extensions` without
changing consumed attempts or any stage evidence.

An inconclusive terminal stage is also never resent merely because the ceiling
was extended. It requires `--authorize-terminal-retry`, which archives the
terminal record and permits at most one new request. To extend the preserved
4/9 state and explicitly retry the unchanged plumber Stage C once:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py progress_gemini_schema \
  --stage C_phrases_language \
  --authorize-progression-budget 15 \
  --authorize-budget-extension \
  --budget-extension-reason "Controlled retries after inconclusive Hydrogen high-demand responses" \
  --authorize-terminal-retry \
  --timeout-seconds 90 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-schema-progression-state.json
```

The application and evaluation tools must point to the same absolute
`GEMINI_QUOTA_LEDGER_PATH` to share the 4 RPM, 15 RPD, Pacific-day, and 15.1
second spacing controls on one host. File locking makes the ledger process-safe
on that host. It is not a distributed multi-host quota service; deployments on
multiple hosts need a shared transactional backend.

Interactive extraction defaults to zero adapter retries. One analysis is hard
limited to two actual provider attempts: extraction and, only if needed, one
bundled disambiguation. The optional file-backed circuit breaker opens after two
consecutive transient failures, cools down for three minutes, permits one
process-safe half-open probe, and closes after success. A probe that ends without
evidence about provider health (quota, budget, local error or invalid response) is
released, so the next request may probe at once; a probe that times out or meets a
transient failure reopens the circuit. If a process dies during a probe, another request
may take it over after five minutes. Evaluation and
diagnostic commands disable the application circuit breaker explicitly so their
evidence remains independently attributable.

Free-tier occupational text must be synthetic or minimized and non-personal.
The UI displays the exact transmission preview and requires confirmation that
names, contacts, exact addresses, employer identities, and confidential facts
were removed. Server checks reject common contact, URL, and address patterns,
but regex checks cannot guarantee anonymization. Raw narratives are not cached.

### Interactions compatibility diagnostic

If Hydrogen works in AI Studio but the integration receives provider failures,
run the user-operated diagnostic before resuming evaluation. It conservatively
records one manually executed Playground request, shares the evaluation quota
ledger, permits at most four outbound attempts, disables SDK retries and
automatic continuation, and stops immediately when a stage fails:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py diagnose_gemini \
  --execute-live \
  --manual-attempts 1 \
  --max-outbound-attempts 4 \
  --timeout-seconds 90 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-api-diagnostic-state.json
```

The stages isolate: plain text with low thinking, a minimal JSON schema with low
thinking, the production schema with low thinking, and the production-style
request with Hydrogen's default thinking. The command prints the SDK-validated
serialized field names, never credentials or headers. Rerunning it skips
successful stages, preserves failures, and never exceeds the four-attempt
lifetime ceiling recorded in its state file.

After a successful plain-text request and a native simple-schema HTTP 503, use
the structured-output isolation mode for the two remaining attempts:

```bash
cd "$(git rev-parse --show-toplevel)/backend"
PYTHONUNBUFFERED=1 ../.venv/bin/python manage.py diagnose_gemini \
  --execute-live \
  --structured-isolation \
  --manual-attempts 1 \
  --max-outbound-attempts 4 \
  --timeout-seconds 90 \
  --quota-state $HOME/karmasheel-evaluation/gemini-evaluation-quota.json \
  --state $HOME/karmasheel-evaluation/gemini-api-diagnostic-state.json
```

This mode refuses fresh or incompatible state. Attempt three requests JSON-only
text without `response_format`, parses it locally, and validates exactly
`occupations: list[str]` and `skills: list[str]` with extra fields forbidden.
Only if that succeeds, attempt four repeats the original minimal native schema.
Raw synthetic output, parsed JSON, validation status, request provenance,
latency, and available usage are preserved. Any provider or local-validation
failure stops the run immediately.

`--request-budget` is the lifetime cap for one evaluation state and includes
extraction, disambiguation, and adapter retries across resumed processes. Its
counter is atomically persisted for every outbound attempt. The file supplied
to `--quota-state` is a separately locked, host-local ledger shared by smoke and
full evaluation state files. It enforces the rolling four RPM limit, 15 RPD,
and 15.1-second interval across process restarts; RPD resets at midnight in
`America/Los_Angeles`, matching Google's documented Pacific reset. The lifetime
ceiling may therefore span multiple daily windows without being reset.

State is bound to the dataset SHA-256, model ID, extraction instruction/schema,
and scoring methodology. Mismatches fail closed. Legacy smoke state is upgraded
without erasing its three failed attempts; its file timestamp places those
attempts in their original Pacific quota window. Provider errors remain partial
evidence and are excluded from completed-prediction accuracy.

This ledger coordinates evaluation commands that use the same local path. It
cannot see application workers, another machine, AI Studio, or other clients
using the same Google project. Django cache quotas remain an additional
process/shared-cache guard, and Google's project quota is authoritative. Use a
shared atomic cache before multi-worker application activation.

The report and state retain per-sample predictions, latency, actual request
attempts, local/ESCO matches, negation, unresolved terms, and token usage when
the Interactions response supplies it. Reports include skill precision/recall/
F1, occupation accuracy, ESCO mapping accuracy where labelled, and JSON
validity. Mocked tests verify control flow and validation; they are not evidence
of model quality.

Reports separate raw extraction precision/recall/F1 from canonical local-skill
mapping precision/recall/F1 and ESCO mapping accuracy. For example, the raw
label `install house wiring` is not counted as exact `house wiring`, while the
anchored action-phrase normalizer can map it to the canonical local skill. It
does not use general substring acceptance, and negated extracted skills remain
excluded. When no compatible prediction has completed, quality and JSON-validity
metrics are `null` rather than a misleading measured zero.

## Known limitations

- PostgreSQL ESCO v1.2.1 is activated locally; other deployment databases still
  require independent migration and import verification.
- Free-tier availability and data-handling terms can change and must be reviewed
  before enabling real user input.
- Text PII detection cannot identify every form of personal data.
- ESCO-only concepts are not silently promoted into the local taxonomy.
- No live quality or latency figures exist until a user-authorized bounded run.
- A host-local quota ledger cannot account for traffic from other hosts or
  clients sharing the Google project.
- Full evaluation may require several Pacific quota windows and must be resumed
  manually; the command never waits for hours for a daily reset.
- Gemini is an optional normalization assistant and remains outside synchronous
  recommendation ranking; ranking uses stored structured concepts and
  deterministic scoring.
