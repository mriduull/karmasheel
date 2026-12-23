#!/usr/bin/env python3
"""Check every package installed in this Python environment against OSV (osv.dev).

Complements pip-audit, which cannot assess local builds such as the CPU-only
``torch==2.15.0+cpu``. Here the ``+cpu`` part is dropped, so that the build is
checked as the release it was made from. pip and setuptools are included.

An accepted advisory is always printed. It stops being accepted as soon as a
release without it is published, or when its condition no longer holds or cannot
be checked. Everything else, including a failed request, makes the script exit
with an error. Only package names and versions are sent, to OSV and PyPI.

Stdlib only. Usage, from the environment to check:
    python scripts/audit_dependencies.py
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from importlib import metadata

import imagemath_guard

API = "https://api.osv.dev/v1"
PYPI = "https://pypi.org/pypi"
MAX_PROBLEMS = 20  # printed for each advisory


def imagemath_problems():
    """Why the Pillow exception does not apply; empty if it does."""
    try:
        uses = imagemath_guard.find_uses()
    except imagemath_guard.InspectionError as error:
        return [f"the search for ImageMath is incomplete: {error}"]
    return [f"ImageMath is used in {use}" for use in uses]


# (package, version, advisory): why it is accepted, and a check of the condition.
# Reviewed in docs/PRE_MERGE_SECURITY.md; keep both in step.
ACCEPTED = {
    ("pillow", "13.0.0", "CVE-2026-137940"): (
        "approved 2026-12-22, while no fix is released and no use of ImageMath is found",
        imagemath_problems,
    ),
}


def request(path, body=None, api=API):
    data = None if body is None else json.dumps(body).encode()
    query = urllib.request.Request(
        f"{api}/{path}", data, {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(query, timeout=60) as response:
        return json.load(response)


def installed_packages():
    packages = {}
    for distribution in metadata.distributions():
        name, version = distribution.metadata["Name"], distribution.version
        if not name or not version:
            sys.exit(f"ERROR: cannot identify the package at {distribution}")
        packages[re.sub(r"[-_.]+", "-", name).lower()] = version
    return packages


def advisory_ids(packages):
    """Yield (package, advisory ID) for each finding."""

    queries = [
        {
            "package": {"name": name, "ecosystem": "PyPI"},
            "version": version.split("+")[0],
        }
        for name, version in packages.items()
    ]
    results = request("querybatch", {"queries": queries})["results"]
    if len(results) != len(queries):
        sys.exit("ERROR: OSV did not answer for every package")
    for name, result in zip(packages, results):
        if result.get("next_page_token"):
            sys.exit(f"ERROR: OSV returned an incomplete list for {name}")
        for found in result.get("vulns", []):
            yield name, found["id"]


def fixed_versions(advisory, package):
    return {
        event["fixed"]
        for affected in advisory["affected"]
        if affected["package"]["name"].lower() == package
        for versions in affected.get("ranges", [])
        if versions["type"] != "GIT"
        for event in versions["events"]
        if "fixed" in event
    }


def newer_release_without(package, version, names):
    """The newest release, if OSV does not list the advisory for it.

    An advisory may name only the last affected version, and never a fixed one.
    """
    newest = request(f"{package}/json", api=PYPI)["info"]["version"]
    if newest == version:
        return None
    affected = {found for _, found in advisory_ids({package: newest})}
    return None if affected & names else newest


def exception_problems(package, version, names, fixed, check):
    """Why an approved exception no longer applies; empty if it does."""
    if fixed:
        return ["a fixed version is released"]
    if newest := newer_release_without(package, version, names):
        return [f"{newest} is released and not listed as affected"]
    return check()


def main():
    packages = installed_packages()
    rejected = 0
    for name, advisory_id in advisory_ids(packages):
        advisory = request(f"vulns/{advisory_id}")
        names = {advisory_id, *advisory.get("aliases", [])}
        fixed = sorted(fixed_versions(advisory, name))
        exception = next(
            (
                entry
                for (package, version, accepted), entry in ACCEPTED.items()
                if (package, version) == (name, packages[name]) and accepted in names
            ),
            None,
        )
        problems = []
        if exception:
            reason, check = exception
            problems = exception_problems(name, packages[name], names, fixed, check)
        accepted = exception is not None and not problems
        rejected += not accepted
        print(
            f"{'ACCEPTED' if accepted else 'VULNERABLE'}: {name} {packages[name]} "
            f"{', '.join(sorted(names))}: {advisory.get('summary', 'no summary')}"
        )
        if exception:
            print(f"  Exception: {reason}")
        for problem in problems[:MAX_PROBLEMS]:
            print(f"  Exception refused: {problem}")
        if len(problems) > MAX_PROBLEMS:
            print(f"  Exception refused: {len(problems) - MAX_PROBLEMS} more")
        if fixed:
            print(f"  Fixed in: {', '.join(fixed)}")
    local = [f"{name} {version}" for name, version in packages.items() if "+" in version]
    print(f"{len(packages)} packages checked with OSV, {rejected} not accepted.")
    if local:
        print(f"Checked as their public release: {', '.join(local)}")
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main())
