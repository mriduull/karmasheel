# Occupational NLP providers

Karmasheel's deterministic local taxonomy and ESCO pipeline accepts an
`OccupationalNLPProvider`. Gemini and Groq adapters implement the same bounded
operations: production-schema extraction, bundled candidate disambiguation,
telemetry, and a maximum two-request analysis scope. Provider output is always
validated locally and cannot persist a mapping without user confirmation.

There is no automatic cross-provider fallback. `NLP_PROVIDER` selects exactly
one adapter. `NLP_ENABLED=False` remains the default.

## Configuration

```text
NLP_ENABLED=False
NLP_PROVIDER=gemini                 # gemini or groq
GROQ_MODEL=openai/gpt-oss-120b
GROQ_REASONING_EFFORT=low
GROQ_TEMPERATURE=0.6
GROQ_REQUEST_TIMEOUT_SECONDS=30
GROQ_MAX_RETRIES=0
```

Gemini's existing `GEMINI_*` configuration remains supported. When
`NLP_ENABLED` is absent, the legacy `GEMINI_NLP_ENABLED` value supplies its
default for backward compatibility.

## Groq accounting

The proposed internal ceilings are 6 RPM, 80 requests per rolling 24 hours,
6,000 tokens per rolling minute, and 150,000 tokens per rolling 24 hours. They
are deliberately below Groq's published Free Plan baseline and are not proof of
this organization's entitlement. Check Groq Console before every live campaign.

The shared ledger reserves estimated input plus maximum completion tokens before
transmission. A transmitted request is never refunded. Successful responses
replace estimates with provider-reported prompt, completion, total, and
reasoning metadata; reasoning tokens are recorded as a completion-token subset,
not added to total tokens again. Diagnostic evidence is imported idempotently so
the three completed diagnostics are counted once.

Evaluation may wait for one bounded, pre-reservation quota deferral when the
rolling window will clear within `GROQ_MAX_EVALUATION_QUOTA_WAIT_SECONDS`
(default 60). Longer deferrals remain resumable and consume no attempt.
Interactive application requests never wait on this mechanism; they return the
explicit `quota_deferred` unavailable state. Reservations larger than the
configured token capacity are rejected rather than retried.

Groq documents request/token reset durations through response headers but does
not document a Pacific calendar-day reset. Karmasheel therefore enforces the
safer rolling 60-second and rolling 24-hour windows.

## Evaluation provenance

Groq and Gemini use separate state and quota files. Provider, exact model,
prompt/schema material, generation settings, latency, token usage, and
configuration hash are recorded. State reuse across providers is rejected.
Availability failures are excluded from quality metrics.

The successful diagnostic baseline is preserved unchanged:

- Production schema hash: `953bc4d85a1435d697ae9e9e17c53f4bef90932fad68444465a2c35f71dcd359`
- Model: `openai/gpt-oss-120b`
- Reasoning: `low`
- Temperature: `0.6`

Evaluation additionally reports original-phrase fidelity, explicit-evidence
accuracy, unsupported-experience rate, qualification-hallucination rate,
negation accuracy, and required/preferred classification. These checks do not
change the successful prompt; any prompt revision requires a new hash and a
separate evaluation state.

Quality reports use a separately versioned methodology. They retain raw exact
label metrics, report canonical local mapping independently, include every
metric numerator and denominator, distinguish successful-response JSON validity
from overall output coverage, and classify zero-attempt internal quota deferrals
separately from provider failures.

Deterministic fallback suppresses local matches when the surrounding clause has
a recognized negation or ambiguity marker. Suppressed matches remain available
for manual selection but are not returned as positive suggestions. This is a
conservative safeguard, not a claim of comprehensive multilingual negation
understanding.

## Five-sample Groq smoke evaluation

Do not run until live evaluation and privacy approval are explicit:

```bash
cd "$(git rev-parse --show-toplevel)/backend"

../.venv/bin/python manage.py evaluate_nlp \
  --provider groq \
  --live \
  --representative \
  --request-budget 10 \
  --run-request-budget 10 \
  --daily-request-limit 80 \
  --requests-per-minute 6 \
  --minimum-attempt-interval 10.1 \
  --state $HOME/karmasheel-evaluation/groq-smoke-state.json \
  --quota-state $HOME/karmasheel-evaluation/groq-shared-quota.json \
  --output $HOME/karmasheel-evaluation/groq-smoke-report.json \
  --verbose-progress
```

The command is safely resumable. It stops after a provider failure. At most two
requests are permitted per sample and ten across this state file/invocation.

## Privacy gate

Only synthetic evaluation text is authorized. Groq says inference content is
not retained by default, but reliability/abuse logs may retain it for up to 30
days unless Zero Data Retention is enabled. Organization Data Controls, ZDR,
data location, legal terms, and actual account limits require approval before
real occupational descriptions can be sent.

### User-verified Groq account configuration (2026-12-19)

The user verified the following through Groq Console screenshots. These are
account observations supplied by the user, not independently queried API
evidence:

- Plan: Free.
- `openai/gpt-oss-120b` permission: enabled.
- Organization limits: 10 RPM, 100 RPD, 8,000 TPM, and 200,000 TPD.
- Global Zero Data Retention: enabled.
- Inference APIs Zero Data Retention: enabled.
- Batch processing: disabled.
- Fine-tuning and LoRA: disabled.

Karmasheel continues to enforce the lower internal 6 RPM, rolling 80-request,
6,000 TPM, and rolling 150,000-token ceilings. These checks do not authorize
real-user processing; only synthetic evaluation data is currently approved.
