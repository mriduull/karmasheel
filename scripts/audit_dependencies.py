#!/usr/bin/env python3
"""Check every package installed in this Python environment against OSV (osv.dev).

Complements pip-audit, which cannot assess local builds such as the CPU-only
``torch==2.15.0+cpu``. Here the ``+cpu`` part is dropped, so that the build is
checked as the release it was made from. pip and setuptools are included.

An accepted advisory is always printed, and stops being accepted as soon as a
fixed version is published. Everything else, including a failed request, makes
the script exit with an error. Only package names and versions are sent.

Stdlib only. Usage, from the environment to check:
    python scripts/audit_dependencies.py
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from importlib import metadata

API = "https://api.osv.dev/v1"

# (package, version, advisory): why it is accepted.
# Reviewed in docs/PRE_MERGE_SECURITY.md; keep both in step.
ACCEPTED = {
    ("pillow", "13.0.0", "CVE-2026-137940"): (
        "approved 2026-12-22; ImageMath is never used and no fix is released"
    ),
}


def request(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    query = urllib.request.Request(
        f"{API}/{path}", data, {"Content-Type": "application/json"}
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


def main():
    packages = installed_packages()
    rejected = 0
    for name, advisory_id in advisory_ids(packages):
        advisory = request(f"vulns/{advisory_id}")
        names = {advisory_id, *advisory.get("aliases", [])}
        fixed = sorted(fixed_versions(advisory, name))
        reason = next(
            (
                text
                for (package, version, accepted), text in ACCEPTED.items()
                if (package, version) == (name, packages[name]) and accepted in names
            ),
            None,
        )
        accepted = reason is not None and not fixed
        rejected += not accepted
        print(
            f"{'ACCEPTED' if accepted else 'VULNERABLE'}: {name} {packages[name]} "
            f"{', '.join(sorted(names))}: {advisory.get('summary', 'no summary')}"
        )
        if reason:
            print(f"  Exception: {reason}")
        if fixed:
            print(f"  Fixed in: {', '.join(fixed)}")
    local = [f"{name} {version}" for name, version in packages.items() if "+" in version]
    print(f"{len(packages)} packages checked with OSV, {rejected} not accepted.")
    if local:
        print(f"Checked as their public release: {', '.join(local)}")
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main())
