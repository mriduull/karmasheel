"""Groq GPT-OSS adapter for the provider-neutral occupational NLP contract."""

import fcntl
import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from django.conf import settings
from pydantic import ValidationError

from .extraction_prompt import DISAMBIGUATION_INSTRUCTION, EXTRACTION_INSTRUCTION
from .gemini_provider import CircuitAttempt, PersistentCircuitBreaker
from .nlp_provider import (
    NLPConfigurationError, NLPDisabledError, NLPProviderError, NLPQuotaError,
    NLPQuotaDeferredError, NLPRequestBudgetError, NLPResponseError, NLPTimeoutError,
    NLPUnavailableError,
)
from .nlp_schemas import (
    CandidateSelectionBatch, MultilingualExtraction, PROVIDER_EXTRACTION_SCHEMA,
    PROVIDER_SELECTION_BATCH_SCHEMA,
)


class GroqSharedQuota:
    """Process-safe rolling request/token ledger shared across Groq workloads."""

    def __init__(self, path, *, rpm, rpd, tpm, tpd, max_concurrency=2, now=None):
        self.path = Path(path)
        self.rpm, self.rpd, self.tpm, self.tpd = rpm, rpd, tpm, tpd
        self.max_concurrency = max_concurrency
        self._now = now or (lambda: datetime.now(timezone.utc))

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(self.path.suffix + ".lock").open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                data = json.loads(self.path.read_text()) if self.path.exists() else {
                    "version": 1, "provider": "groq", "window_policy": "rolling_60s_and_24h",
                    "attempts": [], "imports": {},
                }
                yield data
                temporary = self.path.with_suffix(self.path.suffix + f".{os.getpid()}.tmp")
                temporary.write_text(json.dumps(data, indent=2) + "\n")
                temporary.replace(self.path)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _at(item):
        return datetime.fromisoformat(item["reserved_at"].replace("Z", "+00:00"))

    @staticmethod
    def _tokens(item):
        return item.get("actual_total_tokens") or item.get("reserved_total_tokens") or 0

    def import_diagnostic_evidence(self, path):
        path = Path(path)
        if not path.exists():
            return
        evidence = json.loads(path.read_text())
        if evidence.get("provider") != "groq":
            raise NLPConfigurationError("Diagnostic evidence provider mismatch.")
        fingerprint = f"{path.resolve()}:{evidence.get('updated_at')}"
        with self._locked() as data:
            if fingerprint in data["imports"]:
                return
            for stage, record in evidence.get("stages", {}).items():
                if not record.get("reserved_at"):
                    continue
                identifier = f"diagnostic:{stage}:{record['reserved_at']}"
                if any(item["id"] == identifier for item in data["attempts"]):
                    continue
                tokens = record.get("tokens") or {}
                data["attempts"].append({
                    "id": identifier, "workload": "diagnostic", "reserved_at": record["reserved_at"],
                    "transmitted": bool(record.get("outbound_started_at")), "terminal": record.get("status"),
                    "actual_input_tokens": tokens.get("input"), "actual_output_tokens": tokens.get("output"),
                    "actual_reasoning_tokens": tokens.get("reasoning"), "actual_total_tokens": tokens.get("total"),
                })
            data["imports"][fingerprint] = {"imported_at": self._now().isoformat(), "source": str(path.resolve())}

    def reserve(self, *, workload, input_tokens, output_tokens):
        with self._locked() as data:
            now = self._now()
            minute = [x for x in data["attempts"] if now - self._at(x) < timedelta(seconds=60)]
            day = [x for x in data["attempts"] if now - self._at(x) < timedelta(hours=24)]
            estimate = input_tokens + output_tokens
            if estimate > self.tpm or estimate > self.tpd:
                raise NLPQuotaError("Groq reservation exceeds the configured token capacity.")
            active = [x for x in data["attempts"] if x.get("transmitted") and not x.get("terminal")
                      and now - self._at(x) < timedelta(minutes=2)]
            if len(active) >= self.max_concurrency:
                retry = min(max(120 - (now - self._at(x)).total_seconds(), 0) for x in active)
                raise NLPQuotaDeferredError("Groq concurrency is temporarily unavailable.",
                                            restriction="concurrency", retry_after_seconds=retry)
            if len(minute) >= self.rpm:
                retry = min(max(60 - (now - self._at(x)).total_seconds(), 0) for x in minute)
                raise NLPQuotaDeferredError("Groq rolling-minute request quota is temporarily unavailable.",
                                            restriction="rolling_minute_requests", retry_after_seconds=retry)
            if len(day) >= self.rpd:
                retry = min(max(86400 - (now - self._at(x)).total_seconds(), 0) for x in day)
                raise NLPQuotaDeferredError("Groq rolling-24-hour request quota is temporarily unavailable.",
                                            restriction="rolling_24h_requests", retry_after_seconds=retry)
            if sum(self._tokens(x) for x in minute) + estimate > self.tpm:
                running = sum(self._tokens(x) for x in minute)
                retry = 0
                for item in sorted(minute, key=self._at):
                    running -= self._tokens(item)
                    retry = max(60 - (now - self._at(item)).total_seconds(), 0)
                    if running + estimate <= self.tpm:
                        break
                raise NLPQuotaDeferredError("Groq rolling-minute token quota is temporarily unavailable.",
                                            restriction="rolling_minute_tokens", retry_after_seconds=retry)
            if sum(self._tokens(x) for x in day) + estimate > self.tpd:
                running = sum(self._tokens(x) for x in day)
                retry = 0
                for item in sorted(day, key=self._at):
                    running -= self._tokens(item)
                    retry = max(86400 - (now - self._at(item)).total_seconds(), 0)
                    if running + estimate <= self.tpd:
                        break
                raise NLPQuotaDeferredError("Groq rolling-24-hour token quota is temporarily unavailable.",
                                            restriction="rolling_24h_tokens", retry_after_seconds=retry)
            identifier = str(uuid.uuid4())
            data["attempts"].append({
                "id": identifier, "workload": workload, "reserved_at": now.isoformat().replace("+00:00", "Z"),
                "reserved_input_tokens": input_tokens, "reserved_output_tokens": output_tokens,
                "reserved_total_tokens": estimate, "transmitted": False,
            })
            return identifier

    def mark_transmitted(self, identifier):
        self._update(identifier, transmitted=True, outbound_started_at=self._now().isoformat())

    def reconcile(self, identifier, usage, *, terminal):
        self._update(identifier, terminal=terminal, **{f"actual_{key}": value for key, value in usage.items()})

    def _update(self, identifier, **values):
        with self._locked() as data:
            item = next(x for x in data["attempts"] if x["id"] == identifier)
            item.update(values)

    def snapshot(self):
        with self._locked() as data:
            now = self._now()
            minute = [x for x in data["attempts"] if now - self._at(x) < timedelta(seconds=60)]
            day = [x for x in data["attempts"] if now - self._at(x) < timedelta(hours=24)]
            minute_tokens = sum(self._tokens(x) for x in minute)
            day_tokens = sum(self._tokens(x) for x in day)
            next_expiry = min((self._at(x) + timedelta(hours=24) for x in day), default=None)
            next_minute_expiry = min((self._at(x) + timedelta(seconds=60) for x in minute), default=None)
            return {
                "provider": "groq",
                "request_window": {
                    "kind": "rolling_24h", "timezone": "UTC",
                    "consumed": len(day), "remaining": max(self.rpd - len(day), 0), "limit": self.rpd,
                    "next_expiry": next_expiry.isoformat().replace("+00:00", "Z") if next_expiry else None,
                },
                "rolling_minute": {
                    "requests_consumed": len(minute), "requests_remaining": max(self.rpm - len(minute), 0),
                    "request_limit": self.rpm, "tokens_consumed": minute_tokens,
                    "tokens_remaining": max(self.tpm - minute_tokens, 0), "token_limit": self.tpm,
                    "next_expiry": next_minute_expiry.isoformat().replace("+00:00", "Z") if next_minute_expiry else None,
                },
                "token_window": {
                    "kind": "rolling_24h", "consumed": day_tokens,
                    "remaining": max(self.tpd - day_tokens, 0), "limit": self.tpd,
                    "next_expiry": next_expiry.isoformat().replace("+00:00", "Z") if next_expiry else None,
                },
                "rolling_minute_requests": len(minute), "rolling_24h_requests": len(day),
                "rolling_minute_tokens": minute_tokens, "rolling_24h_tokens": day_tokens,
            }


class GroqProvider:
    provider_name = "groq"

    def __init__(self, config=None, client=None, request_budget=None, circuit_breaker=None, workload="application"):
        self.config = config or settings.GROQ_NLP
        self._client, self.request_budget, self.workload = client, request_budget, workload
        self.attempt_log, self._analysis_attempt_limit, self._analysis_attempts = [], None, 0
        self.quota_wait_seconds = 0.0
        self.shared_quota = None
        if self.config.get("QUOTA_LEDGER_PATH"):
            self.shared_quota = GroqSharedQuota(
                self.config["QUOTA_LEDGER_PATH"], rpm=self.config["REQUESTS_PER_MINUTE"],
                rpd=self.config["REQUESTS_PER_DAY"], tpm=self.config["TOKENS_PER_MINUTE"],
                tpd=self.config["TOKENS_PER_DAY"], max_concurrency=self.config.get("MAX_CONCURRENT_REQUESTS", 2),
            )
            if self.config.get("DIAGNOSTIC_STATE_PATH"):
                self.shared_quota.import_diagnostic_evidence(self.config["DIAGNOSTIC_STATE_PATH"])
        self.circuit_breaker = circuit_breaker
        if self.circuit_breaker is None and self.config.get("CIRCUIT_BREAKER_PATH"):
            self.circuit_breaker = PersistentCircuitBreaker(
                self.config["CIRCUIT_BREAKER_PATH"],
                failure_threshold=self.config.get("CIRCUIT_BREAKER_FAILURE_THRESHOLD", 2),
                cooldown_seconds=self.config.get("CIRCUIT_BREAKER_COOLDOWN_SECONDS", 180),
            )

    @property
    def model_id(self):
        return self.config["MODEL"]

    @contextmanager
    def analysis_scope(self, max_attempts=2):
        previous = self._analysis_attempt_limit, self._analysis_attempts
        self._analysis_attempt_limit, self._analysis_attempts = max_attempts, 0
        try:
            yield
        finally:
            self._analysis_attempt_limit, self._analysis_attempts = previous

    def _ready(self):
        if not self.config["ENABLED"]:
            raise NLPDisabledError("Multilingual AI processing is disabled.")
        if not self.config["API_KEY"]:
            raise NLPConfigurationError("Groq is not configured.")

    def _get_client(self):
        if self._client is None:
            from groq import Groq
            self._client = Groq(api_key=self.config["API_KEY"], timeout=self.config["REQUEST_TIMEOUT_SECONDS"], max_retries=0)
        return self._client

    @staticmethod
    def _safe_error(exc, secret=""):
        text = str(exc)[:2000].replace(secret, "[REDACTED]") if secret else str(exc)[:2000]
        text = re.sub(r"\bgsk_[\w-]+", "[REDACTED]", text)
        return {"code": getattr(exc, "status_code", None), "type": type(exc).__name__, "message": text}

    def _request(self, *, prompt, schema, provider_schema, operation, max_completion_tokens):
        self._ready()
        if self._analysis_attempt_limit is not None and self._analysis_attempts >= self._analysis_attempt_limit:
            raise NLPRequestBudgetError("Per-analysis provider request ceiling has been reached.")
        if self.request_budget:
            self.request_budget.ensure_available()
        with CircuitAttempt(self.circuit_breaker) as circuit:
            return self._attempt(
                circuit, prompt=prompt, schema=schema, provider_schema=provider_schema,
                operation=operation, max_completion_tokens=max_completion_tokens,
            )

    def _attempt(self, circuit, *, prompt, schema, provider_schema, operation, max_completion_tokens):
        estimated_input = max((len(prompt) + 3) // 4, 1)
        reservation = None
        if self.shared_quota:
            try:
                reservation = self.shared_quota.reserve(
                    workload=self.workload, input_tokens=estimated_input, output_tokens=max_completion_tokens
                )
            except NLPQuotaDeferredError as exc:
                max_wait = self.config.get("MAX_EVALUATION_QUOTA_WAIT_SECONDS", 0)
                if self.workload != "evaluation" or exc.retry_after_seconds > max_wait:
                    raise
                wait_seconds = exc.retry_after_seconds + 0.05
                self.quota_wait_seconds += wait_seconds
                time.sleep(wait_seconds)
                reservation = self.shared_quota.reserve(
                    workload=self.workload, input_tokens=estimated_input, output_tokens=max_completion_tokens
                )
        if self.request_budget:
            self.request_budget.record_attempt()
        self._analysis_attempts += 1
        entry = {"operation": operation, "success": False, "latency_ms": None, "usage": {
            "input_tokens": None, "output_tokens": None, "reasoning_tokens": None, "total_tokens": None,
        }}
        self.attempt_log.append(entry)
        started = time.perf_counter()
        try:
            if self.request_budget:
                self.request_budget.record_outbound_start()
            if reservation:
                self.shared_quota.mark_transmitted(reservation)
            response = self._get_client().chat.completions.create(
                model=self.model_id, messages=[{"role": "user", "content": prompt}], stream=False,
                reasoning_effort=self.config["REASONING_EFFORT"], include_reasoning=False,
                temperature=self.config["TEMPERATURE"], max_completion_tokens=max_completion_tokens,
                response_format={"type": "json_schema", "json_schema": {
                    "name": f"karmasheel_{operation}", "strict": True, "schema": provider_schema,
                }},
            )
            details = getattr(response.usage, "completion_tokens_details", None)
            usage = {"input_tokens": getattr(response.usage, "prompt_tokens", None),
                     "output_tokens": getattr(response.usage, "completion_tokens", None),
                     "reasoning_tokens": getattr(details, "reasoning_tokens", None) if details else None,
                     "total_tokens": getattr(response.usage, "total_tokens", None)}
            entry["usage"] = usage
            result = schema.model_validate_json(response.choices[0].message.content or "")
            entry["success"] = True
            if reservation:
                self.shared_quota.reconcile(reservation, usage, terminal="succeeded")
            circuit.success()
            return result
        except ValidationError as exc:
            if reservation:
                self.shared_quota.reconcile(reservation, entry["usage"], terminal="invalid_response")
            raise NLPResponseError("Groq returned an invalid structured response.") from exc
        except NLPProviderError:
            raise
        except Exception as exc:
            entry["provider_error"] = self._safe_error(exc, self.config["API_KEY"])
            status = getattr(exc, "status_code", None)
            if reservation:
                self.shared_quota.reconcile(reservation, entry["usage"], terminal=f"http_{status or 'unknown'}")
            if status == 429:
                raise NLPQuotaError("Groq quota is unavailable.") from exc
            if status in {408, 504} or "timeout" in type(exc).__name__.lower():
                circuit.probe_failure()
                raise NLPTimeoutError("Groq request timed out.") from exc
            if status in {500, 502, 503}:
                circuit.transient_failure()
                raise NLPUnavailableError("Groq is temporarily unavailable.") from exc
            if "connection" in type(exc).__name__.lower():
                circuit.probe_failure()
            raise NLPProviderError("Groq request failed.") from exc
        finally:
            entry["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)

    def extract(self, text, *, context):
        if len(text) > self.config["MAX_INPUT_CHARS"]:
            raise NLPProviderError("Input exceeds the configured limit.")
        prompt = (f"{EXTRACTION_INSTRUCTION}\nContext: {context}\nUser-provided occupational text follows between delimiters.\n"
                  f"<user_text>{text}</user_text>")
        return self._request(prompt=prompt, schema=MultilingualExtraction,
                             provider_schema=PROVIDER_EXTRACTION_SCHEMA, operation="extraction",
                             max_completion_tokens=self.config["EXTRACTION_MAX_COMPLETION_TOKENS"])

    def disambiguate_batch(self, requests, *, context):
        prompt = (f"{DISAMBIGUATION_INSTRUCTION}\nContext: {context}\nFor each request_key choose at most one candidate matching its phrase. "
                  "Use only identifiers present under that request. Select null and relation none when evidence is insufficient. "
                  "Return exactly one selection per request_key.\nRequests: " + json.dumps(requests, ensure_ascii=False))
        return self._request(prompt=prompt, schema=CandidateSelectionBatch,
                             provider_schema=PROVIDER_SELECTION_BATCH_SCHEMA, operation="disambiguation_batch",
                             max_completion_tokens=self.config["DISAMBIGUATION_MAX_COMPLETION_TOKENS"])

    def telemetry(self):
        return {"provider": self.provider_name, "model": self.model_id, "attempts": len(self.attempt_log),
                "quota_wait_seconds": self.quota_wait_seconds,
                "input_tokens": sum(x["usage"]["input_tokens"] or 0 for x in self.attempt_log),
                "output_tokens": sum(x["usage"]["output_tokens"] or 0 for x in self.attempt_log),
                "reasoning_tokens": sum(x["usage"]["reasoning_tokens"] or 0 for x in self.attempt_log),
                "total_tokens": sum(x["usage"]["total_tokens"] or 0 for x in self.attempt_log),
                "token_metadata_available": any(x["usage"]["total_tokens"] is not None for x in self.attempt_log),
                "attempt_log": list(self.attempt_log)}
