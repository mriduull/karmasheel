# Groq GPT-OSS 120B diagnostic

This diagnostic checks Groq API and schema compatibility only. Groq is not an
application provider, is not a fallback for Gemini, and is not part of ranking.
Every input is synthetic.

## Safeguards

- Offline planning is the default; `--execute-live` is mandatory for a request.
- Each invocation can make at most one non-streaming request with a fresh chat.
- The official SDK is constructed with `max_retries=0` and a bounded timeout.
- The initial lifetime ceiling is three reserved attempts. A stage with terminal
  or uncertain evidence is never resent automatically.
- A Groq-only locked ledger enforces at most 3 RPD, 3 RPM, and 20.1 seconds
  between attempts. These deliberately conservative limits do not replace the
  organization limits shown in Groq Console.
- Reservation is persisted before transmission, and outbound/terminal times are
  persisted separately. Evidence and quota files live outside the repository.
- Response content is retained only for these synthetic diagnostics. Secrets and
  authorization data are redacted from errors.

Default evidence paths:

```text
$HOME/karmasheel-evaluation/groq-diagnostic-state.json
$HOME/karmasheel-evaluation/groq-diagnostic-quota.json
```

## Stages

- A: basic authentication/model connectivity and plain text.
- B: native strict JSON Schema with occupation and skills, followed by local
  Pydantic validation.
- C: the existing full production extraction instruction, unchanged compact
  provider schema, and strict `MultilingualExtraction` validation against the
  synthetic Romanized Nepali plumber fixture. This is compatibility testing,
  not a quality evaluation or production-provider approval.

Inspect an offline plan:

```bash
cd backend
../.venv/bin/python manage.py diagnose_groq --stage A
```

The first live request must be initiated by the user explicitly:

```bash
cd backend
../.venv/bin/python manage.py diagnose_groq \
  --stage A \
  --execute-live \
  --authorize-diagnostic-budget 3 \
  --state $HOME/karmasheel-evaluation/groq-diagnostic-state.json \
  --quota-state $HOME/karmasheel-evaluation/groq-diagnostic-quota.json
```

Do not run the next stage until the preceding evidence has been reviewed. The
command intentionally provides no retry or reset option.

## Provider limitations

Groq documents strict JSON Schema support for GPT-OSS 120B, but live Stage C is
still required to prove compatibility with this exact schema and prompt. Strict
output does not prove semantic accuracy. Organization limits must be confirmed
in Groq Console before live execution. Provider data-processing terms and any
temporary abuse/reliability logging must be accepted before real data is ever
considered; this diagnostic sends synthetic text only.
