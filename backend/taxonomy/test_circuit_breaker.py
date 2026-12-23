"""Half-open probe lifecycle for both providers. Every client is a mock."""

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from django.core.cache import cache
from django.test import SimpleTestCase
from groq import APIConnectionError, APIStatusError, APITimeoutError

from taxonomy.gemini_provider import (
    CircuitAttempt, GeminiProvider, GeminiRequestBudget, GeminiUnavailableError, PersistentCircuitBreaker,
)
from taxonomy.groq_provider import GroqProvider
from taxonomy.nlp_provider import (
    NLPProviderError, NLPQuotaDeferredError, NLPQuotaError, NLPRequestBudgetError, NLPResponseError,
    NLPTimeoutError, NLPUnavailableError,
)
from taxonomy.nlp_schemas import MultilingualExtraction
from taxonomy.test_groq_provider import CONFIG as GROQ_CONFIG
from taxonomy.test_nlp import ENABLED_CONFIG

VALID = MultilingualExtraction(language="en").model_dump_json()
REQUEST = httpx.Request("POST", "https://provider.invalid")


def http_error(status):
    return APIStatusError("failed", response=httpx.Response(status, request=REQUEST), body={})


class ProbeLifecycleMixin:
    """Each test starts with an open circuit whose cooldown has elapsed."""

    def setUp(self):
        cache.clear()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.clock = [1000.0]
        self.breaker = self.new_breaker()
        self.breaker.transient_failure()
        self.breaker.transient_failure()
        self.clock[0] += 181

    def new_breaker(self):
        return PersistentCircuitBreaker(self.root / "breaker.json", now=lambda: self.clock[0])

    def state(self):
        return json.loads((self.root / "breaker.json").read_text())

    def extract(self, result=VALID, **kwargs):
        provider = self.provider(result, **kwargs)
        return provider.extract("synthetic", context="worker")

    def assert_cancelled_then_recovers(self):
        """No provider evidence recorded, and the next request simply works."""
        state = self.state()
        self.assertEqual(
            (state["state"], state["half_open_probe_in_flight"], state["consecutive_transient_failures"],
             state["opened_at"], state.get("last_success_at")),
            ("open", False, 2, 1000.0, None),
        )
        self.assertEqual(self.extract().language, "en")
        self.assertEqual(self.state()["state"], "closed")

    def assert_reopened_then_recovers(self):
        state = self.state()
        self.assertEqual((state["state"], state["half_open_probe_in_flight"], state["opened_at"]),
                         ("open", False, self.clock[0]))
        with self.assertRaises(NLPUnavailableError):
            self.extract()
        self.clock[0] += 181
        self.assertEqual(self.extract().language, "en")
        self.assertEqual(self.state()["state"], "closed")

    def test_successful_probe_closes_the_circuit(self):
        self.extract()
        self.assertEqual((self.state()["state"], self.state()["consecutive_transient_failures"]), ("closed", 0))

    def test_remote_quota_rejection_cancels_the_probe(self):
        with self.assertRaises(NLPQuotaError):
            self.extract(http_error(429))
        self.assert_cancelled_then_recovers()

    def test_invalid_response_cancels_the_probe(self):
        with self.assertRaises(NLPResponseError):
            self.extract("not json")
        self.assert_cancelled_then_recovers()

    def test_non_transient_rejection_cancels_the_probe(self):
        with self.assertRaises(NLPProviderError):
            self.extract(http_error(400))
        self.assert_cancelled_then_recovers()

    def test_timeout_connection_failure_and_503_reopen_the_circuit(self):
        for error in (APITimeoutError(REQUEST), APIConnectionError(request=REQUEST), http_error(503)):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(NLPProviderError):
                    self.extract(error)
                self.assert_reopened_then_recovers()
                self.breaker.transient_failure()
                self.breaker.transient_failure()
                self.clock[0] += 181

    def test_client_configuration_failure_cancels_the_probe(self):
        provider = self.provider(VALID)
        with patch.object(provider, "_get_client", side_effect=RuntimeError("bad configuration")):
            with self.assertRaises(NLPProviderError):
                provider.extract("synthetic", context="worker")
        self.assert_cancelled_then_recovers()

    def test_interruption_cancels_the_probe(self):
        with self.assertRaises(KeyboardInterrupt):
            self.extract(KeyboardInterrupt())
        self.assert_cancelled_then_recovers()

    def test_budget_rejection_and_reservation_failure_cancel_the_probe(self):
        for error in (NLPRequestBudgetError("spent"), OSError("disk full")):
            budget = Mock(spec=GeminiRequestBudget)
            budget.record_attempt.side_effect = error
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)):
                    self.extract(request_budget=budget)
                budget.record_outbound_start.assert_not_called()
                self.assertEqual((self.state()["state"], self.state()["half_open_probe_in_flight"]), ("open", False))
        self.assert_cancelled_then_recovers()

    def test_timeout_in_a_closed_circuit_is_not_counted(self):
        self.extract()
        with self.assertRaises(NLPTimeoutError):
            self.extract(APITimeoutError(REQUEST))
        self.assertEqual((self.state()["state"], self.state()["consecutive_transient_failures"]), ("closed", 0))


class GeminiProbeTests(ProbeLifecycleMixin, SimpleTestCase):
    def provider(self, result, *, request_budget=None, **config):
        interactions = Mock()
        if isinstance(result, BaseException):
            interactions.create.side_effect = result
        else:
            interactions.create.return_value = SimpleNamespace(output_text=result, usage=None)
        self.create = interactions.create
        return GeminiProvider(
            config={**ENABLED_CONFIG, "MAX_RETRIES": 0, **config}, client=SimpleNamespace(interactions=interactions),
            request_budget=request_budget, circuit_breaker=self.new_breaker(),
        )

    def test_local_quota_rejection_cancels_the_probe_without_a_request(self):
        with self.assertRaises(NLPQuotaError):
            self.extract(QUOTA_LEDGER_PATH=str(self.root / "quota.json"), REQUESTS_PER_DAY=0)
        self.create.assert_not_called()
        self.assert_cancelled_then_recovers()

    def test_failed_probe_is_not_retried_past_the_open_circuit(self):
        with patch("taxonomy.gemini_provider.time.sleep"), self.assertRaises(NLPUnavailableError):
            self.extract(http_error(503), MAX_RETRIES=2)
        self.assertEqual(self.create.call_count, 1)


class GroqProbeTests(ProbeLifecycleMixin, SimpleTestCase):
    def provider(self, result, *, request_budget=None, workload="application", **config):
        client = Mock()
        if isinstance(result, BaseException):
            client.chat.completions.create.side_effect = result
        else:
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=result))],
                usage=SimpleNamespace(prompt_tokens=5, completion_tokens=5, total_tokens=10,
                                      completion_tokens_details=None),
            )
        self.create = client.chat.completions.create
        return GroqProvider(config={**GROQ_CONFIG, **config}, client=client, request_budget=request_budget,
                            circuit_breaker=self.new_breaker(), workload=workload)

    def ledger(self, attempts=()):
        path = self.root / "quota.json"
        path.write_text(json.dumps({"version": 1, "provider": "groq", "imports": {}, "attempts": list(attempts)}))
        return {"QUOTA_LEDGER_PATH": str(path)}

    def attempts(self):
        return json.loads((self.root / "quota.json").read_text())["attempts"]

    def test_quota_deferral_cancels_the_probe_and_reserves_nothing(self):
        recent = {"id": "old", "reserved_at": datetime.now(timezone.utc).isoformat(), "terminal": "succeeded"}
        ledger = self.ledger([recent])
        for workload in ("application", "evaluation"):
            with self.subTest(workload=workload), self.assertRaises(NLPQuotaDeferredError):
                self.extract(REQUESTS_PER_MINUTE=1, workload=workload, **ledger)
            self.create.assert_not_called()
        self.assertEqual(len(self.attempts()), 1)
        self.assert_cancelled_then_recovers()

    def test_reservation_over_capacity_cancels_the_probe(self):
        with self.assertRaises(NLPQuotaError):
            self.extract(TOKENS_PER_MINUTE=1, **self.ledger())
        self.create.assert_not_called()
        self.assert_cancelled_then_recovers()

    def test_ledger_failure_after_a_valid_response_cancels_the_probe(self):
        provider = self.provider(VALID, **self.ledger())
        with patch.object(provider.shared_quota, "reconcile", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                provider.extract("synthetic", context="worker")
        self.assert_cancelled_then_recovers()

    def test_interrupted_request_stays_in_quota_as_uncertain(self):
        with self.assertRaises(KeyboardInterrupt):
            self.extract(KeyboardInterrupt(), **self.ledger())
        [attempt] = self.attempts()
        self.assertTrue(attempt["transmitted"])
        self.assertNotIn("terminal", attempt)
        self.assertGreater(attempt["reserved_total_tokens"], 0)
        self.assert_cancelled_then_recovers()


class AbandonedProbeTests(ProbeLifecycleMixin, SimpleTestCase):
    """A process that dies mid-probe never runs its cleanup."""

    provider = GroqProbeTests.provider

    def test_abandoned_probe_is_taken_over_only_after_its_lease(self):
        self.assertEqual(self.new_breaker().acquire().state, "half_open")
        self.clock[0] += 299
        with self.assertRaises(GeminiUnavailableError):
            self.new_breaker().acquire()
        self.clock[0] += 1
        self.assertEqual(self.extract().language, "en")
        self.assertEqual(self.state()["state"], "closed")

    def test_state_stuck_by_the_previous_version_recovers(self):
        (self.root / "breaker.json").write_text(json.dumps({
            "version": 1, "state": "half_open", "half_open_probe_in_flight": True,
            "consecutive_transient_failures": 2, "opened_at": 1000.0,
        }))
        self.assertEqual(self.extract().language, "en")
        self.assertEqual(self.state()["state"], "closed")

    def test_failure_to_release_does_not_mask_the_original_error(self):
        provider = self.provider(http_error(429))
        with patch.object(provider.circuit_breaker, "cancel_probe", side_effect=OSError("disk full")):
            with self.assertLogs("taxonomy.gemini_provider", "ERROR"), self.assertRaises(NLPQuotaError):
                provider.extract("synthetic", context="worker")


class ProbeOwnershipTests(ProbeLifecycleMixin, SimpleTestCase):
    """A probe whose lease was taken over reports its outcome too late."""

    provider = GroqProbeTests.provider

    def take_over(self, *, shared):
        """Enter two attempts, the second after the first one's lease expired."""
        first_breaker = self.new_breaker()
        first = CircuitAttempt(first_breaker).__enter__()
        self.clock[0] += 300
        second = CircuitAttempt(first_breaker if shared else self.new_breaker()).__enter__()
        self.assertEqual(self.state()["state"], "half_open")
        return first, second

    def check_late_outcomes(self, check):
        for shared in (True, False):
            for name in ("success", "transient_failure", "probe_failure", "cancel"):
                with self.subTest(outcome=name, shared_breaker=shared):
                    self.setUp()
                    first, second = self.take_over(shared=shared)
                    if name == "cancel":
                        check(lambda: first.__exit__(None, None, None), second)
                    else:
                        check(getattr(first, name), second)

    def test_late_outcome_leaves_the_running_successor_untouched(self):
        def check(report_late, _second):
            before = self.state()
            report_late()
            self.assertEqual(self.state(), before)
            with self.assertRaises(GeminiUnavailableError):
                self.new_breaker().acquire()

        self.check_late_outcomes(check)

    def test_successor_success_still_counts_after_a_late_outcome(self):
        def check(report_late, second):
            report_late()
            second.success()
            self.assertEqual((self.state()["state"], self.state()["consecutive_transient_failures"]), ("closed", 0))

        self.check_late_outcomes(check)

    def test_successor_failure_still_counts_after_a_late_outcome(self):
        def check(report_late, second):
            report_late()
            second.transient_failure()
            state = self.state()
            self.assertEqual((state["state"], state["half_open_probe_in_flight"], state["opened_at"],
                              state["consecutive_transient_failures"]), ("open", False, self.clock[0], 3))

        self.check_late_outcomes(check)

    def test_late_outcome_cannot_change_what_the_successor_decided(self):
        for resolution in ("success", "transient_failure"):
            def check(report_late, second):
                getattr(second, resolution)()
                before = self.state()
                self.clock[0] += 1
                report_late()
                self.assertEqual(self.state(), before)

            self.check_late_outcomes(check)

    def test_ordinary_attempt_cannot_resolve_a_running_probe(self):
        self.extract()  # closes the circuit
        for name in ("success", "transient_failure"):
            with self.subTest(outcome=name):
                breaker = self.new_breaker()
                ordinary = CircuitAttempt(breaker).__enter__()
                breaker.transient_failure()
                breaker.transient_failure()
                self.clock[0] += 181
                probe = CircuitAttempt(breaker).__enter__()
                before = self.state()
                getattr(ordinary, name)()
                self.assertEqual(self.state(), before)
                probe.success()
                self.assertEqual(self.state()["state"], "closed")

    def test_ordinary_closed_circuit_counts_resets_and_opens(self):
        self.extract()
        for error, expected in ((http_error(503), ("closed", 1)), (None, ("closed", 0)),
                                (http_error(503), ("closed", 1)), (http_error(503), ("open", 2))):
            if error is None:
                self.extract()
            else:
                with self.assertRaises(NLPUnavailableError):
                    self.extract(error)
            state = self.state()
            self.assertEqual((state["state"], state["consecutive_transient_failures"]), expected)
