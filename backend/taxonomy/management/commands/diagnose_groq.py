"""Controlled, resumable Groq API compatibility diagnostic."""

import fcntl
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from pydantic import BaseModel, ConfigDict, ValidationError

from taxonomy.gemini_provider import EXTRACTION_INSTRUCTION
from taxonomy.management.commands.evaluate_nlp import atomic_json_write
from taxonomy.nlp_schemas import MultilingualExtraction, PROVIDER_EXTRACTION_SCHEMA


PROVIDER = "groq"
MODEL = "openai/gpt-oss-120b"
LIFETIME_CEILING = 3
DEFAULT_EVIDENCE_DIR = Path.home() / "karmasheel-evaluation"
PLUMBER_SAMPLE = (
    "Ma plumber ho, pipe fitting garna ra dhara ko leakage banauna sakchhu. "
    "Bathroom ko sanitary fitting pani garchhu."
)


class MinimalExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    occupation: str
    skills: list[str]


MINIMAL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "occupation": {"type": "string"},
        "skills": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["occupation", "skills"],
}


def utc_now():
    return datetime.now(timezone.utc)


def timestamp(value=None):
    return (value or utc_now()).isoformat().replace("+00:00", "Z")


def digest(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).hexdigest()


def redact(value, secret=""):
    text = str(value)
    if secret:
        text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"\bgsk_[A-Za-z0-9_-]+", "[REDACTED]", text)
    text = re.sub(r"(?i)(authorization|api[_ -]?key)(\s*[:=]\s*)(\S+)", r"\1\2[REDACTED]", text)
    return text[:2000]


def stage_definition(stage):
    if stage == "A":
        prompt = "In one short sentence, normalize this synthetic occupation: Ma plumber ho."
        return {
            "prompt": prompt,
            "schema": None,
            "model": None,
            "max_completion_tokens": 128,
        }
    if stage == "B":
        prompt = (
            "Extract the occupation and skills from this synthetic text: "
            "I work as a plumber and can fit pipes and repair leaking taps."
        )
        return {
            "prompt": prompt,
            "schema": MINIMAL_SCHEMA,
            "model": MinimalExtraction,
            "max_completion_tokens": 256,
        }
    prompt = (
        f"{EXTRACTION_INSTRUCTION}\nContext: worker\n"
        "User-provided occupational text follows between delimiters.\n"
        f"<user_text>{PLUMBER_SAMPLE}</user_text>"
    )
    return {
        "prompt": prompt,
        # This is the complete production provider schema, reused unchanged.
        "schema": PROVIDER_EXTRACTION_SCHEMA,
        "model": MultilingualExtraction,
        "max_completion_tokens": 2048,
    }


def semantic_result(result):
    occupations = [item.normalized_english.lower() for item in result.occupations]
    skills = [item.normalized_english.lower() for item in result.skills if not item.negated]
    checks = {
        "language": result.language in {"ne-romanized", "mixed"},
        "occupation": any("plumb" in value for value in occupations),
        "pipe_fitting": any("pipe" in value and ("fit" in value or "install" in value) for value in skills),
        "leak_repair": any("leak" in value or "faucet" in value or "tap" in value for value in skills),
        "sanitary_fitting": any("sanitary" in value for value in skills),
    }
    return {"passed": all(checks.values()), "checks": checks}


class GroqDiagnosticQuota:
    """Groq-only atomic ledger; it never reads or writes Gemini quota state."""

    timezone_name = "America/Los_Angeles"

    def __init__(self, path, *, daily_limit, rpm_limit, minimum_interval_seconds, now=utc_now):
        self.path = Path(path)
        self.daily_limit = min(daily_limit, LIFETIME_CEILING)
        self.rpm_limit = min(rpm_limit, LIFETIME_CEILING)
        self.minimum_interval_seconds = minimum_interval_seconds
        self.now = now

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        with lock_path.open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                data = json.loads(self.path.read_text()) if self.path.exists() else {
                    "version": 1, "provider": PROVIDER, "timezone": self.timezone_name, "attempts": []
                }
                yield data
                atomic_json_write(self.path, data)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def claim(self, *, stage):
        with self.locked() as data:
            now = self.now()
            zone = ZoneInfo(self.timezone_name)
            parsed = [datetime.fromisoformat(item["reserved_at"].replace("Z", "+00:00")) for item in data["attempts"]]
            daily = [value for value in parsed if value.astimezone(zone).date() == now.astimezone(zone).date()]
            recent = [value for value in parsed if (now - value).total_seconds() < 60]
            if len(daily) >= self.daily_limit:
                raise CommandError("Groq diagnostic daily request budget is exhausted.")
            if len(recent) >= self.rpm_limit:
                raise CommandError("Groq diagnostic rolling-minute request budget is exhausted.")
            if parsed and (now - parsed[-1]).total_seconds() < self.minimum_interval_seconds:
                raise CommandError("Groq diagnostic minimum request spacing has not elapsed.")
            data["attempts"].append({"stage": stage, "reserved_at": timestamp(now)})
            data["updated_at"] = timestamp(now)
            data["daily_limit"] = self.daily_limit
            data["rpm_limit"] = self.rpm_limit
            return {"daily_consumed": len(daily) + 1, "daily_limit": self.daily_limit}


class Command(BaseCommand):
    help = "Run one explicitly authorized Groq GPT-OSS 120B diagnostic request."

    def add_arguments(self, parser):
        parser.add_argument("--stage", choices=["A", "B", "C"], required=True)
        parser.add_argument("--execute-live", action="store_true")
        parser.add_argument("--authorize-diagnostic-budget", type=int)
        parser.add_argument("--state", default=str(DEFAULT_EVIDENCE_DIR / "groq-diagnostic-state.json"))
        parser.add_argument("--quota-state", default=str(DEFAULT_EVIDENCE_DIR / "groq-diagnostic-quota.json"))
        parser.add_argument("--timeout-seconds", type=float)

    def handle(self, *args, **options):
        stage = options["stage"]
        definition = stage_definition(stage)
        config = settings.GROQ_DIAGNOSTIC
        plan = {
            "provider": PROVIDER,
            "model": config["MODEL"],
            "stage": stage,
            "live": options["execute_live"],
            "prompt_hash": digest(definition["prompt"]),
            "schema_hash": digest(definition["schema"]) if definition["schema"] else None,
            "reasoning_effort": config["REASONING_EFFORT"],
            "maximum_outbound_requests": 1,
        }
        if not options["execute_live"]:
            self.stdout.write(json.dumps({**plan, "status": "offline_plan"}, indent=2))
            return
        if options["authorize_diagnostic_budget"] != LIFETIME_CEILING:
            raise CommandError("Live use requires --authorize-diagnostic-budget 3.")
        if not config["API_KEY"]:
            raise CommandError("GROQ_API_KEY is not configured.")
        if config["MODEL"] != MODEL:
            raise CommandError(f"Groq diagnostic model must be {MODEL}.")
        timeout_seconds = options["timeout_seconds"] or config["TIMEOUT_SECONDS"]
        if not 1 <= timeout_seconds <= 90:
            raise CommandError("--timeout-seconds must be between 1 and 90.")

        state_path = Path(options["state"])
        state = json.loads(state_path.read_text()) if state_path.exists() else {
            "version": 1, "provider": PROVIDER, "model": MODEL,
            "lifetime_ceiling": LIFETIME_CEILING, "request_attempts_total": 0, "stages": {},
        }
        if state.get("provider") != PROVIDER or state.get("model") != MODEL:
            raise CommandError("Existing diagnostic state belongs to a different provider or model.")
        if state["request_attempts_total"] >= LIFETIME_CEILING:
            raise CommandError("Groq diagnostic lifetime request budget is exhausted.")
        if stage in state["stages"]:
            raise CommandError("This stage already has evidence; terminal or uncertain stages are never resent automatically.")

        record = {
            **plan, "status": "running", "reserved_at": None, "outbound_started_at": None,
            "terminal_at": None, "http_status": None, "latency_ms": None,
            "tokens": None, "strict_schema_validation": None, "semantic_validation": None,
        }
        state["stages"][stage] = record
        state["updated_at"] = timestamp()
        atomic_json_write(state_path, state)

        quota = GroqDiagnosticQuota(
            options["quota_state"], daily_limit=config["DAILY_REQUEST_LIMIT"],
            rpm_limit=config["REQUESTS_PER_MINUTE"],
            minimum_interval_seconds=config["MINIMUM_ATTEMPT_INTERVAL_SECONDS"],
        )
        try:
            quota_snapshot = quota.claim(stage=stage)
        except Exception:
            state["stages"].pop(stage, None)  # No provider attempt was reserved.
            atomic_json_write(state_path, state)
            raise

        record["reserved_at"] = timestamp()
        state["request_attempts_total"] += 1
        record["request_consumption"] = {
            "lifetime": state["request_attempts_total"], "lifetime_ceiling": LIFETIME_CEILING,
            **quota_snapshot,
        }
        atomic_json_write(state_path, state)

        from groq import APIConnectionError, APITimeoutError, APIStatusError, Groq

        kwargs = {
            "model": MODEL,
            "messages": [{"role": "user", "content": definition["prompt"]}],
            "stream": False,
            "reasoning_effort": config["REASONING_EFFORT"],
            "include_reasoning": False,
            "temperature": 0.6,
            "max_completion_tokens": definition["max_completion_tokens"],
        }
        if definition["schema"]:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": f"karmasheel_groq_stage_{stage.lower()}",
                    "strict": True,
                    "schema": definition["schema"],
                },
            }
        started = time.monotonic()
        record["outbound_started_at"] = timestamp()
        atomic_json_write(state_path, state)
        try:
            client = Groq(api_key=config["API_KEY"], timeout=timeout_seconds, max_retries=0)
            response = client.chat.completions.create(**kwargs)
            record["latency_ms"] = round((time.monotonic() - started) * 1000, 2)
            record["http_status"] = 200
            content = response.choices[0].message.content or ""
            record["response"] = content
            usage = response.usage
            details = getattr(usage, "completion_tokens_details", None)
            record["tokens"] = {
                "input": getattr(usage, "prompt_tokens", None),
                "output": getattr(usage, "completion_tokens", None),
                "total": getattr(usage, "total_tokens", None),
                "reasoning": getattr(details, "reasoning_tokens", None) if details else None,
            }
            if definition["model"]:
                parsed = definition["model"].model_validate_json(content)
                record["strict_schema_validation"] = True
                if stage == "C":
                    record["semantic_validation"] = semantic_result(parsed)
                    record["status"] = "succeeded" if record["semantic_validation"]["passed"] else "failed_semantics"
                else:
                    record["semantic_validation"] = {"passed": True}
                    record["status"] = "succeeded"
            else:
                record["strict_schema_validation"] = None
                record["semantic_validation"] = None
                record["status"] = "succeeded" if content.strip() else "failed_validation"
        except ValidationError as exc:
            record["latency_ms"] = round((time.monotonic() - started) * 1000, 2)
            record["status"] = "failed_validation"
            record["strict_schema_validation"] = False
            record["error"] = redact(exc, config["API_KEY"])
        except (APITimeoutError, APIConnectionError, APIStatusError) as exc:
            record["latency_ms"] = round((time.monotonic() - started) * 1000, 2)
            record["http_status"] = getattr(exc, "status_code", None)
            record["status"] = "provider_error"
            record["error_type"] = type(exc).__name__
            record["error"] = redact(exc, config["API_KEY"])
        except Exception as exc:
            record["latency_ms"] = round((time.monotonic() - started) * 1000, 2)
            record["status"] = "unexpected_error"
            record["error_type"] = type(exc).__name__
            record["error"] = redact(exc, config["API_KEY"])
        finally:
            record["terminal_at"] = timestamp()
            state["updated_at"] = record["terminal_at"]
            atomic_json_write(state_path, state)
        self.stdout.write(json.dumps(record, ensure_ascii=False, indent=2))
