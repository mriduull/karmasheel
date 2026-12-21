import io
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from groq import APIStatusError, APITimeoutError

from taxonomy.gemini_provider import CircuitTicket
from taxonomy.groq_provider import GroqProvider, GroqSharedQuota
from taxonomy.management.commands.evaluate_nlp import build_report, evaluation_config_hash, file_sha256
from taxonomy.nlp_provider import NLPQuotaDeferredError, NLPQuotaError, NLPTimeoutError, NLPUnavailableError
from taxonomy.nlp_services import analyze_occupational_text, get_nlp_provider
from taxonomy.models import Category, SkillTag, Subcategory


CONFIG = {
    "ENABLED": True, "API_KEY": "gsk_test_only", "MODEL": "openai/gpt-oss-120b",
    "REASONING_EFFORT": "low", "TEMPERATURE": 0.6, "REQUEST_TIMEOUT_SECONDS": 30,
    "MAX_RETRIES": 0, "MAX_INPUT_CHARS": 5000,
    "EXTRACTION_MAX_COMPLETION_TOKENS": 2048,
    "DISAMBIGUATION_MAX_COMPLETION_TOKENS": 1024,
    "REQUESTS_PER_MINUTE": 6, "REQUESTS_PER_DAY": 80,
    "TOKENS_PER_MINUTE": 6000, "TOKENS_PER_DAY": 150000,
    "QUOTA_LEDGER_PATH": "", "DIAGNOSTIC_STATE_PATH": "", "CIRCUIT_BREAKER_PATH": "",
}


def response(payload, *, input_tokens=20, output_tokens=10, reasoning_tokens=3):
    usage = SimpleNamespace(
        prompt_tokens=input_tokens, completion_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning_tokens),
    )
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))], usage=usage)


class GroqProviderTests(SimpleTestCase):
    def fake_client(self, result):
        client = Mock()
        if isinstance(result, Exception):
            client.chat.completions.create.side_effect = result
        else:
            client.chat.completions.create.return_value = result
        return client

    @override_settings(NLP_PROVIDER="groq", GROQ_NLP=CONFIG)
    def test_explicit_provider_selection_has_no_fallback(self):
        with patch("taxonomy.gemini_provider.GeminiProvider._get_client") as gemini:
            provider = get_nlp_provider()
        self.assertIsInstance(provider, GroqProvider)
        gemini.assert_not_called()

    def test_strict_extraction_serialization_and_usage(self):
        payload = {"language": "en", "occupations": [], "skills": [], "experience": [],
                   "qualifications": [], "unresolved_terms": []}
        client = self.fake_client(response(payload))
        provider = GroqProvider(config=CONFIG, client=client)
        result = provider.extract("Synthetic occupational text", context="worker")
        self.assertEqual(result.language, "en")
        request = client.chat.completions.create.call_args.kwargs
        self.assertTrue(request["response_format"]["json_schema"]["strict"])
        self.assertEqual(request["reasoning_effort"], "low")
        self.assertFalse(request["stream"])
        self.assertEqual(provider.telemetry()["reasoning_tokens"], 3)

    def test_bundled_disambiguation_uses_unique_request_keys(self):
        payload = {"selections": [
            {"request_key": "skill-0", "selected_identifier": "allowed:1",
             "relation": "equivalent", "rationale": "exact"},
            {"request_key": "occupation-0", "selected_identifier": None,
             "relation": "none", "rationale": "unclear"},
        ]}
        provider = GroqProvider(config=CONFIG, client=self.fake_client(response(payload)))
        result = provider.disambiguate_batch([
            {"request_key": "skill-0", "phrase": "wiring", "candidates": [{"identifier": "allowed:1"}]},
            {"request_key": "occupation-0", "phrase": "worker", "candidates": [{"identifier": "allowed:2"}]},
        ], context="worker")
        self.assertEqual([item.request_key for item in result.selections], ["skill-0", "occupation-0"])

    def test_http_503_opens_circuit_and_does_not_call_gemini(self):
        raw = httpx.Response(503, request=httpx.Request("POST", "https://api.groq.com"))
        error = APIStatusError("unavailable", response=raw, body={})
        breaker = Mock()
        breaker.acquire.return_value = CircuitTicket("closed")
        provider = GroqProvider(config=CONFIG, client=self.fake_client(error), circuit_breaker=breaker)
        with patch("taxonomy.gemini_provider.GeminiProvider._get_client") as gemini:
            with self.assertRaises(NLPUnavailableError):
                provider.extract("synthetic", context="worker")
        breaker.transient_failure.assert_called_once()
        gemini.assert_not_called()

    def test_http_429_and_timeout_have_distinct_unavailable_states(self):
        raw = httpx.Response(429, request=httpx.Request("POST", "https://api.groq.com"))
        quota_error = APIStatusError("limited", response=raw, body={})
        with self.assertRaises(NLPQuotaError):
            GroqProvider(config=CONFIG, client=self.fake_client(quota_error)).extract("synthetic", context="worker")
        timeout = APITimeoutError(httpx.Request("POST", "https://api.groq.com"))
        with self.assertRaises(NLPTimeoutError):
            GroqProvider(config=CONFIG, client=self.fake_client(timeout)).extract("synthetic", context="worker")

    def test_diagnostic_import_is_idempotent_and_token_quota_is_reserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "diagnostic.json"
            evidence.write_text(json.dumps({
                "provider": "groq", "updated_at": "one", "stages": {
                    "A": {"reserved_at": "2026-12-18T00:00:00Z", "outbound_started_at": "x",
                          "status": "succeeded", "tokens": {"input": 10, "output": 5, "reasoning": 2, "total": 15}}
                }}))
            ledger = GroqSharedQuota(root / "quota.json", rpm=6, rpd=80, tpm=100, tpd=1000,
                                     now=lambda: datetime(2026, 12, 18, 0, 0, 20, tzinfo=timezone.utc))
            ledger.import_diagnostic_evidence(evidence)
            ledger.import_diagnostic_evidence(evidence)
            self.assertEqual(len(json.loads((root / "quota.json").read_text())["attempts"]), 1)
            ledger.reserve(workload="evaluation", input_tokens=20, output_tokens=30)
            with self.assertRaises(NLPQuotaError):
                ledger.reserve(workload="evaluation", input_tokens=20, output_tokens=30)

    def test_temporary_token_deferral_reserves_nothing_and_makes_no_request(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "quota.json"
            now = datetime(2026, 12, 18, 1, 0, tzinfo=timezone.utc)
            path.write_text(json.dumps({"version": 1, "provider": "groq", "window_policy": "rolling",
                                        "imports": {}, "attempts": [{
                                            "id": "old", "workload": "evaluation",
                                            "reserved_at": "2026-12-18T00:59:30Z", "transmitted": True,
                                            "terminal": "succeeded", "actual_total_tokens": 3905}]}))
            ledger = GroqSharedQuota(path, rpm=6, rpd=80, tpm=6000, tpd=150000, now=lambda: now)
            with self.assertRaises(NLPQuotaDeferredError) as caught:
                ledger.reserve(workload="evaluation", input_tokens=177, output_tokens=2048)
            self.assertEqual(caught.exception.restriction, "rolling_minute_tokens")
            self.assertEqual(len(json.loads(path.read_text())["attempts"]), 1)

    def test_evaluation_waits_once_for_temporary_quota_but_application_does_not(self):
        payload = {"language": "en", "occupations": [], "skills": [], "experience": [],
                   "qualifications": [], "unresolved_terms": []}
        quota = Mock()
        quota.reserve.side_effect = [
            NLPQuotaDeferredError("wait", restriction="rolling_minute_tokens", retry_after_seconds=2),
            "reservation",
        ]
        provider = GroqProvider(config={**CONFIG, "MAX_EVALUATION_QUOTA_WAIT_SECONDS": 5},
                                client=self.fake_client(response(payload)), workload="evaluation")
        provider.shared_quota = quota
        with patch("taxonomy.groq_provider.time.sleep") as sleep:
            provider.extract("synthetic", context="worker")
        sleep.assert_called_once_with(2.05)
        quota.mark_transmitted.assert_called_once_with("reservation")
        self.assertEqual(provider.telemetry()["attempts"], 1)

        application_quota = Mock()
        application_quota.reserve.side_effect = NLPQuotaDeferredError(
            "wait", restriction="rolling_minute_tokens", retry_after_seconds=2
        )
        client = self.fake_client(response(payload))
        application = GroqProvider(config={**CONFIG, "MAX_EVALUATION_QUOTA_WAIT_SECONDS": 5},
                                   client=client, workload="application")
        application.shared_quota = application_quota
        with self.assertRaises(NLPQuotaDeferredError):
            application.extract("synthetic", context="worker")
        client.chat.completions.create.assert_not_called()

    def test_provider_specific_provenance_hashes_and_quality_observations(self):
        gemini_hash = evaluation_config_hash("gemini-4-hydrogen", provider_name="gemini")
        groq_hash = evaluation_config_hash("openai/gpt-oss-120b", provider_name="groq", temperature=0.6)
        self.assertNotEqual(gemini_hash, groq_hash)
        samples = [{"id": "one", "input": "Ma plumber ho.", "language": "ne-romanized",
                    "expected": {"occupations": ["plumber"], "skills": []}}]
        prediction = {"extracted_occupations": [{"phrase": "plumber", "normalized_english": "plumber", "explicit": True}],
                      "extracted_skills": [], "experience": [{"phrase": "plumber", "years": None, "explicit": True}],
                      "qualifications": [], "local_skill_suggestions": [], "esco_skill_suggestions": []}
        report = build_report(samples, {"one": {"status": "completed", "prediction": prediction,
                                                  "latency_ms": 1, "telemetry": {}}}, mode="offline")
        self.assertEqual(report["unsupported_experience_rate"], 1.0)
        self.assertEqual(report["original_phrase_fidelity"], 1.0)

    def test_metric_denominators_exclude_untested_negation_and_separate_coverage(self):
        samples = [{"id": "positive", "input": "I install house wiring", "language": "en",
                    "expected": {"skills": ["house wiring"], "occupations": [], "negated_skills": []}},
                   {"id": "negative", "input": "I do not know house wiring", "language": "en",
                    "expected": {"skills": [], "occupations": [], "negated_skills": ["house wiring"]}}]
        prediction = {"extracted_skills": [{"phrase": "house wiring", "normalized_english": "install house wiring",
                                             "requirement": "claimed", "evidence": "explicit", "negated": False}],
                      "extracted_occupations": [], "local_skill_suggestions": [{"name": "house wiring"}],
                      "esco_skill_suggestions": [], "occupation_suggestions": [], "experience": [], "qualifications": []}
        records = {"positive": {"status": "completed", "prediction": prediction, "latency_ms": 1, "telemetry": {}},
                   "negative": {"status": "error", "error": "quota_exhausted", "latency_ms": 1,
                                "telemetry": {"attempts": 0}}}
        report = build_report(samples, records, mode="live")
        self.assertIsNone(report["negation_accuracy"])
        self.assertEqual(report["metric_counts"]["negation_accuracy"]["denominator"], 0)
        self.assertEqual(report["successful_response_json_validity"], 1.0)
        self.assertEqual(report["overall_valid_output_coverage"], 0.5)
        self.assertEqual(report["internal_quota_deferral_count"], 1)
        self.assertEqual(report["provider_failure_count"], 0)

    @override_settings(NLP_PROVIDER="groq", GROQ_NLP=CONFIG)
    def test_offline_state_report_is_aggregate_and_does_not_rewrite_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); dataset = root / "dataset.json"; state_path = root / "state.json"; report_path = root / "report.json"
            samples = [{"id": f"{prefix}-01", "language": "en", "context": "worker", "input": prefix,
                        "expected": {"skills": [], "occupations": [], "negated_skills": []}}
                       for prefix in ("en", "ne", "rn", "mx", "an")]
            dataset.write_text(json.dumps(samples))
            records = {}
            for sample in samples:
                records[sample["id"]] = {"status": "completed", "latency_ms": 1,
                    "telemetry": {"attempts": 1, "input_tokens": 1, "output_tokens": 1,
                                  "reasoning_tokens": 0, "total_tokens": 2, "token_metadata_available": True},
                    "prediction": {"extracted_skills": [], "extracted_occupations": [],
                                   "local_skill_suggestions": [], "esco_skill_suggestions": [],
                                   "occupation_suggestions": [], "experience": [], "qualifications": []},
                    "provenance": {"provider": "groq", "marker": sample["id"]}}
            records["an-01"]["history"] = [{"status": "error", "error": "quota_exhausted",
                                                "telemetry": {"attempts": 0}}]
            config_hash = evaluation_config_hash(CONFIG["MODEL"], thinking_level="low", max_retries=0,
                                                 provider_name="groq", temperature=0.6)
            state = {"version": 2, "provider": "groq", "dataset": str(dataset.resolve()),
                     "dataset_hash": file_sha256(dataset), "model_id": CONFIG["MODEL"],
                     "evaluation_config_hash": config_hash, "lifetime_request_ceiling": 10,
                     "request_attempts_total": 9, "records": records}
            state_path.write_text(json.dumps(state, indent=2))
            original = state_path.read_bytes()
            with patch("taxonomy.management.commands.evaluate_nlp.GroqProvider") as provider:
                call_command("evaluate_nlp", provider="groq", report_from_state=True,
                             representative=True, dataset=str(dataset), state=str(state_path),
                             request_budget=10, output=str(report_path), stdout=io.StringIO())
            provider.assert_not_called()
            self.assertEqual(state_path.read_bytes(), original)
            report = json.loads(report_path.read_text())
            self.assertEqual(report["completed_samples"], 5)
            self.assertEqual(report["provider_requests"], 9)
            self.assertEqual(report["historical_internal_quota_deferral_count"], 1)

    @override_settings(NLP_PROVIDER="groq", GROQ_NLP=CONFIG)
    def test_reuse_state_imports_attempts_once_preserves_provenance_and_skips_completed(self):
        class FakeLiveGroq:
            calls = 0
            def __init__(self, *, request_budget, **kwargs):
                self.request_budget, self.logs, self.shared_quota = request_budget, [], None
            def telemetry(self):
                return {"attempts": len(self.logs), "attempt_log": self.logs}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); dataset = root / "dataset.json"; source = root / "smoke.json"; target = root / "full.json"
            samples = [{"id": "en-01", "language": "en", "context": "worker", "input": "done",
                        "expected": {"skills": [], "occupations": []}},
                       {"id": "en-02", "language": "en", "context": "worker", "input": "pending",
                        "expected": {"skills": [], "occupations": []}}]
            dataset.write_text(json.dumps(samples))
            config_hash = evaluation_config_hash(CONFIG["MODEL"], thinking_level="low", max_retries=0,
                                                 provider_name="groq", temperature=0.6)
            source.write_text(json.dumps({"version": 2, "provider": "groq", "dataset": str(dataset.resolve()),
                "dataset_hash": file_sha256(dataset), "model_id": CONFIG["MODEL"],
                "evaluation_config_hash": config_hash, "lifetime_request_ceiling": 10,
                "request_attempts_total": 9, "records": {"en-01": {"status": "completed", "latency_ms": 1,
                    "telemetry": {"attempts": 1}, "prediction": {"extracted_skills": [], "extracted_occupations": [],
                    "local_skill_suggestions": [], "esco_skill_suggestions": []},
                    "provenance": {"provider": "groq", "original_marker": "preserved"}}}}))

            def complete(_text, *, provider, **_kwargs):
                FakeLiveGroq.calls += 1; provider.request_budget.record_attempt()
                provider.logs.append({"operation": "extraction", "success": True, "latency_ms": 1,
                                      "usage": {"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0, "total_tokens": 2}})
                return {"provider_error": None, "extracted_skills": [], "extracted_occupations": [],
                        "local_skill_suggestions": [], "esco_skill_suggestions": [], "experience": [],
                        "qualifications": [], "negated_skills": [], "unresolved_terms": []}
            with patch("taxonomy.management.commands.evaluate_nlp.GroqProvider", FakeLiveGroq), patch(
                "taxonomy.management.commands.evaluate_nlp.analyze_occupational_text", complete):
                kwargs = dict(provider="groq", live=True, dataset=str(dataset), state=str(target),
                              quota_state=str(root / "shared.json"), reuse_state=[str(source)], request_budget=100,
                              run_request_budget=91, minimum_attempt_interval=0, stdout=io.StringIO())
                call_command("evaluate_nlp", **kwargs)
                call_command("evaluate_nlp", **kwargs)
            target_state = json.loads(target.read_text())
            self.assertEqual(FakeLiveGroq.calls, 1)
            self.assertEqual(target_state["request_attempts_total"], 10)
            self.assertEqual(len(target_state["reuse_imports"]), 1)
            self.assertEqual(target_state["records"]["en-01"]["provenance"]["original_marker"], "preserved")

    @override_settings(NLP_PROVIDER="groq", GROQ_NLP=CONFIG)
    def test_five_sample_verbose_evaluation_reports_groq_quota_and_resumes(self):
        snapshot = {
            "provider": "groq",
            "request_window": {"kind": "rolling_24h", "timezone": "UTC", "consumed": 8, "remaining": 72, "limit": 80},
            "rolling_minute": {"requests_consumed": 2, "requests_remaining": 4, "request_limit": 6,
                               "tokens_consumed": 1534, "tokens_remaining": 4466, "token_limit": 6000},
        }

        class FakeLiveGroq:
            calls = 0

            def __init__(self, *, request_budget, **kwargs):
                self.request_budget, self.logs = request_budget, []
                self.shared_quota = SimpleNamespace(snapshot=lambda: snapshot)

            def telemetry(self):
                return {"attempts": len(self.logs), "attempt_log": self.logs}

        def fake_analyze(_text, *, provider, **_kwargs):
            FakeLiveGroq.calls += 1
            provider.request_budget.record_attempt()
            provider.logs.append({"operation": "extraction", "success": True, "latency_ms": 1,
                                  "usage": {"input_tokens": 3, "output_tokens": 2,
                                            "reasoning_tokens": 1, "total_tokens": 5}})
            return {"provider_error": None, "extracted_skills": [], "extracted_occupations": [],
                    "local_skill_suggestions": [], "esco_skill_suggestions": [],
                    "experience": [], "qualifications": [], "negated_skills": [], "unresolved_terms": []}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "dataset.json"
            state = root / "groq-state.json"
            report = root / "report.json"
            samples = [{"id": f"{prefix}-01", "language": "en", "context": "worker",
                        "input": f"synthetic {prefix}", "expected": {"skills": [], "occupations": []}}
                       for prefix in ("en", "ne", "rn", "mx", "an")]
            dataset.write_text(json.dumps(samples))
            with patch("taxonomy.management.commands.evaluate_nlp.GroqProvider", FakeLiveGroq), patch(
                "taxonomy.management.commands.evaluate_nlp.analyze_occupational_text", fake_analyze
            ):
                progress = io.StringIO()
                call_command("evaluate_nlp", provider="groq", live=True, dataset=str(dataset),
                             state=str(state), quota_state=str(root / "groq-quota.json"),
                             output=str(report), representative=True, verbose_progress=True,
                             request_budget=10, run_request_budget=10, minimum_attempt_interval=0,
                             stdout=progress)
                self.assertIn("rolling_24h requests: 8/80", progress.getvalue())
                self.assertNotIn("Daily:", progress.getvalue())
                self.assertEqual(json.loads(report.read_text())["completed_samples"], 5)
                self.assertEqual(FakeLiveGroq.calls, 5)
                FakeLiveGroq.calls = 0
                call_command("evaluate_nlp", provider="groq", live=True, dataset=str(dataset),
                             state=str(state), quota_state=str(root / "groq-quota.json"),
                             output=str(report), representative=True, request_budget=10,
                             run_request_budget=10, minimum_attempt_interval=0, stdout=io.StringIO())
                self.assertEqual(FakeLiveGroq.calls, 0)
            persisted = json.loads(state.read_text())
        self.assertEqual(persisted["provider"], "groq")
        self.assertEqual(len(persisted["records"]), 5)
        self.assertTrue(all(record["provenance"]["provider"] == "groq" for record in persisted["records"].values()))

    @override_settings(NLP_PROVIDER="groq", GROQ_NLP=CONFIG)
    def test_interrupted_evaluation_persists_completed_samples_and_resumes_without_duplicates(self):
        class FakeLiveGroq:
            def __init__(self, *, request_budget, **kwargs):
                self.request_budget, self.logs, self.shared_quota = request_budget, [], None
            def telemetry(self):
                return {"attempts": len(self.logs), "attempt_log": self.logs}

        completed_calls = []
        def result(provider, text):
            provider.request_budget.record_attempt()
            provider.logs.append({"operation": "extraction", "success": True, "latency_ms": 1,
                                  "usage": {"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0, "total_tokens": 2}})
            completed_calls.append(text)
            return {"provider_error": None, "extracted_skills": [], "extracted_occupations": [],
                    "local_skill_suggestions": [], "esco_skill_suggestions": [], "experience": [],
                    "qualifications": [], "negated_skills": [], "unresolved_terms": []}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); dataset = root / "dataset.json"; state = root / "state.json"
            samples = [{"id": f"{prefix}-01", "language": "en", "context": "worker", "input": prefix,
                        "expected": {"skills": [], "occupations": []}} for prefix in ("en", "ne", "rn", "mx", "an")]
            dataset.write_text(json.dumps(samples))
            calls = {"count": 0}
            def interrupted(text, *, provider, **_kwargs):
                calls["count"] += 1
                if calls["count"] == 3:
                    raise KeyboardInterrupt
                return result(provider, text)
            with patch("taxonomy.management.commands.evaluate_nlp.GroqProvider", FakeLiveGroq), patch(
                "taxonomy.management.commands.evaluate_nlp.analyze_occupational_text", interrupted):
                call_command("evaluate_nlp", provider="groq", live=True, representative=True,
                             dataset=str(dataset), state=str(state), quota_state=str(root / "quota.json"),
                             request_budget=10, run_request_budget=10, minimum_attempt_interval=0, stdout=io.StringIO())
            self.assertEqual(set(json.loads(state.read_text())["records"]), {"en-01", "ne-01"})
            with patch("taxonomy.management.commands.evaluate_nlp.GroqProvider", FakeLiveGroq), patch(
                "taxonomy.management.commands.evaluate_nlp.analyze_occupational_text",
                side_effect=lambda text, provider, **kwargs: result(provider, text)):
                call_command("evaluate_nlp", provider="groq", live=True, representative=True,
                             dataset=str(dataset), state=str(state), quota_state=str(root / "quota.json"),
                             request_budget=10, run_request_budget=10, minimum_attempt_interval=0, stdout=io.StringIO())
            self.assertEqual(completed_calls.count("en"), 1)
            self.assertEqual(completed_calls.count("ne"), 1)
            self.assertEqual(len(json.loads(state.read_text())["records"]), 5)

    @override_settings(NLP_PROVIDER="groq", GROQ_NLP=CONFIG)
    def test_pre_reservation_quota_deferral_consumes_no_attempt_and_is_resumable(self):
        class FakeLiveGroq:
            def __init__(self, *, request_budget, **kwargs):
                self.request_budget, self.logs, self.shared_quota = request_budget, [], None
            def telemetry(self):
                return {"attempts": len(self.logs), "attempt_log": self.logs}

        deferred = {"provider_error": "quota_deferred", "extracted_skills": [],
                    "extracted_occupations": [], "local_skill_suggestions": [],
                    "esco_skill_suggestions": [], "experience": [], "qualifications": [],
                    "negated_skills": [], "unresolved_terms": []}
        successful = {**deferred, "provider_error": None}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); dataset = root / "dataset.json"; state = root / "state.json"
            dataset.write_text(json.dumps([{"id": "an-01", "language": "en", "context": "worker",
                                            "input": "I do not know house wiring.",
                                            "expected": {"skills": [], "occupations": [],
                                                         "negated_skills": ["house wiring"]}}]))
            with patch("taxonomy.management.commands.evaluate_nlp.GroqProvider", FakeLiveGroq), patch(
                "taxonomy.management.commands.evaluate_nlp.analyze_occupational_text", return_value=deferred):
                call_command("evaluate_nlp", provider="groq", live=True, sample_ids=["an-01"],
                             dataset=str(dataset), state=str(state), quota_state=str(root / "quota.json"),
                             request_budget=2, run_request_budget=2, minimum_attempt_interval=0,
                             stdout=io.StringIO())
            first = json.loads(state.read_text())
            self.assertEqual(first["request_attempts_total"], 0)
            self.assertEqual(first["records"]["an-01"]["status"], "deferred")

            def complete(_text, *, provider, **_kwargs):
                provider.request_budget.record_attempt()
                provider.logs.append({"operation": "extraction", "success": True, "latency_ms": 1,
                                      "usage": {"input_tokens": 1, "output_tokens": 1,
                                                "reasoning_tokens": 0, "total_tokens": 2}})
                return successful
            with patch("taxonomy.management.commands.evaluate_nlp.GroqProvider", FakeLiveGroq), patch(
                "taxonomy.management.commands.evaluate_nlp.analyze_occupational_text", complete):
                call_command("evaluate_nlp", provider="groq", live=True, sample_ids=["an-01"],
                             dataset=str(dataset), state=str(state), quota_state=str(root / "quota.json"),
                             request_budget=2, run_request_budget=2, minimum_attempt_interval=0,
                             stdout=io.StringIO())
            resumed = json.loads(state.read_text())
            self.assertEqual(resumed["request_attempts_total"], 1)
            self.assertEqual(resumed["records"]["an-01"]["status"], "completed")
            self.assertEqual(resumed["records"]["an-01"]["history"][0]["status"], "deferred")


class NegationSafeFallbackTests(TestCase):
    def setUp(self):
        category = Category.objects.create(name="Safety test")
        subcategory = Subcategory.objects.create(category=category, name="Trades")
        self.wiring = SkillTag.objects.create(subcategory=subcategory, name="House Wiring")
        self.welding = SkillTag.objects.create(subcategory=subcategory, name="Welding")

    class DeferredProvider:
        provider_name = "groq"
        model_id = "openai/gpt-oss-120b"
        def extract(self, *_args, **_kwargs):
            raise NLPQuotaDeferredError("temporary", restriction="rolling_minute_tokens", retry_after_seconds=1)

    def test_negated_fallback_never_becomes_positive_across_supported_inputs(self):
        inputs = [
            "I do not know house wiring.",
            "मलाई house wiring आउँदैन।",
            "Ma house wiring garna aaudaina.",
            "house wiring गर्न आउँदैन।",
        ]
        for text in inputs:
            with self.subTest(text=text):
                result = analyze_occupational_text(text, provider=self.DeferredProvider())
                self.assertEqual(result["local_skill_suggestions"], [])
                self.assertIn("House Wiring", result["unresolved_terms"])
                self.assertEqual(result["provider_error"], "quota_deferred")

    def test_employer_non_required_and_ambiguous_claims_are_manual_only(self):
        for text in ("Welding is not required.", "Maybe house wiring."):
            with self.subTest(text=text):
                result = analyze_occupational_text(text, context="job", provider=self.DeferredProvider())
                self.assertEqual(result["local_skill_suggestions"], [])
                self.assertTrue(result["unresolved_terms"])
