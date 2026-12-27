"""What an operator runs: the daily pruning and the check of the settings."""

import json
import os
import shutil
import subprocess
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone

from applications.models import CommuteConfirmation
from profiles.models import CommuteConsent

from . import route_service, routing_setup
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


NAME = "VITE_GEOAPIFY_API_KEY"
# The installed packages of the frontend. A worktree without its own can name those of another one.
MODULES = Path(os.environ.get("FRONTEND_NODE_MODULES") or settings.BASE_DIR.parent / "frontend" / "node_modules")
HAS_VITE = bool(shutil.which("node")) and (MODULES / "vite").is_dir()


class SetupCheck:
    modules = None

    def run_check(self, files=None, outside=None, built_here=True, modes=(), **changes):
        text = StringIO()
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root, "frontend")  # so that files can be outside of it
            for name, content in ({".env": f"{NAME}={PUBLIC}\n"} if files is None else files).items():
                Path(folder, name).parent.mkdir(parents=True, exist_ok=True)
                Path(folder, name).write_text(content)
            folder.mkdir(exist_ok=True)
            if self.modules:
                Path(folder, "node_modules").symlink_to(self.modules)
            with override_settings(**{**READY, **changes}), mock.patch.dict("os.environ", outside or {}):
                if NAME not in (outside or {}):
                    os.environ.pop(NAME, None)
                try:
                    call_command("check_routing_setup", frontend=folder, built_here=built_here, mode=list(modes),
                                 stdout=text, stderr=text)
                    done = True
                except CommandError as error:
                    text.write(str(error))
                    done = False
        for secret in (KEY, PUBLIC, SECRET):
            self.assertNotIn(secret, text.getvalue())
        return done, text.getvalue()

    def assertComparison(self, expected, *files, **setup):
        self.assertRegex(self.run_check(*files, **setup)[1], {
            "same": "MISSING .*is the public key", "unverified": "CONFIRM .*UNVERIFIED",
            "different": "ok .*Vite resolves another key"}[expected])


class SetupTests(SetupCheck, TestCase):
    """Without Vite: nothing is ever called different."""

    def test_complete_settings_with_the_flags_still_off(self):
        done, text = self.run_check()
        self.assertEqual(done, connection.vendor == "postgresql")
        self.assertIn("GEOAPIFY_ROUTING_ENABLED=False, ROAD_MATCHING_ENABLED=", text)
        self.assertRegex(text, r"CONFIRM\s+API_NUM_PROXIES")

    def test_what_is_missing(self):
        for changes, message in (
            ({"GEOAPIFY_ROUTING": {**READY["GEOAPIFY_ROUTING"], "API_KEY": ""}}, "API_KEY is not set"),
            ({"GEOAPIFY_ROUTING": {**READY["GEOAPIFY_ROUTING"], "API_KEY": KEY + " "}}, "invisible characters"),
            ({"ROUTE_SERVICE": {**READY["ROUTE_SERVICE"], "HMAC_KEY": ""}}, "HMAC_KEY is not set"),
        ):
            with self.subTest(message):
                done, text = self.run_check(**changes)
                self.assertFalse(done)
                self.assertRegex(text, f"MISSING .*{message}")

    def test_without_vite_node_or_the_folder(self):
        self.assertComparison("unverified")
        with mock.patch.object(routing_setup.shutil, "which", return_value=None):
            self.assertComparison("unverified")
        self.assertEqual(set(routing_setup.compare_with_frontend(KEY, "/nowhere/frontend", ["staging"]).values()), {(False, False)})

    def test_an_answer_that_is_not_clear(self):
        quoted = f"cannot load {PUBLIC}"
        clear = {name: {"same": False, "known": True} for name in ("development (vite)", "production (vite build)")}
        for result in (
            subprocess.TimeoutExpired("node", 60, output=quoted), OSError(quoted),
            subprocess.CompletedProcess([], 1, json.dumps(clear), quoted),
            subprocess.CompletedProcess([], 0, json.dumps(dict(list(clear.items())[:1])), ""),  # one is missing
            *(subprocess.CompletedProcess([], 0, text, quoted) for text in (
                "", quoted, "[]", "null", "{}", json.dumps({name: {"same": False} for name in clear}),
                json.dumps({name: {"same": False, "known": "yes"} for name in clear}))),
        ):
            with self.subTest(result), mock.patch.object(routing_setup.shutil, "which", return_value="node"), \
                    mock.patch.object(routing_setup.subprocess, "run", side_effect=[result]) as run:
                self.assertComparison("unverified")
                # The key goes in where other users of the computer cannot see it.
                self.assertNotIn(KEY, str(run.call_args.args) + str(run.call_args.kwargs["env"]))


@skipUnless(HAS_VITE, "needs Node and the installed packages of the frontend")
class ViteTests(SetupCheck, TestCase):
    """The real Vite decides, with made-up files."""

    modules = MODULES

    def test_names_in_quotes(self):
        # Python would read these as the variable itself, and take the last one.
        for quote in ("'", '"', "`"):
            for first, second, expected in ((KEY, PUBLIC, "same"), (PUBLIC, "another", "different")):
                with self.subTest(quote=quote, expected=expected):
                    self.assertComparison(expected, {
                        ".env": f"{NAME}={first}\n", ".env.local": f"{quote}{NAME}{quote}={second}\n"})

    def test_references(self):
        for expected, env in (
            ("same", f"SHARED={KEY}\n{NAME}=$SHARED\n"),
            ("same", f"{NAME}=${{SHARED}}\nSHARED={KEY}\n"),  # defined later
            ("same", f"A={KEY}\nB=$A\n{NAME}='${{B}}'\n"),
            ("same", f"PART=synthetic\n{NAME}=${{PART}}-routing-key\n"),
            ("same", f"{NAME}=${{NOWHERE:-{KEY}}}\n"),
            ("same", f"{NAME}={KEY}#x\n"),  # a comment for Vite
            ("same", f"{NAME}={PUBLIC}\nVITE_OTHER={KEY}\n"),  # published as well
            ("different", f"SHARED={PUBLIC}\n{NAME}=$SHARED\n"),
            ("different", f"{NAME}={PUBLIC}\nOTHER={KEY}\n"),  # not published
            ("unverified", f"{NAME}=$NOWHERE\n"),
            ("unverified", ""),
        ):
            with self.subTest(env):
                self.assertComparison(expected, {".env": env})

    def test_the_environment_counts_more_than_the_files(self):
        env = {".env": f"SHARED={PUBLIC}\n{NAME}=$SHARED\n"}
        self.assertComparison("same", env, outside={"SHARED": KEY})
        self.assertComparison("different", env, outside={"SHARED": "something-else"})
        self.assertComparison("same", outside={NAME: KEY})
        self.assertComparison("different", {}, outside={NAME: PUBLIC})
        self.assertComparison("same", {".env": f"{NAME}={KEY}\n"}, outside={NAME: PUBLIC})  # another build shows it

    def test_the_env_file_of_the_backend_may_not_decide(self):
        env = {".env": f"SHARED={KEY}\n{NAME}=$SHARED\n"}
        with mock.patch.object(routing_setup, "dotenv_values", return_value={"SHARED": "x"}):
            self.assertComparison("same", env, outside={"SHARED": "something-else"})
            self.assertComparison("unverified", {".env": f"SHARED={PUBLIC}\n{NAME}=$SHARED\n"},
                                  outside={"SHARED": "something-else"})

    def test_every_mode_counts(self):
        key = (NAME + "={}\n").format
        for expected, files in (
            ("same", {".env": key(PUBLIC), ".env.production": key("$SHARED"), ".env.local": f"SHARED={KEY}\n"}),
            ("same", {".env": key(PUBLIC), ".env.development.local": key(KEY)}),
            ("different", {".env": key(KEY), ".env.local": key(PUBLIC)}),
            ("different", {".env": key(KEY), ".env.local": key("x"), ".env.production": key("y"),
                           ".env.production.local": key(PUBLIC)}),
            ("different", {".env": key(PUBLIC), ".env.example": key(KEY)}),
            ("unverified", {".env.development": key(PUBLIC)}),  # nothing for the published one
            ("unverified", {".env": key(PUBLIC), ".env.production.local": key("")}),
        ):
            with self.subTest(files):
                self.assertComparison(expected, files)

    def test_further_modes_are_examined_only_if_they_are_named(self):
        inside = {".env": f"{NAME}={PUBLIC}\n", ".env.staging": f"{NAME}={KEY}\n"}
        outside = {"vite.config.mjs": "export default { envDir: '../settings' }",
                   **{f"../settings/{name}": text for name, text in inside.items()}}
        for files in (inside, outside):
            with self.subTest(list(files)):
                text = self.run_check(files, modes=["staging"])[1]
                self.assertRegex(text, r"MISSING .*Found in: staging \(vite build --mode staging\)\.")
                text = self.run_check(files)[1]
                self.assertRegex(text, r"ok .*for: development \(vite\), production \(vite build\)\. No other mode or place")
                self.assertNotIn("staging", text)
                text = self.run_check({**files, next(name for name in files if name.endswith("staging")): ""},
                                      modes=["staging", "staging", "production"])[1]
                self.assertRegex(text, r"ok .*production \(vite build\), staging \(vite build --mode staging\)\. No other")
        # "local" is no mode for Vite. The others are clear, but not everything that was asked for.
        self.assertRegex(self.run_check(modes=["local"])[1], r"UNVERIFIED.* for: local \(vite build --mode local\)\.")
        self.assertComparison("same", {".env": f"{NAME}={KEY}\n"}, modes=["local"])

    def test_each_command_has_its_own_node_env(self):
        env = {".env": f"{NAME}={PUBLIC}\nPRIVATE_KEY={KEY}\n"}
        config = "export default { envPrefix: process.env.NODE_ENV === '%s' ? ['VITE_', 'PRIVATE_'] : 'VITE_' }"
        for node_env, target, modes in (("production", r"production \(vite build\)\.", ()),
                                        ("development", r"development \(vite\)\.", ()),
                                        ("production", r"production \(vite build\), staging", ("staging",))):
            with self.subTest(node_env, modes=modes):
                text = self.run_check({**env, "vite.config.mjs": config % node_env}, modes=modes)[1]
                self.assertRegex(text, f"MISSING .*Found in: {target}")
        # One that is set in the environment counts for both, as in Vite.
        text = self.run_check({**env, "vite.config.mjs": config % "development"}, outside={"NODE_ENV": "development"})[1]
        self.assertRegex(text, r"Found in: development \(vite\), production")

    def test_a_config_that_chooses_another_mode_is_not_the_intended_build(self):
        self.assertComparison("unverified", {".env": f"{NAME}={PUBLIC}\n", "vite.config.mjs": "export default { mode: 'x' }"})

    def test_the_configuration_of_this_project(self):
        frontend = settings.BASE_DIR.parent / "frontend"
        scripts = json.loads((frontend / "package.json").read_text())["scripts"]
        self.assertEqual((scripts["dev"], scripts["build"]), ("vite", "tsc -b && vite build"))  # what is examined
        config = {"vite.config.ts": (frontend / "vite.config.ts").read_text(), "package.json": '{"type": "module"}'}
        api = "VITE_API_BASE_URL=http://127.0.0.1:8000\n"
        for expected, env in (("different", f"{api}{NAME}={PUBLIC}\n"), ("same", f"{api}{NAME}={KEY}\n"),
                              ("unverified", api), ("same", f"{NAME}={KEY}\n")):
            with self.subTest(expected):
                self.assertComparison(expected, {**config, ".env.local": env})
        # A production build needs the address of the API. Development does not.
        self.assertRegex(self.run_check({**config, ".env.local": f"{NAME}={PUBLIC}\n"})[1],
                         r"UNVERIFIED.* for: production \(vite build\)\.")

    def test_the_config_of_vite_counts(self):
        env = {".env": f"{NAME}={PUBLIC}\nOWN_KEY={KEY}\n"}
        for expected, config in (
            ("same", "export default { envPrefix: ['VITE_', 'OWN_'] }"),
            ("same", f"export default {{ define: {{ __KEY__: JSON.stringify('{KEY}') }} }}"),
            ("unverified", f"export default {{ define: {{ 'import.meta.env.{NAME}': '\"x\"' }} }}"),
            ("unverified", "export default { envDir: './elsewhere' }"),
            ("unverified", f"throw new Error('{PUBLIC}')"),
            ("different", f"console.log('{PUBLIC}'); export default {{}}"),
        ):
            with self.subTest(config):
                self.assertComparison(expected, {**env, "vite.config.mjs": config})
        self.assertComparison("same", {".env": f"{NAME}={KEY}\n", "vite.config.mjs": "throw new Error('x')"})

    def test_only_a_person_knows_where_the_frontend_is_built(self):
        self.assertComparison("unverified", built_here=False)
        self.assertComparison("same", {".env": f"{NAME}={KEY}\n"}, built_here=False)

    def test_a_debugging_environment_shows_nothing(self):
        self.assertComparison("different", outside={"DEBUG": "vite:*", "NODE_OPTIONS": "--no-such-option"})
