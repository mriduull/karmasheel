"""User-operated, quota-bounded Gemini Interactions compatibility diagnostic."""

import json
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from pydantic import BaseModel, ConfigDict

from taxonomy.gemini_provider import EXTRACTION_INSTRUCTION, PersistentEvaluationQuota
from taxonomy.management.commands.evaluate_nlp import atomic_json_write
from taxonomy.nlp_schemas import MultilingualExtraction


SYNTHETIC_TEXT = "I work as an electrician and install house wiring."
SIMPLE_SCHEMA = {
    "type": "object",
    "properties": {"occupation": {"type": "string"}, "skill": {"type": "string"}},
    "required": ["occupation", "skill"],
    "additionalProperties": False,
}


class PromptJsonExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    occupations: list[str]
    skills: list[str]


class Command(BaseCommand):
    help = "Run up to four stop-on-failure Hydrogen compatibility diagnostics."

    def add_arguments(self, parser):
        parser.add_argument("--execute-live", action="store_true")
        parser.add_argument("--state", required=True)
        parser.add_argument("--quota-state", required=True)
        parser.add_argument("--manual-attempts", type=int, default=1)
        parser.add_argument("--max-outbound-attempts", type=int, default=4)
        parser.add_argument("--timeout-seconds", type=float, default=90)
        parser.add_argument("--structured-isolation", action="store_true")

    def emit(self, message):
        self.stdout.write(message)
        if hasattr(self.stdout, "flush"):
            self.stdout.flush()

    def handle(self, *args, **options):
        if not options["execute_live"]:
            raise CommandError("Diagnostic is offline by default; pass --execute-live explicitly.")
        if not 1 <= options["max_outbound_attempts"] <= 4:
            raise CommandError("--max-outbound-attempts must be between 1 and 4.")
        if options["manual_attempts"] < 0 or options["timeout_seconds"] <= 0:
            raise CommandError("Manual attempts cannot be negative and timeout must be positive.")
        if settings.GEMINI_NLP["MODEL"] != "gemini-4-hydrogen":
            raise CommandError("Diagnostic is bound to gemini-4-hydrogen.")
        if not settings.GEMINI_NLP["API_KEY"]:
            raise CommandError("GEMINI_API_KEY is not configured.")

        state_path = Path(options["state"]).resolve()
        quota_path = Path(options["quota_state"]).resolve()
        state = {
            "version": 1,
            "model": settings.GEMINI_NLP["MODEL"],
            "manual_attempts_accounted": 0,
            "outbound_attempts": 0,
            "stages": {},
        }
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("model") != settings.GEMINI_NLP["MODEL"]:
                raise CommandError("Diagnostic state belongs to a different model.")
        if options["structured_isolation"]:
            if not state_path.exists():
                raise CommandError("Structured isolation requires the preserved diagnostic state.")
            if state.get("outbound_attempts") not in (2, 3, 4):
                raise CommandError("Structured isolation requires the preserved two-attempt diagnostic lineage.")
            if state.get("stages", {}).get("plain_low_thinking", {}).get("status") != "completed":
                raise CommandError("Structured isolation requires successful plain_low_thinking evidence.")
            failed_native = state.get("stages", {}).get("simple_schema_low_thinking", {})
            if failed_native.get("status") != "failed" or failed_native.get("status_code") != 503:
                raise CommandError("Structured isolation requires the preserved native-schema HTTP 503 evidence.")
            prompt_stage = state.get("stages", {}).get("prompt_json_low_thinking", {})
            if prompt_stage.get("status") in ("failed", "validation_failed"):
                raise CommandError("Diagnostic A previously failed; its terminal result is preserved and no further request is allowed.")
            plan = state.get("diagnostic_plan")
            if plan not in (None, "structured_output_isolation_v1"):
                raise CommandError("Diagnostic state is bound to a different follow-up plan.")
            state["diagnostic_plan"] = "structured_output_isolation_v1"
            atomic_json_write(state_path, state)

        quota = PersistentEvaluationQuota(
            quota_path,
            daily_limit=settings.GEMINI_NLP["REQUESTS_PER_DAY"],
            rpm_limit=settings.GEMINI_NLP["REQUESTS_PER_MINUTE"],
            minimum_interval_seconds=15.1,
        )
        missing_manual = options["manual_attempts"] - state.get("manual_attempts_accounted", 0)
        for _ in range(max(missing_manual, 0)):
            quota.claim_attempt()
            state["manual_attempts_accounted"] = state.get("manual_attempts_accounted", 0) + 1
            atomic_json_write(state_path, state)
        if missing_manual > 0:
            self.emit(f"Conservatively accounted for {missing_manual} external Playground request(s).")

        from google import genai
        from google.genai import types
        from google.genai._gaos.types.interactions.createmodelinteraction import CreateModelInteraction

        # Both SDK retries and automatic continuation are disabled. Client timeout
        # is milliseconds; per-call timeout below is seconds.
        client = genai.Client(
            api_key=settings.GEMINI_NLP["API_KEY"],
            http_options=types.HttpOptions(
                timeout=int(options["timeout_seconds"] * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        production_prompt = (
            f"{EXTRACTION_INSTRUCTION}\nContext: worker\n"
            "User-provided occupational text follows between delimiters.\n"
            f"<user_text>{SYNTHETIC_TEXT}</user_text>"
        )
        original_stages = [
            ("plain_low_thinking", {
                "model": settings.GEMINI_NLP["MODEL"], "input": SYNTHETIC_TEXT,
                "generation_config": {"thinking_level": "low"}, "store": False,
            }),
            ("simple_schema_low_thinking", {
                "model": settings.GEMINI_NLP["MODEL"], "input": SYNTHETIC_TEXT,
                "generation_config": {"thinking_level": "low"}, "store": False,
                "response_format": {"type": "text", "mime_type": "application/json", "schema": SIMPLE_SCHEMA},
            }),
            ("production_schema_low_thinking", {
                "model": settings.GEMINI_NLP["MODEL"], "input": production_prompt,
                "generation_config": {"thinking_level": "low"}, "store": False,
                "response_format": {"type": "text", "mime_type": "application/json", "schema": MultilingualExtraction.model_json_schema()},
            }),
            ("production_style_default_thinking", {
                "model": settings.GEMINI_NLP["MODEL"], "input": production_prompt, "store": False,
                "response_format": {"type": "text", "mime_type": "application/json", "schema": MultilingualExtraction.model_json_schema()},
            }),
        ]
        json_prompt = (
            "Extract occupational information from the synthetic text below. "
            "Return exactly one JSON object and no markdown, commentary, or code fences. "
            'The only allowed keys are "occupations" and "skills"; both values must be arrays of strings. '
            f"Synthetic text: {SYNTHETIC_TEXT}"
        )
        isolation_stages = [
            ("prompt_json_low_thinking", {
                "model": settings.GEMINI_NLP["MODEL"], "input": json_prompt,
                "generation_config": {"thinking_level": "low"}, "store": False,
            }),
            ("simple_schema_low_thinking_repeat", {
                "model": settings.GEMINI_NLP["MODEL"], "input": SYNTHETIC_TEXT,
                "generation_config": {"thinking_level": "low"}, "store": False,
                "response_format": {"type": "text", "mime_type": "application/json", "schema": SIMPLE_SCHEMA},
            }),
        ]
        stages = isolation_stages if options["structured_isolation"] else original_stages

        for index, (name, body) in enumerate(stages, 1):
            if state["stages"].get(name, {}).get("status") == "completed":
                self.emit(f"[{index}/4] {name}: already completed; skipping.")
                continue
            if state["outbound_attempts"] >= options["max_outbound_attempts"]:
                self.emit("Diagnostic outbound-attempt ceiling reached; stopping.")
                break
            # Validate and show the exact SDK serialization shape without headers or key.
            serialized = CreateModelInteraction.model_validate(body).model_dump(mode="json", by_alias=True, exclude_none=True)
            display_total = 2 if options["structured_isolation"] else 4
            self.emit(f"\n[{index}/{display_total}] {name}")
            self.emit(f"Serialized keys: {sorted(serialized)}")
            self.emit(f"Generation config: {serialized.get('generation_config', 'provider default')}")
            self.emit(f"Structured output: {'response_format' in serialized}")
            wait = quota.seconds_until_interval()
            if wait > 0:
                self.emit(f"Pacing: waiting {wait:.1f}s before outbound request.")
                time.sleep(wait)
            quota.claim_attempt()
            state["outbound_attempts"] += 1
            atomic_json_write(state_path, state)
            started = time.perf_counter()
            provider_succeeded = False
            output = None
            try:
                response = client.interactions.create(
                    **body,
                    timeout=options["timeout_seconds"],
                    automatic_continuation=False,
                )
                output = response.output_text or ""
                provider_succeeded = True
                parsed = None
                validation = None
                if name == "prompt_json_low_thinking":
                    parsed = json.loads(output)
                    validated = PromptJsonExtraction.model_validate(parsed)
                    parsed = validated.model_dump()
                    validation = "valid_strict_prompt_json"
                elif "response_format" in body:
                    if name.startswith("simple_schema"):
                        parsed = json.loads(output)
                        if not isinstance(parsed, dict) or not {"occupation", "skill"} <= parsed.keys():
                            raise ValueError("Simple structured response did not match required keys.")
                        validation = "valid_native_simple_schema"
                    else:
                        MultilingualExtraction.model_validate_json(output)
                        validation = "valid_native_production_schema"
                usage = getattr(response, "usage", None)
                state["stages"][name] = {
                    "status": "completed",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "output": output,
                    "parsed_json": parsed,
                    "validation": validation,
                    "provenance": {
                        "plan": state.get("diagnostic_plan", "original_diagnostic_v1"),
                        "model": settings.GEMINI_NLP["MODEL"],
                        "thinking_level": body.get("generation_config", {}).get("thinking_level", "provider_default"),
                        "native_response_format": "response_format" in body,
                        "automatic_continuation": False,
                        "sdk_attempts": 1,
                        "timeout_seconds": options["timeout_seconds"],
                    },
                    "usage": {
                        "input_tokens": getattr(usage, "total_input_tokens", None) if usage else None,
                        "output_tokens": getattr(usage, "total_output_tokens", None) if usage else None,
                        "total_tokens": getattr(usage, "total_token_count", None) if usage else None,
                    },
                }
                atomic_json_write(state_path, state)
                self.emit(f"Status: success | latency: {state['stages'][name]['latency_ms']} ms")
                self.emit(f"Output: {output}")
                if parsed is not None:
                    self.emit(f"Parsed JSON: {json.dumps(parsed, ensure_ascii=False)}")
                if validation is not None:
                    self.emit(f"Validation: {validation}")
                self.emit(f"Usage: {state['stages'][name]['usage']}")
            except Exception as exc:
                state["stages"][name] = {
                    "status": "validation_failed" if provider_succeeded else "failed",
                    "failure_scope": "local_validation" if provider_succeeded else "provider",
                    "error_type": exc.__class__.__name__,
                    "status_code": getattr(exc, "status_code", None) or getattr(exc, "code", None),
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "output": output,
                    "provenance": {
                        "plan": state.get("diagnostic_plan", "original_diagnostic_v1"),
                        "model": settings.GEMINI_NLP["MODEL"],
                        "thinking_level": body.get("generation_config", {}).get("thinking_level", "provider_default"),
                        "native_response_format": "response_format" in body,
                        "automatic_continuation": False,
                        "sdk_attempts": 1,
                        "timeout_seconds": options["timeout_seconds"],
                    },
                }
                atomic_json_write(state_path, state)
                label = "local JSON validation failure" if provider_succeeded else "provider failure"
                self.emit(f"Status: {label} | {state['stages'][name]}")
                self.emit("Stopping immediately; later diagnostic stages were not sent.")
                break

        snapshot = quota.snapshot()
        self.emit(f"\nDiagnostic attempts: {state['outbound_attempts']}/{options['max_outbound_attempts']}")
        self.emit(f"Daily quota ledger: {snapshot['daily_consumed']}/{settings.GEMINI_NLP['REQUESTS_PER_DAY']} consumed; {snapshot['daily_remaining']} remaining")
        self.emit(f"State: {state_path}")
