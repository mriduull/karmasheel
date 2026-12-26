"""The live evaluation, without the live part: every provider here is fake."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase

from accounts.models import User

from . import route_service, routing_evaluation
from .geoapify_routing import TravelMode
from .models import RouteRequest
from .routing_evaluation import Evaluation, fake_answer, plan_summary

SCRIPT = settings.BASE_DIR.parent / "scripts" / "evaluate_routing.py"
KEY = "synthetic-backend-key"


class PlanTests(SimpleTestCase):
    def test_the_plan_is_within_the_budget(self):
        plan = plan_summary()
        self.assertEqual((plan["request_count"], plan["pair_count"], plan["reserved_credits"]), (17, 22, 44))
        for kind in ("route", "matrix", "employer"):
            self.assertEqual({request["mode"] for request in plan["requests"] if request["name"].startswith(kind)},
                             {mode.value for mode in TravelMode})
        self.assertEqual({place["city"] for place in plan["landmarks"]}, {"Kathmandu", "Lalitpur", "Bhaktapur"})

    def test_a_plan_over_the_budget_is_refused(self):
        with patch.object(routing_evaluation, "MAX_CREDITS", 43), self.assertRaises(ValueError):
            Evaluation()


@skipUnless(connection.vendor == "sqlite", "the evaluation uses SQLite")
class EvaluationTests(TestCase):
    def setUp(self):
        # Two seconds later each time, so that the limit for each second needs no waiting.
        self.time = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def now():
            self.time += timedelta(seconds=2)
            return self.time

        clock = patch.object(route_service, "_now", now)
        clock.start()
        self.addCleanup(clock.stop)
        self.requests = []

    def evaluate(self, answer=fake_answer):
        def handle(request):
            self.requests.append(request)
            return answer(request)

        self.evaluation = Evaluation(KEY, transport=lambda: httpx.MockTransport(handle), pause=0)
        return self.evaluation.run()

    def assertStopped(self, report, sent, reason):
        self.assertFalse(report["completed"])
        self.assertIn(reason, report["stopped_because"])
        self.assertEqual((len(self.requests), len(report["requests"])), (sent, sent))
        self.assertEqual(report["checks_without_requests"], [])

    def test_complete_run(self):
        report = self.evaluate()
        self.assertTrue(report["completed"], report["stopped_because"])
        self.assertEqual(len(self.requests), 17)
        totals = report["totals"]
        self.assertEqual((totals["credits_reserved"], totals["credits_estimated"], totals["pairs_ok"]), (44, 22, 22))
        self.assertEqual(totals["checks_passed"], "11 of 11")
        self.assertEqual(len(report["route_and_matrix"]), 8)
        self.assertNotIn(KEY, json.dumps(report))
        self.assertFalse(any(user.has_usable_password() for user in User.objects.all()))

    def test_the_first_failure_ends_the_run(self):
        for number, (response, reason) in enumerate((
            (httpx.Response(429), "quota_exceeded"), (httpx.Response(401), "authentication_failed"),
            (httpx.Response(500), "provider_error"), (httpx.Response(200, json={}), "invalid_response"),
        )):
            with self.subTest(reason):
                RouteRequest.objects.all().delete()
                User.objects.all().delete()
                self.requests = []
                report = self.evaluate(lambda request: response)
                self.assertStopped(report, 1, reason)
                self.assertEqual(report["totals"]["credits_estimated"], 2)  # counted, although it failed

    def test_a_failure_in_the_middle_ends_the_run(self):
        report = self.evaluate(
            lambda request: fake_answer(request) if len(self.requests) < 10 else httpx.Response(503))
        self.assertStopped(report, 10, "matrix-bicycle: provider_error")

    def test_no_route_is_an_answer(self):
        report = self.evaluate(lambda request: (
            httpx.Response(400, json={"message": "No path could be found for input"})
            if len(self.requests) == 1 else fake_answer(request)))
        self.assertTrue(report["completed"], report["stopped_because"])
        self.assertEqual(report["totals"]["pairs_no_route"], 1)
        self.assertFalse(report["route_and_matrix"][0]["same_status"])

    def test_requests_outside_the_plan_are_not_sent(self):
        with patch.object(Evaluation, "_check", lambda evaluation, name, look_up, expected=None: None):
            self.evaluate()
        evaluation = self.evaluation
        with self.settings(GEOAPIFY_ROUTING={"ENABLED": True, "API_KEY": KEY, "TIMEOUT_SECONDS": 5.0,
                                             "MATRIX_MAX_PAIRS": 2},
                           ROUTE_SERVICE={**settings.ROUTE_SERVICE, "HMAC_KEY": "x" * 40, "CREDITS_PER_DAY": 50}):
            with self.assertRaises(routing_evaluation.Stopped):
                Evaluation._check(evaluation, "surprise", lambda: evaluation._route(evaluation.plan["route-walk-short"]))
        self.assertEqual(len(self.requests), 17)

    def test_a_used_database_is_refused(self):
        User.objects.create_user(username="somebody", phone_number="9800000999", password=None)
        with self.assertRaises(RuntimeError):
            self.evaluate()
        self.assertEqual(self.requests, [])


class ScriptTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        spec = importlib.util.spec_from_file_location("evaluate_routing", SCRIPT)
        self.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.script)

    def key_file(self, text, mode=0o600, folder=None):
        file = (folder or self.home) / "routing.env"
        file.parent.mkdir(exist_ok=True)
        file.write_text(text)
        file.chmod(mode)
        return file

    def test_key(self):
        name = self.script.KEY_NAME
        self.assertEqual(self.script.read_key(self.key_file(f"{name}={KEY}\n"), ["public"]), KEY)
        for text, mode, public, message in (
            (f"{name}={KEY}\n", 0o644, [], "others can read"),
            (f"{name}=\n", 0o600, [], "is empty"),
            (f"VITE_GEOAPIFY_API_KEY={KEY}\n", 0o600, [], "is empty"),
            (f"{name}='{KEY} x'\n", 0o600, [], "spaces"),
            (f"{name}={KEY}\n", 0o600, ["other", KEY], "public key of the frontend"),
        ):
            with self.subTest(message), self.assertRaises(SystemExit) as stopped:
                self.script.read_key(self.key_file(text, mode), public)
            self.assertIn(message, str(stopped.exception))
            self.assertNotIn(KEY, str(stopped.exception))

    def test_frontend_keys_of_a_worktree_and_its_main_checkout(self):
        main, tree = self.home / "main", self.home / "tree"
        for folder, key in ((main, "main-key"), (tree, "tree-key")):
            (folder / "frontend").mkdir(parents=True)
            (folder / "frontend" / ".env").write_text(f"VITE_GEOAPIFY_API_KEY={key}\n")
        answer = subprocess.CompletedProcess([], 0, stdout=f"{main / '.git'}\n")
        with patch.object(self.script.subprocess, "run", return_value=answer), patch.dict(os.environ):
            os.environ.pop("VITE_GEOAPIFY_API_KEY", None)
            self.assertEqual(sorted(self.script.frontend_keys(tree)), ["main-key", "tree-key"])

    def test_live_run_is_refused(self):
        """In the order of the checks. None of these runs gets as far as a request."""

        private = self.home / "karmasheel-evaluation"
        environment = {**os.environ, "HOME": str(self.home)}

        def start(*options):
            done = subprocess.run([sys.executable, str(SCRIPT), "--live", *options], env=environment,
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertNotIn(KEY, done.stderr)
            return done.stderr

        self.assertIn("--confirm-credits 44", start())
        self.assertIn("does not exist", start("--confirm-credits", "44"))
        self.assertFalse((private / "routing-live").exists())
        self.key_file(f"{self.script.KEY_NAME}={KEY}\n", folder=private)
        (private / "routing-live").mkdir()
        self.assertIn("live run already", start("--confirm-credits", "44"))
        self.assertEqual(list((private / "routing-live").iterdir()), [])
