"""Ordinary tests must stay offline even when ``.env`` enables live providers."""

import json
import os
import socket
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

from config.offline_tests import LiveRequestBlocked, network_is_blocked
from taxonomy.gemini_provider import GeminiProvider
from taxonomy.groq_provider import GroqProvider
from taxonomy.nlp_services import analyze_occupational_text

FAKE_KEY = "not-a-real-key"

# What a developer's .env looks like with the assistant switched on.
LIVE_ENVIRONMENT = {
    "NLP_ENABLED": "True",
    "NLP_PROVIDER": "groq",
    "GROQ_API_KEY": FAKE_KEY,
    "GROQ_QUOTA_LEDGER_PATH": "/nonexistent/groq-ledger.json",
    "GROQ_CIRCUIT_BREAKER_PATH": "/nonexistent/groq-breaker.json",
    "GEMINI_NLP_ENABLED": "True",
    "GEMINI_API_KEY": FAKE_KEY,
    "GEMINI_QUOTA_LEDGER_PATH": "/nonexistent/gemini-ledger.json",
    "GEMINI_CIRCUIT_BREAKER_PATH": "/nonexistent/gemini-breaker.json",
    "EMBEDDINGS_ENABLED": "True",
}

# These once depended on .env; the last one sent a real request.
FORMERLY_AFFECTED = (
    "taxonomy.test_nlp.EvaluationCommandTests.test_state_is_bound_to_dataset_hash",
    "taxonomy.test_nlp.GeminiDiagnosticCommandTests"
    ".test_live_state_preserves_partial_failure_and_resume_skips_completed",
    "taxonomy.test_nlp.OccupationalTextAPITests.test_disabled_provider_returns_graceful_manual_result",
)

SHOW_SETTINGS = """
import importlib, json, sys
s = importlib.import_module(sys.argv[1])
print(json.dumps({name: getattr(s, name) for name in (
    "NLP_ENABLED", "NLP_PROVIDER", "GROQ_NLP", "GEMINI_NLP", "GROQ_DIAGNOSTIC", "EMBEDDINGS")}))
"""


def run_live_environment(*command):
    return subprocess.run(
        [sys.executable, *command], cwd=settings.BASE_DIR, env={**os.environ, **LIVE_ENVIRONMENT},
        capture_output=True, text=True, timeout=300,
    )


class LiveEnvironmentTests(SimpleTestCase):
    def load(self, module):
        result = run_live_environment("-c", SHOW_SETTINGS, module)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_test_settings_switch_every_provider_off(self):
        for module in ("config.test_settings", "config.ci_postgres_settings"):
            with self.subTest(module=module):
                loaded = self.load(module)
                self.assertIs(loaded["NLP_ENABLED"], False)
                self.assertIs(loaded["EMBEDDINGS"]["ENABLED"], False)
                for name in ("GROQ_NLP", "GEMINI_NLP"):
                    self.assertIs(loaded[name]["ENABLED"], False)
                self.assertNotIn(FAKE_KEY, json.dumps(loaded))
                self.assertNotIn("/nonexistent/", json.dumps(loaded))

    def test_the_application_keeps_its_live_settings(self):
        loaded = self.load("config.settings")
        self.assertEqual((loaded["NLP_ENABLED"], loaded["NLP_PROVIDER"]), (True, "groq"))
        self.assertIs(loaded["GROQ_NLP"]["ENABLED"], True)
        self.assertEqual(loaded["GROQ_NLP"]["API_KEY"], FAKE_KEY)
        self.assertIs(loaded["EMBEDDINGS"]["ENABLED"], True)

    def test_formerly_affected_tests_pass_without_dedicated_test_settings(self):
        # Application settings, so only the runner keeps these offline.
        result = run_live_environment(
            "manage.py", "test", *FORMERLY_AFFECTED, "--settings=config.local_sqlite_settings", "--noinput",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 3 tests", result.stderr)


class RequiresNetworkGuard:
    def setUp(self):
        super().setUp()
        # Without the guard, these tests would really connect.
        if not network_is_blocked():
            self.fail("The offline test runner is not active.")


class NetworkGuardTests(RequiresNetworkGuard, SimpleTestCase):
    def test_provider_settings_are_off_in_this_run(self):
        self.assertFalse(settings.NLP_ENABLED or settings.EMBEDDINGS["ENABLED"])
        for config in (settings.GROQ_NLP, settings.GEMINI_NLP):
            self.assertFalse(config["ENABLED"] or config["API_KEY"] or config["QUOTA_LEDGER_PATH"])
        self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")

    def test_an_enabled_provider_with_its_real_client_cannot_transmit(self):
        for provider_class, config in ((GroqProvider, settings.GROQ_NLP), (GeminiProvider, settings.GEMINI_NLP)):
            with self.subTest(provider=provider_class.provider_name), self.assertRaises(LiveRequestBlocked):
                provider_class(config={**config, "ENABLED": True, "API_KEY": FAKE_KEY}).extract(
                    "synthetic text", context="worker")

    def test_outside_hosts_are_refused_and_this_machine_is_allowed(self):
        for host in ("huggingface.co", b"huggingface.co", "8.8.8.8", "2001:4860:4860::8888"):
            with self.subTest(host=host), self.assertRaises(LiveRequestBlocked):
                socket.getaddrinfo(host, 443)
        for method in ("connect", "connect_ex"):
            with self.subTest(method=method), socket.socket() as client, self.assertRaises(LiveRequestBlocked):
                getattr(client, method)(("8.8.8.8", 443))
        with socket.create_server(("127.0.0.1", 0)) as server:
            socket.create_connection(server.getsockname(), timeout=5).close()


class BlockedAnalysisTests(RequiresNetworkGuard, TestCase):
    def test_a_blocked_attempt_fails_the_test_instead_of_looking_unavailable(self):
        live = {**settings.GROQ_NLP, "ENABLED": True, "API_KEY": FAKE_KEY}
        with override_settings(NLP_PROVIDER="groq", GROQ_NLP=live), self.assertRaises(LiveRequestBlocked):
            analyze_occupational_text("synthetic text")
