"""Offline tests of the dependency audit and its Pillow exception.

    python -m unittest discover -s scripts

Stdlib only, and no network: the answers of OSV and PyPI are replaced. MODULE
and NATIVE stand for the real names in the samples, because the guard also reads this file.
"""

import base64
import contextlib
import hashlib
import io
import json
import os
import py_compile
import re
import subprocess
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
REAL_FINGERPRINTS = guard.FINGERPRINTS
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

    def test_code_in_byte_strings(self):
        self.assert_uses(
            [
                "exec(b'from PIL import MODULE')",
                "exec(b'from PIL ' b'import MODULE')",
                "exec(b'from PIL import ' + b'Image' + b'Math')",
                "exec(compile(b'import PIL.MODULE as m', 'x', 'exec'))",
                "import_module(b'PIL.MODULE'.decode())",
                "import_module((b'PIL.' + name).decode())",
                "exec(b'\\xff import MODULE')",
            ],
            [1],
        )
        self.assert_uses(["reason = b'approved, MODULE is never used'", "PIL = b'\\xff'"], [])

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
        self.own = [
            self.write(self.packages / "PIL" / f"{NAME}.py", "from . import NATIVE\n"),
            self.write(self.packages / "PIL" / f"{NATIVE}.cpython-312-x86.so", "PyInit_NATIVE"),
        ]
        self.write(self.packages / "PIL" / "Image.py", "")
        self.info = self.packages / "pillow-13.0.0.dist-info"
        self.write(self.info / "METADATA", "Name: pillow\nVersion: 13.0.0\n")
        self.record(self.own)
        self.trusted = root / "fingerprints.json"
        self.trust(self.own)
        patch = mock.patch.object(guard, "FINGERPRINTS", self.trusted)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sample(text))
        return path

    def record(self, files, digest=None):
        """Write the installed package's list of files and checksums."""

        lines = []
        for file in files:
            value = base64.urlsafe_b64encode(hashlib.sha256(file.read_bytes()).digest())
            value = value.decode().rstrip("=") if digest is None else digest
            name = file.relative_to(self.packages).as_posix()
            lines.append(f"{name},{value and 'sha256=' + value},{file.stat().st_size}\n")
        self.write(self.info / "RECORD", "".join(lines))

    def trust(self, *wheels, version="13.0.0"):
        """Stand-in for the reviewed fingerprints of official wheels."""

        self.write(self.trusted, json.dumps({"version": version, "wheels": [
            {
                "filename": f"wheel-{number}.whl",
                "files": {
                    file.relative_to(self.packages).as_posix():
                        hashlib.sha256(file.read_bytes()).hexdigest()
                    for file in files
                },
            }
            for number, files in enumerate(wheels)
        ]}))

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

    def test_other_text_files_are_not_searched(self):
        self.write(self.repository / "docs" / "a.md", "from PIL import MODULE")
        self.assertEqual(self.find(), [])

    def test_no_folder_name_or_marker_file_hides_code(self):
        for root in (self.repository / "backend", self.packages / "pkg"):
            for folder in ("node_modules", "__pycache__", ".git", "marked", "marked/lib"):
                with self.subTest(root=root.name, folder=folder):
                    marker = self.write(root / "marked" / "pyvenv.cfg", "home = /usr/bin\n")
                    code = self.write(root / folder / "x.py", "from PIL import MODULE")
                    library = self.write(root / folder / "y.so", "MODULE")
                    self.assertEqual(
                        sorted(self.find()), [f"{code}:1", f"{library} (compiled or .pth)"]
                    )
                    for file in (marker, code, library):
                        file.unlink()

    def make_environment(self, root):
        self.write(root / "pyvenv.cfg", "home = /usr/bin\nversion = 3.12.3\n")
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "python").symlink_to(sys.executable)
        return self.write(root / "lib/python3.12/site-packages/x.py", "import PIL.MODULE")

    def git(self, *command):
        subprocess.run(["git", "-C", str(self.repository), *command], check=True, capture_output=True)

    def test_a_real_untracked_environment_is_left_out_and_reported(self):
        code = self.make_environment(self.repository / "backend" / "env")
        self.assertEqual(self.find(), [f"{code}:1"])  # not a Git repository, so unverified
        self.git("init", "-q")
        left_out = []
        self.assertEqual(guard.find_uses(self.repository, [str(self.packages)], left_out), [])
        self.assertEqual(left_out, [self.repository / "backend" / "env"])
        self.git("add", "-f", str(code))
        self.assertEqual(self.find(), [f"{code}:1"])

    def test_the_running_environment_is_searched(self):
        self.git("init", "-q")
        code = self.make_environment(self.repository / "env")
        with mock.patch.object(sys, "prefix", str(self.repository / "env")):
            self.assertEqual(self.find(), [f"{code}:1"])

    def test_git_settings_of_a_hook_do_not_hide_tracked_files(self):
        code = self.make_environment(self.repository / "env")
        self.git("init", "-q")
        self.git("add", "-f", str(code))
        other = self.repository.parent / "other"
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
            self.assertEqual(self.find(), [f"{code}:1"])

    def test_a_nested_repository_does_not_hide_tracked_files(self):
        code = self.make_environment(self.repository / "env")
        self.git("init", "-q")
        self.git("add", "-f", str(code))
        subprocess.run(["git", "init", "-q", str(self.repository / "env")], check=True)
        self.assertEqual(self.find(), [f"{code}:1"])

    def test_an_environment_without_python_or_packages_is_searched(self):
        for missing in ("bin/python", "lib"):
            with self.subTest(missing):
                root = self.repository / missing.replace("/", "-")
                self.make_environment(root)
                self.git("init", "-q")
                (root / missing).rename(root / "moved")
                self.write(root / "y.py", "import PIL.MODULE")
                self.assertIn(f"{root}/y.py:1", self.find())

    def test_an_environment_inside_an_installed_package_is_searched(self):
        self.git("init", "-q")
        code = self.make_environment(self.packages / "pkg" / "env")
        self.assertEqual(self.find(), [f"{code}:1"])

    def test_an_environment_around_the_searched_packages_does_not_hide_them(self):
        self.packages = self.packages.rename(self.repository / "packages")
        self.own = [self.packages / file.relative_to(file.parents[1]) for file in self.own]
        self.git("init", "-q")
        code = self.make_environment(self.packages / "pkg" / "env")
        self.assertEqual(self.find(), [f"{code}:1"])

    def compile(self, source):
        """The file that Python itself caches."""

        return Path(py_compile.compile(str(source), doraise=True))

    def test_cached_code_that_matches_its_source_is_not_a_use(self):
        source = self.write(self.repository / "a.py", "TEXT = 'MODULE is never used'\n")
        self.compile(source)
        for file in self.own[:1]:
            self.compile(file)
        self.assertEqual(self.find(), [])

    def test_cached_code_that_differs_from_its_source(self):
        source = self.write(self.repository / "a.py", "from PIL import MODULE\n")
        cached = self.compile(source)
        for text in ("", "TEXT = 'MODULE is never used'"):
            with self.subTest(text):
                self.write(source, text)
                self.assertEqual(self.find(), [f"{cached} ({guard.OUTDATED})"])
        source.unlink()
        self.assertEqual(self.find(), [f"{cached} (compiled or .pth)"])
        cached.write_bytes(cached.read_bytes()[:40] + NAME.encode())
        self.write(source, "TEXT = 1")
        self.assertEqual(len(self.find()), 1)

    def test_changed_cache_of_pillows_own_module(self):
        cached = self.compile(self.own[0])
        cached.write_bytes(self.compile(self.write(self.repository / "a.py", "import PIL.MODULE")).read_bytes())
        self.assertIn(f"{cached} ({guard.OUTDATED})", self.find())

    def test_only_the_listed_pillow_files_are_exempt(self):
        path = self.write(self.packages / "PIL" / f"{NATIVE}.py", "from PIL import MODULE")
        self.assertEqual(self.find(), [f"{path}:1"])
        self.record([*self.own, path])
        self.assertEqual(self.find(), [f"{path}:1"])

    def test_another_pil_on_the_search_path(self):
        for name in ("PIL/__init__.py", f"PIL/{NAME}.py", "PIL.py", "PIL/x.txt"):
            with self.subTest(name):
                other = self.repository.parent / name.replace("/", "-")
                self.write(other / name, "")
                self.assert_incomplete(str(other))

    def test_a_folder_named_pil_does_not_stand_for_pillow(self):
        (self.info / "METADATA").unlink()
        (self.info / "RECORD").unlink()
        self.info.rmdir()
        self.assert_incomplete()

    def test_changed_or_unverifiable_pillow_files(self):
        self.write(self.own[0], "import os")
        self.assert_incomplete()
        self.write(self.own[0], "from . import NATIVE\n")
        self.assertEqual(self.find(), [])
        for files, digest in ((self.own, ""), (self.own, "AAAA"), (self.own[:1], None), ([], None)):
            with self.subTest(files=len(files), digest=digest):
                self.record(files, digest)
                self.assert_incomplete()
        (self.info / "RECORD").unlink()
        self.assert_incomplete()

    def test_fabricated_pillow_with_matching_checksums(self):
        """A fake package also supplies its own list of checksums."""

        for file in self.own:
            with self.subTest(file.name):
                original = file.read_bytes()
                file.write_bytes(b"import os  # not from Pillow")
                self.record(self.own)
                self.assert_incomplete(message="differs from the official Pillow wheel")
                file.write_bytes(original)
                self.record(self.own)
                self.assertEqual(self.find(), [])

    def test_fabricated_pillow_against_the_real_fingerprints(self):
        self.own[1] = self.own[1].rename(
            self.own[1].with_name(f"{NATIVE}.cpython-312-x86_64-linux-gnu.so")
        )
        self.record(self.own)
        with mock.patch.object(guard, "FINGERPRINTS", REAL_FINGERPRINTS):
            self.assert_incomplete(message="differs from the official Pillow wheel")

    def test_build_of_pillow_without_fingerprints(self):
        self.own[1] = self.own[1].rename(self.own[1].with_name(f"{NATIVE}.cp312-win_amd64.pyd"))
        self.record(self.own)
        self.assert_incomplete(message="no trusted fingerprints for this build")
        self.trust()
        self.assert_incomplete(message="reviewed wheels: none")

    def test_files_of_two_wheels_are_not_combined(self):
        wheels = []
        for text in ("first", "second"):
            for file in self.own:
                self.write(file, text)
            self.trust(self.own)
            wheels += json.loads(self.trusted.read_text())["wheels"]
        self.write(self.trusted, json.dumps({"version": "13.0.0", "wheels": wheels}))
        self.record(self.own)
        self.assertEqual(self.find(), [])
        self.write(self.own[0], "first")
        self.record(self.own)
        self.assert_incomplete(message="differs from the official Pillow wheel")

    def test_other_version_of_pillow(self):
        self.trust(self.own, version="13.0.1")
        self.assert_incomplete(message="no trusted fingerprints for Pillow 13.0.0")

    def test_unusable_fingerprints(self):
        for text in ("", "[]", "{}", '{"version": "13.0.0"}', '{"version": "13.0.0", "wheels": [1]}'):
            with self.subTest(text):
                self.write(self.trusted, text)
                self.assert_incomplete(message="cannot read the trusted fingerprints")
        self.trusted.unlink()
        self.assert_incomplete(message="cannot read the trusted fingerprints")

    def test_two_pillow_installations(self):
        self.write(self.packages / "Pillow-12.0.0.dist-info" / "METADATA", "Name: Pillow\nVersion: 12.0.0\n")
        self.assert_incomplete()

    def assert_incomplete(self, *more, message=""):
        with self.assertRaisesRegex(guard.InspectionError, message):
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
        self.search.assert_called_once_with(left_out=[])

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


class FingerprintTests(unittest.TestCase):
    """The reviewed fingerprints that are in version control."""

    def setUp(self):
        self.trusted = json.loads(REAL_FINGERPRINTS.read_text())

    def test_they_belong_to_the_accepted_release(self):
        versions = [version for package, version, _ in audit.ACCEPTED if package == "pillow"]
        self.assertEqual([self.trusted["version"]], versions)

    def test_every_wheel_has_its_origin_and_both_files(self):
        self.assertTrue(self.trusted["wheels"])
        for wheel in self.trusted["wheels"]:
            with self.subTest(wheel["filename"]):
                self.assertTrue(wheel["filename"].startswith(f"pillow-{self.trusted['version']}-"))
                self.assertTrue(wheel["url"].startswith("https://files.pythonhosted.org/"))
                self.assertTrue(wheel["url"].endswith("/" + wheel["filename"]))
                for digest in (wheel["sha256"], *wheel["files"].values()):
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")
                self.assertEqual(len(wheel["files"]), 2)
                for name in wheel["files"]:
                    self.assertRegex(name, guard.PILLOW_FILE)

    def test_the_platform_of_ci_is_covered(self):
        text = WORKFLOW.read_text()
        self.assertEqual(set(re.findall(r"runs-on: (.+)", text)), {"ubuntu-latest"})
        self.assertEqual(set(re.findall(r'python-version: "(.+)"', text)), {"3.12"})
        self.assertTrue(
            any(
                "-cp312-cp312-manylinux" in wheel["filename"] and "x86_64" in wheel["filename"]
                for wheel in self.trusted["wheels"]
            )
        )


def workflow_jobs():
    """{job: [step]} of ci.yml, each step with its text, name, id, if and run."""
    jobs = {}
    text = WORKFLOW.read_text().split("\njobs:\n", 1)[1]
    for job in re.split(r"(?m)^  (?=[\w-]+:$)", text)[1:]:
        steps = []
        for step in re.split(r"(?m)^      - ", job.split("    steps:\n", 1)[1])[1:]:
            # Comments between two steps belong to neither.
            step = re.sub(r"(?m)^ *#.*\n?", "", "        " + step)
            keys = {"text": step, "name": "", "id": "", "if": "", "run": ""}
            for key, value in re.findall(r"(?m)^        ([\w-]+):(.*(?:\n {9,}.*)*)", step):
                lines = [" ".join(line.split()) for line in value.strip().split("\n")]
                # "|" keeps the lines, which are separate commands. ">-" joins them.
                keys[key] = (
                    "\n".join(lines[1:])
                    if lines[0] == "|"
                    else " ".join(lines).removeprefix(">- ")
                )
            steps.append(keys)
        jobs[job.split(":")[0]] = steps
    return jobs


def simulate(steps, failing=(), cancelled_at=None):
    """Follow GitHub's rules: the outcome of each step, and whether the job fails.

    A step without a condition runs only while no step has failed. This does not run
    the steps, and it understands only the conditions that ci.yml uses.
    """
    outcomes, by_id, failed, cancelled = [], {}, False, False
    for step in steps:
        cancelled = cancelled or step is cancelled_at
        run = not failed and not cancelled
        if step["if"]:
            condition = re.fullmatch(r"\$\{\{ (.+) \}\}", step["if"])
            if not condition:
                raise AssertionError(f"unknown condition: {step['if']}")
            condition, run = condition[1], True
            for term in condition.split(" && "):
                if term == "!cancelled()":
                    run = run and not cancelled
                    continue
                name = re.fullmatch(r"steps\.(\w+)\.outcome == 'success'", term)
                if not name:
                    raise AssertionError(f"unknown condition: {term}")
                run = run and by_id.get(name[1]) == "success"
            # GitHub adds success() to a condition without a status function.
            if "cancelled()" not in condition:
                run = run and not failed
        outcome = "skipped" if not run else "failure" if step in failing else "success"
        failed = failed or outcome == "failure"
        outcomes.append(outcome)
        if step["id"]:
            by_id[step["id"]] = outcome
    return outcomes, failed


class WorkflowTests(unittest.TestCase):
    """The audits must run after failed tests, and nothing may hide a failure.

    pip-audit ignores the advisory without conditions, so it may only run after our
    own audit has checked them. These tests read ci.yml; they do not run it.

    They catch mistakes and simple ways to weaken a gate. They cannot catch every
    change that would, such as one to an action or to another file, so changes to
    ci.yml still need a review.
    """

    AUDITED = ("backend", "backend-embeddings")
    # The exact commands of the security gates. A pipe, "; true", a missing option or
    # a lower threshold makes them differ. Change them here only on purpose.
    COMMANDS = {
        "inventory": "python -m pip freeze --all | sed 's/+cpu$//' > \"$RUNNER_TEMP/installed.txt\"",
        "audit_tests": "python -m unittest discover -s scripts",
        "osv": "python scripts/audit_dependencies.py",
        "pip_audit": "python -m pip install pip-audit",
        "ignoring": (
            "python -m pip_audit --strict --disable-pip --no-deps "
            f"-r \"$RUNNER_TEMP/installed.txt\" --ignore-vuln {CVE}"
        ),
        "smoke": (
            "python manage.py check --deploy --fail-level ERROR\n"
            "python manage.py collectstatic --noinput\n"
            'python -c "from config.wsgi import application; assert application is not None"'
        ),
    }

    def setUp(self):
        self.jobs = workflow_jobs()

    def find(self, job, text):
        (step,) = [step for step in self.jobs[job] if text in step["run"]]
        return step

    def parts(self, job):
        """The steps that the scenarios refer to."""
        parts = {
            "install": self.find(job, "pip install -r requirements.txt"),
            "tests": self.find(job, "manage.py test"),
            "inventory": self.find(job, "pip freeze"),
            "audit_tests": self.find(job, "unittest discover -s scripts"),
            "osv": self.find(job, "scripts/audit_dependencies.py"),
            "pip_audit": self.find(job, "pip install pip-audit"),
            "ignoring": self.find(job, "--ignore-vuln"),
        }
        if job == "backend":
            parts["smoke"] = self.find(job, "check --deploy")
        return parts

    def assert_scenario(self, failing, skipped):
        """Only the named steps are skipped, and the job fails if a step does."""
        for job in self.AUDITED:
            parts = self.parts(job)
            with self.subTest(job=job, failing=failing):
                steps = self.jobs[job]
                outcomes, failed = simulate(steps, [parts[name] for name in failing])
                result = {
                    name: outcomes[steps.index(step)] for name, step in parts.items()
                }
                self.assertEqual(
                    {name for name, outcome in result.items() if outcome == "skipped"},
                    skipped & set(parts),
                )
                self.assertEqual(failed, bool(failing))

    def test_everything_succeeds(self):
        self.assert_scenario([], set())

    def test_failed_application_tests_skip_no_audit(self):
        self.assert_scenario(["tests"], set())

    def test_any_failed_check_between_installation_and_audit_skips_no_audit(self):
        for job in self.AUDITED:
            steps, parts = self.jobs[job], self.parts(job)
            first, last = steps.index(parts["install"]), steps.index(parts["inventory"])
            for step in steps[first + 1 : last]:
                with self.subTest(job=job, step=step["run"]):
                    outcomes, failed = simulate(steps, [step])
                    self.assertEqual(set(outcomes[last:]), {"success"})
                    self.assertTrue(failed)

    def test_failed_installation_skips_everything_that_needs_it(self):
        everything = set(self.parts("backend"))
        self.assert_scenario(["install"], everything - {"install"})

    def test_failed_inventory_skips_the_vulnerability_checks(self):
        self.assert_scenario(["inventory"], {"osv", "pip_audit", "ignoring"})

    def test_failed_verification_of_the_exception_never_ignores_the_advisory(self):
        self.assert_scenario(["audit_tests"], {"pip_audit", "ignoring"})
        # A refused exception, another vulnerability and an unreachable service.
        self.assert_scenario(["osv"], {"pip_audit", "ignoring"})
        self.assert_scenario(["tests", "osv"], {"pip_audit", "ignoring"})
        self.assert_scenario(["tests", "audit_tests", "osv"], {"pip_audit", "ignoring"})

    def test_failed_pip_audit_fails_the_job(self):
        self.assert_scenario(["pip_audit"], {"ignoring"})
        self.assert_scenario(["ignoring"], set())
        self.assert_scenario(["tests", "ignoring"], set())

    def test_nothing_starts_after_cancellation(self):
        for job, steps in self.jobs.items():
            for index, step in enumerate(steps):
                with self.subTest(job=job, step=index):
                    outcomes, _ = simulate(steps, cancelled_at=step)
                    self.assertEqual(set(outcomes[index:]), {"skipped"})

    def test_every_job_runs_without_a_condition(self):
        """A job that is skipped counts as passed on GitHub."""
        text = WORKFLOW.read_text().split("\njobs:\n", 1)[1]
        headers = {
            job.split(":")[0]: set(re.findall(r"(?m)^    ([\w-]+):", job))
            for job in re.split(r"(?m)^  (?=[\w-]+:$)", text)[1:]
        }
        self.assertEqual(
            list(headers), ["backend", "backend-embeddings", "backend-postgres", "frontend"]
        )
        for job, keys in headers.items():
            with self.subTest(job):
                # Neither "if" nor "needs", which also skips a job.
                self.assertLessEqual(
                    keys,
                    {"runs-on", "timeout-minutes", "env", "services", "defaults", "steps"},
                )
                if job in self.AUDITED:
                    # "defaults" can replace the shell that stops at the first error.
                    self.assertNotIn("defaults", keys)
        self.assertNotRegex(WORKFLOW.read_text(), r"(?m)^defaults:")

    def test_security_gates_run_exactly_the_reviewed_commands(self):
        for job in self.AUDITED:
            for name, step in self.parts(job).items():
                if name not in self.COMMANDS:
                    continue
                with self.subTest(job=job, step=name):
                    self.assertEqual(step["run"], self.COMMANDS[name])
                    # GitHub uses pipefail only where bash is named, and the package
                    # list has a pipe. Any other shell might ignore errors.
                    shell = step.get("shell", "").split(" #")[0]
                    self.assertEqual(shell, "bash" if name == "inventory" else "")

    def test_the_smoke_test_uses_production_settings(self):
        self.assertIn('DJANGO_DEBUG: "False"', self.parts("backend")["smoke"]["text"])

    def test_no_common_way_of_hiding_a_failure_is_used(self):
        text = WORKFLOW.read_text()
        for hiding in ("continue-on-error", "always()", "failure()", "||", "set +e", "exit 0"):
            self.assertNotIn(hiding, text)
        for job, steps in self.jobs.items():
            for step in steps:
                with self.subTest(job=job, step=step["run"] or step["text"]):
                    # Fails if a step can fail without failing its job.
                    self.assertTrue(simulate(steps, [step])[1])

    def test_every_job_that_ignores_an_advisory_runs_the_guarded_audit_first(self):
        ignoring = [
            job
            for job, steps in self.jobs.items()
            if any("--ignore-vuln" in step["text"] for step in steps)
        ]
        self.assertEqual(ignoring, list(self.AUDITED))
        self.assertEqual(WORKFLOW.read_text().count("--ignore-vuln"), len(ignoring))
        accepted = {advisory for _, _, advisory in audit.ACCEPTED}
        for job in ignoring:
            steps, parts = self.jobs[job], self.parts(job)
            order = [steps.index(parts[name]) for name in ("audit_tests", "osv", "ignoring")]
            self.assertEqual(order, sorted(order))
            # Named directly, not only through another step.
            for name in ("inventory", "audit_tests", "osv"):
                self.assertEqual(parts[name]["id"], name)
                self.assertIn(
                    f"steps.{name}.outcome == 'success'", parts["ignoring"]["if"]
                )
            ignored = re.findall(r"--ignore-vuln[ =](\S+)", parts["ignoring"]["run"])
            self.assertEqual(len(ignored), 1)
            self.assertLessEqual(set(ignored), accepted)

    def test_every_backend_test_run_is_still_there(self):
        runs = {
            job: [step["run"] for step in steps if "manage.py test" in step["run"]]
            for job, steps in self.jobs.items()
        }
        self.assertEqual(
            runs,
            {
                "backend": ["python manage.py test --settings=config.test_settings"],
                "backend-embeddings": [
                    "python manage.py test taxonomy.test_embeddings "
                    "taxonomy.test_embedding_index taxonomy.test_groq_retrieval_evaluation "
                    "--settings=config.test_settings"
                ],
                "backend-postgres": [
                    "python manage.py test --settings=config.ci_postgres_settings"
                ],
                "frontend": [],
            },
        )


if __name__ == "__main__":
    unittest.main()
