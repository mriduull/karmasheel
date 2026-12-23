"""Offline tests of the dependency audit and its Pillow exception.

    python -m unittest discover -s scripts

Stdlib only, and no network: the answers of OSV and PyPI are replaced. MODULE
and NATIVE stand for the real names in the samples, because the guard also reads this file.
"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_dependencies as audit  # noqa: E402
import imagemath_guard as guard  # noqa: E402

NAME, NATIVE = guard.MODULES
CVE, GHSA = "CVE-2026-137940", "GHSA-rr9w-vmjp-9cg9"
WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def sample(text):
    return text.replace("MODULE", NAME).replace("NATIVE", NATIVE)


class SourceTests(unittest.TestCase):
    def assert_uses(self, samples, expected):
        for text in samples:
            with self.subTest(text):
                self.assertEqual(guard.uses_in_source(sample(text).encode()), expected)

    def test_direct_and_aliased_imports(self):
        self.assert_uses(
            [
                "import PIL.MODULE",
                "import PIL.MODULE as m",
                "import os, PIL.MODULE as m",
                "from PIL import MODULE",
                "from PIL import MODULE as m",
                "from PIL import Image, MODULE as m",
                "from PIL.MODULE import lambda_eval",
                "from PIL.MODULE import lambda_eval as e",
                "from .compat import MODULE",
                "from PIL import NATIVE",
                "import PIL; PIL.MODULE.lambda_eval(f)",
                "def f():  from PIL import MODULE",
            ],
            [1],
        )

    def test_recognizable_dynamic_imports(self):
        self.assert_uses(
            [
                "import_module('PIL.MODULE')",
                "importlib.import_module('.MODULE', 'PIL')",
                "load('PIL.MODULE')",
                "__import__('PIL.MODULE')",
                "__import__('PIL', fromlist=['MODULE'])",
                "getattr(PIL, 'MODULE')",
                "name = 'PIL.' + 'Image' + 'Math'",
                "name = 'PIL.Image' 'Math'",
                "name = f'{package}.MODULE'",
                "import_module(f'PIL.{name}')",
                "import_module('PIL.' + name)",
                "import_module('PIL.%s' % name)",
                "import_module('PIL.{}'.format(name))",
                "import_module('.' + name, 'PIL')",
                "import_module(f'.{name}', package='PIL')",
                "exec('from PIL import MODULE')",
                "entry = 'PIL.MODULE:lambda_eval'",
            ],
            [1],
        )

    def test_text_and_other_modules_are_not_a_use(self):
        self.assert_uses(
            [
                "# from PIL import MODULE",
                "'''Never use PIL.MODULE.'''",
                "def f():\n    '''from PIL import MODULE'''",
                "reason = 'approved, MODULE is never used'",
                "from PIL import Image, ImageOps",
                "import PIL.Image",
                "MODULESmall = 1",
                "import_module(f'plugins.{name}')",
                "import_module('.' + name, 'plugins')",
            ],
            [],
        )

    def test_reports_the_line(self):
        source = sample("import os\n\nfrom PIL import MODULE\n").encode()
        self.assertEqual(guard.uses_in_source(source), [3])

    def test_unparsable_source_that_mentions_pillow_is_an_error(self):
        for text in ("from PIL import (", "print 'MODULE'", "MODULE\0"):
            with self.subTest(text), self.assertRaises(guard.InspectionError):
                guard.uses_in_source(sample(text).encode())
        self.assertEqual(guard.uses_in_source(b"print 'unrelated'"), [])


class SearchTests(unittest.TestCase):
    """A small repository and site-packages folder on disk."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.repository, self.packages = root / "repository", root / "site-packages"
        self.write(self.repository / "backend" / "app.py", "from PIL import Image\n")
        self.write(self.packages / "PIL" / f"{NAME}.py", "from . import NATIVE\n")
        self.write(self.packages / "PIL" / f"{NATIVE}.cpython-312.so", "PyInit_NATIVE")
        self.write(self.packages / "PIL" / "Image.py", "")

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sample(text))
        return path

    def find(self, *more):
        return guard.find_uses(self.repository, [str(self.packages), *more])

    def test_pillows_own_module_is_not_a_use(self):
        self.assertEqual(self.find(), [])

    def test_use_in_the_repository(self):
        path = self.write(self.repository / "backend" / "x.py", "\nimport PIL.MODULE as m\n")
        self.assertEqual(self.find(), [f"{path}:2"])

    def test_use_in_an_installed_package(self):
        path = self.write(self.packages / "other" / "x.py", "from PIL import MODULE")
        self.assertEqual(self.find(), [f"{path}:1"])

    def test_use_elsewhere_in_pillow(self):
        path = self.write(self.packages / "PIL" / "ImageNew.py", "from . import MODULE")
        self.assertEqual(self.find(), [f"{path}:1"])

    def test_the_same_file_name_elsewhere_is_searched(self):
        path = self.write(self.repository / "PIL" / f"{NAME}.py", "from PIL import MODULE")
        self.assertEqual(self.find(), [f"{path}:1"])

    def test_compiled_code_and_pth_files(self):
        for name in ("a.so", "liba.so.1", "a.pyd", "a.pyc", "a.pth"):
            with self.subTest(name):
                path = self.write(self.packages / name, "\1import PIL.MODULE\2")
                self.assertEqual(self.find(), [f"{path} (compiled or .pth)"])
                path.unlink()

    def test_linked_folder_is_searched(self):
        path = self.write(self.repository.parent / "elsewhere" / "x.py", "import PIL.MODULE")
        (self.packages / "linked").symlink_to(path.parent)
        self.assertEqual(self.find(), [f"{self.packages}/linked/x.py:1"])

    def test_text_caches_and_other_environments_are_not_searched(self):
        self.write(self.packages / "pillow.dist-info" / "RECORD", "PIL/MODULE.py")
        self.write(self.repository / "docs" / "a.md", "from PIL import MODULE")
        self.write(self.repository / "__pycache__" / "a.pyc", "MODULE")
        self.write(self.repository / "venv" / "pyvenv.cfg", "")
        self.write(self.repository / "venv" / "lib" / "x.py", "import PIL.MODULE")
        self.assertEqual(self.find(), [])

    def assert_incomplete(self, *more):
        with self.assertRaises(guard.InspectionError):
            self.find(*more)

    def test_unreadable_file(self):
        (self.packages / "broken.py").symlink_to(self.packages / "missing.py")
        self.assert_incomplete()

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "Permissions are not enforced")
    def test_unreadable_folder(self):
        folder = self.packages / "closed"
        folder.mkdir()
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        self.assert_incomplete()

    def test_unparsable_file(self):
        self.write(self.packages / "old.py", "print 'PIL'")
        self.assert_incomplete()

    def test_archive_on_the_search_path(self):
        self.assert_incomplete(str(self.write(self.packages / "code.zip", "")))

    def test_editable_install(self):
        info = self.packages / "local-1.0.dist-info"
        self.write(info / "METADATA", "Name: local\nVersion: 1.0\n")
        self.write(info / "direct_url.json", '{"url": "", "dir_info": {"editable": true}}')
        self.assert_incomplete()

    def test_missing_pillow_or_repository(self):
        (self.packages / "PIL" / f"{NAME}.py").unlink()
        self.assert_incomplete()
        with self.assertRaises(guard.InspectionError):
            guard.find_uses(self.repository / "missing", [str(self.packages)])


class AuditTests(unittest.TestCase):
    """The whole audit, with the services replaced."""

    def run_audit(self, *, version="13.0.0", newest=None, fixed=None, uses=(), packages=None,
                  affects_newest=False, advisories=None, today=date(2026, 12, 24), approval=None,
                 changed=False):
        installed = packages or {"pillow": version}
        event = {"fixed": fixed} if fixed else {"last_affected": "13.0.0"}
        advisory = {
            "id": GHSA,
            "aliases": [CVE],
            "affected": [
                {
                    "package": {"name": name, "ecosystem": "PyPI"},
                    "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, event]}],
                }
                for name in installed
            ],
        }
        key = ("pillow", "13.0.0", CVE)
        approval = (approval or audit.ACCEPTED[key])._replace(
            advisory_digest="" if changed else audit.advisory_digest(advisory)
        )
        advisories = advisories or {GHSA: advisory}

        def request(path, body=None, api=audit.API):
            if api == audit.PYPI:
                self.assertEqual(path, "pillow/json")
                return {"info": {"version": newest or version}}
            if path != "querybatch":
                return advisories[path.removeprefix("vulns/")]
            return {
                "results": [
                    {"vulns": [{"id": found} for found in advisories]}
                    if query["version"] == installed.get(query["package"]["name"]) or affects_newest
                    else {}
                    for query in body["queries"]
                ]
            }

        search = {"side_effect": uses} if isinstance(uses, Exception) else {"return_value": uses}
        output = io.StringIO()
        with (
            mock.patch.object(audit, "installed_packages", return_value=installed),
            mock.patch.object(audit, "request", request),
            mock.patch.object(audit, "utc_today", return_value=today),
            mock.patch.dict(audit.ACCEPTED, {key: approval}),
            mock.patch.object(guard, "find_uses", **search) as self.search,
            contextlib.redirect_stdout(output),
        ):
            code = audit.main()
        return code, output.getvalue()

    def assert_refused(self, text, **options):
        code, output = self.run_audit(**options)
        self.assertEqual(code, 1)
        self.assertIn("VULNERABLE: ", output)
        self.assertNotIn("ACCEPTED: ", output)
        self.assertIn(text, output)

    def test_valid_exception(self):
        code, output = self.run_audit()
        self.assertEqual(code, 0)
        self.assertIn(f"ACCEPTED: pillow 13.0.0 {CVE}", output)
        self.search.assert_called_once_with()

    def test_approved_dates(self):
        (approval,) = audit.ACCEPTED.values()
        self.assertEqual(approval.reviewed, date(2026, 12, 23))
        self.assertEqual(approval.review_by, date(2027, 1, 22))

    def test_no_warning_before_the_last_seven_days(self):
        for today in (date(2026, 12, 23), date(2027, 1, 15)):
            with self.subTest(today):
                code, output = self.run_audit(today=today)
                self.assertEqual(code, 0)
                self.assertNotIn("WARNING", output)

    def test_warning_in_the_last_seven_days(self):
        for today, days in ((date(2027, 1, 16), 7), (date(2027, 1, 21), 2), (date(2027, 1, 22), 1)):
            with self.subTest(today):
                code, output = self.run_audit(today=today)
                self.assertEqual(code, 0)
                self.assertIn("ACCEPTED: pillow", output)
                self.assertIn(f"by 2027-01-22 (UTC), {days} day(s) left", output)

    def test_refused_after_the_deadline(self):
        for today in (date(2027, 1, 23), date(2028, 1, 1)):
            self.assert_refused("deadline 2027-01-22 (UTC) has passed", today=today)

    def test_refused_when_the_clock_is_before_the_review(self):
        self.assert_refused("after today's date", today=date(2026, 12, 22))

    def test_an_interval_over_thirty_days_is_refused(self):
        approval = next(iter(audit.ACCEPTED.values()))
        for days in (31, 365, 0, -1):
            deadline = approval.reviewed + timedelta(days)
            with self.subTest(days):
                self.assert_refused(
                    "must be 1 to 30 days", approval=approval._replace(review_by=deadline),
                    today=approval.reviewed,
                )

    def test_the_day_changes_at_midnight_utc(self):
        for moment, day in (
            ("2027-01-22T23:59:59+00:00", date(2027, 1, 22)),
            ("2027-01-23T00:00:00+00:00", date(2027, 1, 23)),
            ("2027-01-23T05:44:59+05:45", date(2027, 1, 22)),
        ):
            with self.subTest(moment), mock.patch.object(audit, "datetime") as clock:
                clock.now.side_effect = datetime.fromisoformat(moment).astimezone
                self.assertEqual(audit.utc_today(), day)
                clock.now.assert_called_once_with(timezone.utc)

    def test_valid_dates_do_not_override_other_conditions(self):
        for today in (date(2026, 12, 24), date(2027, 1, 22)):
            for options in (
                {"uses": ["app.py:3"]},
                {"uses": guard.InspectionError("cannot read x")},
                {"fixed": "13.0.1"},
                {"newest": "13.0.1"},
                {"version": "12.3.0"},
            ):
                with self.subTest(today=today, options=options):
                    self.assert_refused("VULNERABLE: pillow", today=today, **options)

    def test_every_reason_is_reported(self):
        code, output = self.run_audit(today=date(2027, 1, 23), fixed="13.0.1", uses=["app.py:3"])
        self.assertEqual(code, 1)
        for text in ("has passed", "fixed version is released", "used in app.py:3"):
            self.assertIn(text, output)

    def test_a_changed_advisory_is_a_warning(self):
        code, output = self.run_audit(changed=True)
        self.assertEqual(code, 0)
        self.assertIn("WARNING: the advisory changed since the review", output)

    def test_the_digest_covers_severity_scope_and_description(self):
        advisory = {
            "modified": "1", "severity": [1], "summary": "s", "details": "d",
            "affected": [{"package": {"name": "pillow"}, "ranges": [1], "versions": ["1"]}],
        }
        digest = audit.advisory_digest(advisory)
        self.assertEqual(audit.advisory_digest({**advisory, "modified": "2"}), digest)
        for change in (
            {"severity": [2]}, {"summary": "x"}, {"details": "x"}, {"affected": []},
            {"database_specific": {"severity": "HIGH"}},
        ):
            with self.subTest(change):
                self.assertNotEqual(audit.advisory_digest({**advisory, **change}), digest)

    def test_warnings_are_annotations_on_github(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            _, output = self.run_audit(today=date(2027, 1, 22))
        self.assertIn("\n::warning title=Security exception::pillow 13.0.0: must be", output)

    def test_use_is_refused(self):
        self.assert_refused("used in app.py:3", uses=["app.py:3"])

    def test_every_use_is_counted(self):
        self.assert_refused("refused: 5 more", uses=["x"] * (audit.MAX_PROBLEMS + 5))

    def test_incomplete_search_is_refused(self):
        self.assert_refused("incomplete: cannot read x", uses=guard.InspectionError("cannot read x"))

    def test_unexpected_search_error_stops_the_audit(self):
        with self.assertRaises(RuntimeError):
            self.run_audit(uses=RuntimeError())

    def test_fixed_version_is_refused(self):
        self.assert_refused("Fixed in: 13.0.1", fixed="13.0.1")

    def test_newer_release_that_is_not_affected_is_refused(self):
        self.assert_refused("13.0.1 is released and not listed as affected", newest="13.0.1")

    def test_newer_release_that_is_affected_keeps_the_exception(self):
        self.assertEqual(self.run_audit(newest="13.0.1", affects_newest=True)[0], 0)

    def test_other_version_or_package_is_refused(self):
        self.assert_refused("pillow 12.3.0", version="12.3.0")
        self.assert_refused("pillow-simd 13.0.0", packages={"pillow-simd": "13.0.0"})

    def test_other_advisory_is_refused(self):
        other = {"id": "GHSA-other", "aliases": ["CVE-2026-1"], "affected": []}
        self.assert_refused("CVE-2026-1", advisories={"GHSA-other": other})

    def test_unrelated_vulnerability_beside_the_exception(self):
        code, output = self.run_audit(packages={"pillow": "13.0.0", "django": "6.0.8"})
        self.assertEqual(code, 1)
        self.assertIn("ACCEPTED: pillow", output)
        self.assertIn("VULNERABLE: django", output)

    def test_service_failures_stop_the_audit(self):
        error = urllib.error.URLError("unreachable")
        with (
            mock.patch.object(audit, "installed_packages", return_value={"pillow": "13.0.0"}),
            mock.patch("urllib.request.urlopen", side_effect=error),
        ):
            with self.assertRaises(urllib.error.URLError):
                audit.main()
            with self.assertRaises(urllib.error.URLError):
                audit.newer_release_without("pillow", "13.0.0", {CVE})
        with (
            mock.patch.object(audit, "installed_packages", return_value={"pillow": "13.0.0"}),
            mock.patch.object(audit, "request", return_value={"results": []}),
            self.assertRaises(SystemExit) as stopped,
        ):
            audit.main()
        self.assertTrue(stopped.exception.code)


class WorkflowTests(unittest.TestCase):
    """pip-audit ignores the advisory without conditions, so CI must also run our audit."""

    def test_every_job_that_ignores_an_advisory_runs_the_guarded_audit_first(self):
        text = WORKFLOW.read_text()
        jobs = re.split(r"(?m)^  (?=[\w-]+:$)", text.split("\njobs:\n", 1)[1])
        ignoring = [job for job in jobs if "--ignore-vuln" in job]
        self.assertEqual(
            [job.split(":")[0] for job in ignoring], ["backend", "backend-embeddings"]
        )
        accepted = {advisory for _, _, advisory in audit.ACCEPTED}
        for job in ignoring:
            steps = re.split(r"(?m)^      - ", job)
            runs = [i for i, step in enumerate(steps) if "scripts/audit_dependencies.py" in step]
            ignores = [i for i, step in enumerate(steps) if "--ignore-vuln" in step]
            self.assertEqual(len(runs), 1)
            self.assertLess(runs[0], min(ignores))
            self.assertRegex(steps[runs[0]], r"run: python scripts/audit_dependencies\.py\s*(#|$)")
            for step in (steps[runs[0]], *(steps[i] for i in ignores)):
                self.assertNotRegex(step, r"(?m)^\s+if:|\|\|")
            self.assertNotIn("continue-on-error", job)
            self.assertLessEqual(set(re.findall(r"--ignore-vuln[ =](\S+)", job)), accepted)


if __name__ == "__main__":
    unittest.main()
