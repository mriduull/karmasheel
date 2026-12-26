"""Ordinary tests must stay offline even when ``.env`` enables live providers."""

import json
import multiprocessing
import os
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
    "GEOAPIFY_ROUTING_ENABLED": "True",
    "GEOAPIFY_ROUTING_API_KEY": FAKE_KEY,
    "EMBEDDINGS_ENABLED": "True",
    "EMBEDDINGS_PRELOAD": "True",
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
    "NLP_ENABLED", "NLP_PROVIDER", "GROQ_NLP", "GEMINI_NLP", "GROQ_DIAGNOSTIC", "GEOAPIFY_ROUTING", "EMBEDDINGS")}))
"""

# An extra application that reports whether a process is protected while Django
# starts it. It never connects unless the guard is active.
PROBE_APP = """
import json, multiprocessing, os, socket
from django.apps import AppConfig
from django.conf import settings
from django.core.checks import register
from config.offline_tests import network_is_blocked

def record(stage):
    if multiprocessing.parent_process() is None:
        return
    state = {
        "stage": stage, "pid": os.getpid(), "blocked": network_is_blocked(),
        "hf": [os.environ.get("HF_HUB_OFFLINE"), os.environ.get("TRANSFORMERS_OFFLINE")],
        "live": [settings.NLP_ENABLED, settings.NLP_PROVIDER == "groq", settings.EMBEDDINGS["ENABLED"],
                 *(bool(config[key]) for config in (settings.GROQ_NLP, settings.GEMINI_NLP)
                   for key in ("ENABLED", "API_KEY", "QUOTA_LEDGER_PATH", "CIRCUIT_BREAKER_PATH"))],
    }
    with open(os.environ["PROBE_LOG"], "a") as log:
        log.write(json.dumps(state) + "\\n")
    if stage == "ready" and os.environ.get("PROBE_CONNECTS") and state["blocked"]:
        socket.getaddrinfo("api.groq.com", 443)

class ProbeConfig(AppConfig):
    name = "offline_probe"

    def ready(self):
        record("ready")
        register(lambda **kwargs: record("check") or [], "offline_probe")
"""

PROBE_SETTINGS = """
from config.local_sqlite_settings import *
INSTALLED_APPS = [*INSTALLED_APPS, "offline_probe.ProbeConfig"]
"""

# Spawned and forkserver workers import this file again, so the wrapper around
# Django's own initializer is present under every start method.
PARALLEL_RUN = """
import multiprocessing, sys
from config import offline_tests

django_init_worker = offline_tests._init_worker

def observed_init_worker(*args):
    from offline_probe import record
    record("before")
    django_init_worker(*args)
    record("after")

offline_tests._init_worker = observed_init_worker

if __name__ == "__main__":
    multiprocessing.set_start_method(sys.argv.pop(1))
    from django.core.management import execute_from_command_line
    execute_from_command_line(["manage.py", "test", *sys.argv[1:]])
"""

# Both use fake provider clients.
MOCKED_PROVIDER_TESTS = (
    "taxonomy.test_groq_provider.GroqProviderTests",
    "taxonomy.test_nlp.OccupationalTextAPITests",
)

# Runs the real runner once normally and once per failing step. Django itself does
# not restore its own test state after some of these, hence one process per step.
RESTORATION_RUN = """
import json, os, socket, sys
from unittest.mock import patch
import django
from django.conf import settings
django.setup()
from config.offline_tests import OfflineTestRunner, network_is_blocked

def state():
    return [os.environ.get("HF_HUB_OFFLINE"), os.environ.get("TRANSFORMERS_OFFLINE"),
            socket.getaddrinfo is getaddrinfo, socket.socket.connect is connect,
            socket.socket.connect_ex is connect_ex, settings.NLP_ENABLED, settings.NLP_PROVIDER,
            settings.GROQ_NLP["ENABLED"], settings.EMBEDDINGS["ENABLED"]]

# After the settings have loaded, because a developer's .env may define these too.
for name, value in json.loads(sys.argv[2]).items():
    os.environ.pop(name, None)
    if value is not None:
        os.environ[name] = value

getaddrinfo, connect, connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex
before, step, during, raised = state(), sys.argv[1], [], None

def fail(*args, **kwargs):
    during.append(network_is_blocked() and os.environ["HF_HUB_OFFLINE"] == "1" and not settings.NLP_ENABLED)
    raise KeyboardInterrupt if step == "run_suite" else RuntimeError(step)

runner = OfflineTestRunner(verbosity=0, interactive=False)
try:
    if step == "none":
        failures = runner.run_tests(["config.test_offline_ai.NetworkGuardTests"])
        during.append(failures == 0)
    else:
        with patch.object(runner, step, fail):
            runner.run_tests(["config.test_offline_ai.NetworkGuardTests"])
except (KeyboardInterrupt, RuntimeError) as exc:
    raised = type(exc).__name__
print(json.dumps({"before": before, "after": state(), "during": during, "raised": raised}))
"""


def run_live_environment(*command, timeout=300, cwd=settings.BASE_DIR, **environment):
    return subprocess.run(
        [sys.executable, *command], cwd=cwd,
        env={name: value for name, value in {**os.environ, **LIVE_ENVIRONMENT, **environment}.items()
             if value is not None},
        capture_output=True, text=True, timeout=timeout,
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
                self.assertIs(loaded["EMBEDDINGS"]["PRELOAD"], False)
                for name in ("GROQ_NLP", "GEMINI_NLP", "GEOAPIFY_ROUTING"):
                    self.assertIs(loaded[name]["ENABLED"], False)
                self.assertNotIn(FAKE_KEY, json.dumps(loaded))
                self.assertNotIn("/nonexistent/", json.dumps(loaded))

    def test_the_application_keeps_its_live_settings(self):
        loaded = self.load("config.settings")
        self.assertEqual((loaded["NLP_ENABLED"], loaded["NLP_PROVIDER"]), (True, "groq"))
        self.assertIs(loaded["GROQ_NLP"]["ENABLED"], True)
        self.assertEqual(loaded["GROQ_NLP"]["API_KEY"], FAKE_KEY)
        self.assertEqual(
            loaded["GEOAPIFY_ROUTING"],
            {"ENABLED": True, "API_KEY": FAKE_KEY, "TIMEOUT_SECONDS": 10.0, "MATRIX_MAX_PAIRS": 100},
        )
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


class WorkerInitializationTests(SimpleTestCase):
    """Protection must precede Django's initializer, not just the first test."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        for name, source in (("offline_probe.py", PROBE_APP), ("probe_settings.py", PROBE_SETTINGS),
                             ("parallel_run.py", PARALLEL_RUN)):
            (self.directory / name).write_text(source, encoding="utf-8")

    def run_parallel(self, start_method, **environment):
        log = self.directory / f"{start_method}.jsonl"
        log.touch()
        # Workers that are not forked put SQLite copies in the working directory.
        working_directory = self.directory / start_method
        working_directory.mkdir()
        result = run_live_environment(
            str(self.directory / "parallel_run.py"), start_method, *MOCKED_PROVIDER_TESTS,
            "--parallel=2", "--settings=probe_settings", "--noinput",
            PYTHONPATH=os.pathsep.join([str(settings.BASE_DIR), str(self.directory)]),
            PROBE_LOG=str(log), HF_HUB_OFFLINE=None, TRANSFORMERS_OFFLINE=None, timeout=120, cwd=working_directory, **environment,
        )
        return result, [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    def test_workers_are_offline_before_during_and_after_django_starts_them(self):
        methods = [name for name in ("fork", "spawn", "forkserver") if name in multiprocessing.get_all_start_methods()]
        with ThreadPoolExecutor(len(methods)) as pool:
            runs = dict(zip(methods, pool.map(self.run_parallel, methods)))
        for method, (result, states) in runs.items():
            with self.subTest(start_method=method):
                # Fake provider clients keep working inside the workers.
                self.assertEqual(result.returncode, 0, result.stderr)
                # A forked worker inherits loaded applications and skips the checks.
                expected = {"before", "after"} if method == "fork" else {"before", "ready", "check", "after"}
                stages = {}
                for state in states:
                    stages.setdefault(state["pid"], set()).add(state["stage"])
                self.assertEqual(len(stages), 2)
                self.assertTrue(all(seen == expected for seen in stages.values()), stages)
                for state in states:
                    self.assertIs(state["blocked"], True, state)
                    self.assertEqual(state["hf"], ["1", "1"], state)
                    self.assertFalse(any(state["live"]), state)

    def test_an_outside_connection_during_worker_startup_fails_the_run(self):
        # A regression here would restart workers until the timeout.
        result, _ = self.run_parallel("spawn", PROBE_CONNECTS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Worker initialization was blocked", result.stderr)


class RestorationTests(SimpleTestCase):
    def test_everything_is_restored_after_success_and_failure(self):
        runs = [
            ("none", None, None), ("none", "0", ""),
            ("build_suite", None, "0"), ("setup_databases", "0", None),
            ("run_suite", None, None), ("teardown_databases", "1", None),
        ]

        def run(case):
            step, hub, transformers = case
            return run_live_environment(
                "-c", RESTORATION_RUN, step,
                json.dumps({"HF_HUB_OFFLINE": hub, "TRANSFORMERS_OFFLINE": transformers}),
                DJANGO_SETTINGS_MODULE="config.local_sqlite_settings",
            )

        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(run, runs))
        for (step, hub, transformers), result in zip(runs, results):
            with self.subTest(step=step, hub=hub, transformers=transformers):
                self.assertEqual(result.returncode, 0, result.stderr)
                state = json.loads(result.stdout.splitlines()[-1])
                self.assertEqual(state["during"], [True])
                self.assertEqual(state["raised"], {"none": None, "run_suite": "KeyboardInterrupt"}.get(step, "RuntimeError"))
                self.assertEqual(state["before"], [hub, transformers, True, True, True, True, "groq", True, True])
                self.assertEqual(state["after"], state["before"])
