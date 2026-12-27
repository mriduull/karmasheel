"""What an operator runs: the daily pruning and the check of the settings."""

import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone

from applications.models import CommuteConfirmation
from profiles.models import CommuteConsent

from . import route_service
from .models import CachedRoute, CommuteUse, RouteClaim, RouteRequest, VisitorSearch
from .test_commute_service import Fixture

HOUR, MINUTE = timedelta(hours=1), timedelta(minutes=1)


class PruningTests(Fixture, TestCase):
    """Every kind of row just before and just after its time, all in one run."""

    def setUp(self):
        self.make()
        self.now = timezone.now()
        clock = mock.patch.object(route_service, "_now", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def cached(self, key, left):
        CachedRoute.objects.create(key=key, origin_key="a", destination_key="b", status="no_route",
                                   created_at=self.now - 8 * 24 * HOUR, expires_at=self.now + left)

    def request(self, name, ended, authorized=True, finished=True):
        when = self.now - ended
        return RouteRequest.objects.create(
            pair_count=1, reserved_credits=1, credits=1, outcome=name, reserved_at=when - MINUTE, lease_expires_at=when,
            authorized_at=when if authorized else None, finished_at=when if finished else None)

    def use(self, key, job, age):
        CommuteUse.objects.create(
            worker=self.worker, job=job, context="worker", consent=CommuteConsent.objects.get(worker=self.worker),
            worker_revision=0, job_revision=0, mode="walk", key=key, basis="x", created_at=self.now - age)

    def rows(self):
        return (set(CachedRoute.objects.values_list("key", flat=True)),
                set(RouteRequest.objects.values_list("outcome", flat=True)),
                set(CommuteUse.objects.values_list("key", flat=True)),
                set(VisitorSearch.objects.values_list("address_key", flat=True)))

    def fill(self):
        self.cached("expired", -MINUTE)
        self.cached("valid", MINUTE)
        old = self.request("old", 48 * HOUR + MINUTE)
        RouteClaim.objects.create(key="k", origin_key="a", destination_key="b", request=old)
        self.request("recent", 48 * HOUR - MINUTE)
        self.request("never sent, old", 48 * HOUR + MINUTE, authorized=False, finished=False)
        self.request("perhaps sent, old", 90 * 24 * HOUR, finished=False)
        ttl = timedelta(seconds=settings.ROUTE_SERVICE["ROUTE_TTL_SECONDS"])
        self.use("old", self.near, ttl + MINUTE)
        self.use("recent", self.far, ttl - MINUTE)
        for name, age in (("old", 24 * HOUR + MINUTE), ("recent", 24 * HOUR - MINUTE)):
            VisitorSearch.objects.create(address_key=name, searched_at=self.now - age)

    def test_expired_rows_go_and_all_others_stay(self):
        self.fill()
        CommuteConfirmation.objects.create(worker=self.worker, job=self.near, employer=self.company, address="x",
                                           latitude=1, longitude=1, confirmed_at=self.now - 400 * 24 * HOUR)
        kept = ({"valid"}, {"recent", "perhaps sent, old"}, {"recent"}, {"recent"})
        for output in ("Deleted 1 expired routes and 2 old requests.", "Deleted 0 expired routes and 0 old requests."):
            text = StringIO()
            call_command("prune_routes", stdout=text)
            self.assertEqual(text.getvalue().strip(), output)
            self.assertEqual(self.rows(), kept)
        self.assertFalse(RouteClaim.objects.exists())
        self.assertEqual((CommuteConsent.objects.count(), CommuteConfirmation.objects.count()), (1, 1))

    def test_a_backlog_needs_several_runs(self):
        for number in range(5):
            self.cached(str(number), -number * MINUTE)
        left = []
        for _ in range(3):
            call_command("prune_routes", limit=2, stdout=StringIO())
            left.append(CachedRoute.objects.count())
        self.assertEqual(left, [3, 1, 0])


KEY, PUBLIC, SECRET = "synthetic-routing-key", "synthetic-public-key", "synthetic-cache-secret-" + "x" * 20
READY = {
    "GEOAPIFY_ROUTING": {**settings.GEOAPIFY_ROUTING, "ENABLED": False, "API_KEY": KEY},
    "ROUTE_SERVICE": {**settings.ROUTE_SERVICE, "HMAC_KEY": SECRET},
}


class SetupTests(TestCase):
    def run_check(self, env=f"VITE_GEOAPIFY_API_KEY={PUBLIC}\n", outside=None, files=None, **changes):
        text = StringIO()
        with tempfile.TemporaryDirectory() as folder:
            for name, content in (files or {".env.local": env}).items():
                Path(folder, name).write_text(content)
            with override_settings(**{**READY, **changes}), mock.patch.dict("os.environ", {"VITE_GEOAPIFY_API_KEY": "", **(outside or {})}):
                try:
                    call_command("check_routing_setup", frontend=folder, stdout=text)
                    done = True
                except CommandError:
                    done = False
        for secret in (KEY, PUBLIC, SECRET):
            self.assertNotIn(secret, text.getvalue())
        return done, text.getvalue()

    def test_complete_settings_with_the_flags_still_off(self):
        done, text = self.run_check()
        self.assertEqual(done, connection.vendor == "postgresql")
        self.assertIn("GEOAPIFY_ROUTING_ENABLED=False, ROAD_MATCHING_ENABLED=", text)
        self.assertIn("is not the key in the files of the frontend", text)
        self.assertRegex(text, r"CONFIRM\s+API_NUM_PROXIES")

    def test_what_is_missing(self):
        for changes, message in (
            ({"GEOAPIFY_ROUTING": {**READY["GEOAPIFY_ROUTING"], "API_KEY": ""}}, "API_KEY is not set"),
            ({"GEOAPIFY_ROUTING": {**READY["GEOAPIFY_ROUTING"], "API_KEY": KEY + " "}}, "invisible characters"),
            ({"env": f"VITE_GEOAPIFY_API_KEY={KEY}\n"}, "is the public key"),
            ({"ROUTE_SERVICE": {**READY["ROUTE_SERVICE"], "HMAC_KEY": ""}}, "HMAC_KEY is not set"),
        ):
            with self.subTest(message):
                done, text = self.run_check(**changes)
                self.assertFalse(done)
                self.assertRegex(text, f"MISSING .*{message}")

    def test_without_a_frontend_key_a_person_has_to_compare(self):
        self.assertRegex(self.run_check(env="")[1], "CONFIRM .*UNVERIFIED")

    def assertComparison(self, expected, **setup):
        text = self.run_check(**setup)[1]
        self.assertRegex(text, {"same": "MISSING .*is the public key", "unverified": "CONFIRM .*UNVERIFIED",
                                "different": "ok .*is not the key in the files"}[expected])

    def test_references_are_followed_as_vite_does(self):
        name = "VITE_GEOAPIFY_API_KEY"
        for expected, env in (
            ("same", f"SHARED={KEY}\n{name}=$SHARED\n"),
            ("same", f"{name}=${{SHARED}}\nSHARED={KEY}\n"),  # defined later
            ("same", f"A={KEY}\nB=$A\n{name}='${{B}}'\n"),
            ("same", f"PART=synthetic\n{name}=${{PART}}-routing-key\n"),
            ("same", f"{name}=${{NOWHERE:-{KEY}}}\n"),
            ("different", f"SHARED={PUBLIC}\n{name}=$SHARED\n"),
            ("unverified", f"{name}=${{NOWHERE:-{PUBLIC}}}\n"),
            ("unverified", f"{name}=$NOWHERE\n"),
            ("unverified", f"{name}={PUBLIC}$NOWHERE\n"),
            ("unverified", f"{name}=$A\nA=$B\nB=$A\n"),
            ("unverified", f"{name}={PUBLIC}#x\n"),  # a comment for Vite, not for Python
            ("unverified", f"{name}={PUBLIC}\n{name}='not closed\n"),
            ("unverified", ""),
        ):
            with self.subTest(env):
                self.assertComparison(expected, env=env)

    def test_the_environment_of_the_build_may_decide(self):
        env = f"SHARED={PUBLIC}\nVITE_GEOAPIFY_API_KEY=$SHARED\n"
        self.assertComparison("same", env=env, outside={"SHARED": KEY})
        self.assertComparison("unverified", env=env, outside={"SHARED": "something-else"})
        self.assertComparison("same", env="VITE_GEOAPIFY_API_KEY=$GEOAPIFY_ROUTING_API_KEY\n",
                              outside={"GEOAPIFY_ROUTING_API_KEY": KEY})
        self.assertComparison("same", outside={"VITE_GEOAPIFY_API_KEY": KEY})

    def test_every_mode_counts(self):
        key = "VITE_GEOAPIFY_API_KEY={}\n".format
        for expected, files in (
            ("same", {".env": key(PUBLIC), ".env.production": key("$SHARED"), ".env.local": f"SHARED={KEY}\n"}),
            ("different", {".env": key("$SHARED"), ".env.local": f"SHARED={PUBLIC}\n"}),
            ("different", {".env": key(PUBLIC), ".env.example": key("$NOWHERE")}),
            ("unverified", {".env.development": key(PUBLIC)}),  # nothing for the published one
            ("unverified", {".env": key(PUBLIC), ".env.production.local": key("")}),
        ):
            with self.subTest(files):
                self.assertComparison(expected, files=files)

    def test_a_file_that_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(**READY):
            Path(folder, ".env").write_text(f"VITE_GEOAPIFY_API_KEY={PUBLIC}\n")
            Path(folder, ".env.local").write_bytes(b"\xff\xfe")
            text = StringIO()
            try:
                call_command("check_routing_setup", frontend=folder, stdout=text)
            except CommandError:
                pass
        self.assertIn("UNVERIFIED", text.getvalue())
