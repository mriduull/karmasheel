import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings
from groq import APIStatusError, APITimeoutError

from taxonomy.management.commands.diagnose_groq import (
    GroqDiagnosticQuota,
    LIFETIME_CEILING,
    MODEL,
    PROVIDER_EXTRACTION_SCHEMA,
    stage_definition,
)
from taxonomy.nlp_schemas import MultilingualExtraction


CONFIG = {
    "API_KEY": "gsk_test_secret_never_real",
    "MODEL": MODEL,
    "TIMEOUT_SECONDS": 30,
    "REASONING_EFFORT": "low",
    "DAILY_REQUEST_LIMIT": 3,
    "REQUESTS_PER_MINUTE": 3,
    "MINIMUM_ATTEMPT_INTERVAL_SECONDS": 0,
}


def completion(content, *, prompt=20, output=10, reasoning=3):
    usage = SimpleNamespace(
        prompt_tokens=prompt,
        completion_tokens=output,
        total_tokens=prompt + output,
        completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning),
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=usage,
    )


class GroqDiagnosticTests(SimpleTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.state = root / "state.json"
        self.quota = root / "quota.json"

    def tearDown(self):
        self.directory.cleanup()

    def run_command(self, stage="A", *, live=True, stdout=None):
        options = {
            "stage": stage,
            "state": str(self.state),
            "quota_state": str(self.quota),
            "stdout": stdout or io.StringIO(),
        }
        if live:
            options.update(execute_live=True, authorize_diagnostic_budget=LIFETIME_CEILING)
        return call_command("diagnose_groq", **options)

    def fake_client(self, result):
        client = Mock()
        if isinstance(result, Exception):
            client.chat.completions.create.side_effect = result
        else:
            client.chat.completions.create.return_value = result
        return client

    @override_settings(GROQ_DIAGNOSTIC={**CONFIG, "API_KEY": ""})
    def test_offline_execution_needs_no_credential_or_network(self):
        output = io.StringIO()
        with patch("groq.Groq") as constructor:
            self.run_command(live=False, stdout=output)
        constructor.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["status"], "offline_plan")
        self.assertFalse(self.state.exists())

    @override_settings(GROQ_DIAGNOSTIC={**CONFIG, "API_KEY": ""})
    def test_missing_credentials_rejected_before_reservation(self):
        with self.assertRaisesMessage(CommandError, "GROQ_API_KEY"):
            self.run_command()
        self.assertFalse(self.state.exists())
        self.assertFalse(self.quota.exists())

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_exactly_one_request_and_success_evidence(self):
        client = self.fake_client(completion("Plumber is the normalized occupation."))
        with patch("groq.Groq", return_value=client) as constructor:
            self.run_command()
        constructor.assert_called_once_with(api_key=CONFIG["API_KEY"], timeout=30, max_retries=0)
        client.chat.completions.create.assert_called_once()
        request = client.chat.completions.create.call_args.kwargs
        self.assertFalse(request["stream"])
        self.assertEqual(request["reasoning_effort"], "low")
        self.assertFalse(request["include_reasoning"])
        state = json.loads(self.state.read_text())
        self.assertEqual(state["request_attempts_total"], 1)
        self.assertEqual(state["stages"]["A"]["status"], "succeeded")
        self.assertEqual(state["stages"]["A"]["tokens"]["reasoning"], 3)
        self.assertEqual(len(json.loads(self.quota.read_text())["attempts"]), 1)

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_strict_schema_success_and_production_schema_is_not_simplified(self):
        payload = json.dumps({"occupation": "plumber", "skills": ["pipe fitting"]})
        client = self.fake_client(completion(payload))
        with patch("groq.Groq", return_value=client):
            self.run_command("B")
        request = client.chat.completions.create.call_args.kwargs
        self.assertTrue(request["response_format"]["json_schema"]["strict"])
        self.assertEqual(stage_definition("C")["schema"], PROVIDER_EXTRACTION_SCHEMA)
        self.assertIs(stage_definition("C")["model"], MultilingualExtraction)
        self.assertTrue(json.loads(self.state.read_text())["stages"]["B"]["strict_schema_validation"])

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_production_stage_semantics_with_romanized_nepali_plumber(self):
        payload = json.dumps({
            "language": "ne-romanized",
            "occupations": [{"phrase": "plumber", "normalized_english": "plumber", "explicit": True}],
            "skills": [
                {"phrase": "pipe fitting", "normalized_english": "pipe fitting", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "dhara ko leakage banauna", "normalized_english": "repair tap leaks", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "sanitary fitting", "normalized_english": "sanitary fitting", "requirement": "claimed", "evidence": "explicit", "negated": False},
            ],
            "experience": [], "qualifications": [], "unresolved_terms": [],
        })
        client = self.fake_client(completion(payload))
        with patch("groq.Groq", return_value=client):
            self.run_command("C")
        record = json.loads(self.state.read_text())["stages"]["C"]
        self.assertEqual(record["status"], "succeeded")
        self.assertTrue(record["strict_schema_validation"])
        self.assertTrue(record["semantic_validation"]["passed"])

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_malformed_output_is_terminal_and_never_automatically_resent(self):
        client = self.fake_client(completion("not-json"))
        with patch("groq.Groq", return_value=client):
            self.run_command("B")
        self.assertEqual(json.loads(self.state.read_text())["stages"]["B"]["status"], "failed_validation")
        with patch("groq.Groq") as second:
            with self.assertRaisesMessage(CommandError, "already has evidence"):
                self.run_command("B")
        second.assert_not_called()

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_strict_schema_rejection_and_http_statuses_persist(self):
        for index, status in enumerate((400, 401, 429, 503)):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                self.state = Path(directory) / "state.json"
                self.quota = Path(directory) / "quota.json"
                response = httpx.Response(status, request=httpx.Request("POST", "https://api.groq.com"))
                error = APIStatusError(f"provider status {status}", response=response, body={"error": "safe"})
                client = self.fake_client(error)
                with patch("groq.Groq", return_value=client):
                    self.run_command("B")
                record = json.loads(self.state.read_text())["stages"]["B"]
                self.assertEqual(record["http_status"], status)
                self.assertEqual(record["status"], "provider_error")

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_timeout_persists_uncertain_attempt(self):
        error = APITimeoutError(httpx.Request("POST", "https://api.groq.com"))
        client = self.fake_client(error)
        with patch("groq.Groq", return_value=client):
            self.run_command()
        record = json.loads(self.state.read_text())["stages"]["A"]
        self.assertEqual(record["status"], "provider_error")
        self.assertIsNotNone(record["outbound_started_at"])
        self.assertIsNotNone(record["terminal_at"])

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_quota_enforcement_happens_before_client_construction(self):
        self.quota.write_text(json.dumps({
            "version": 1, "provider": "groq", "timezone": "America/Los_Angeles",
            "attempts": [{"stage": "A", "reserved_at": "2099-01-01T00:00:00Z"}] * 3,
        }))
        quota = GroqDiagnosticQuota(self.quota, daily_limit=3, rpm_limit=3, minimum_interval_seconds=0)
        quota.now = lambda: __import__("datetime").datetime(2099, 1, 1, 0, 0, 1, tzinfo=__import__("datetime").timezone.utc)
        with self.assertRaisesMessage(CommandError, "daily"):
            quota.claim(stage="B")

    @override_settings(GROQ_DIAGNOSTIC=CONFIG)
    def test_secret_redaction_and_gemini_is_not_invoked(self):
        error = RuntimeError(f"api_key={CONFIG['API_KEY']} gsk_another_secret")
        client = self.fake_client(error)
        with patch("groq.Groq", return_value=client), patch(
            "taxonomy.gemini_provider.GeminiProvider._get_client"
        ) as gemini:
            self.run_command()
        evidence = self.state.read_text()
        self.assertNotIn(CONFIG["API_KEY"], evidence)
        self.assertNotIn("gsk_another_secret", evidence)
        gemini.assert_not_called()
