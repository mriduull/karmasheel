#!/usr/bin/env python3
"""Check every package installed in this Python environment against OSV (osv.dev).

Complements pip-audit, which cannot assess local builds such as the CPU-only
``torch==2.15.0+cpu``. Here the ``+cpu`` part is dropped, so that the build is
checked as the release it was made from. pip and setuptools are included.

An accepted advisory is always printed. It stops being accepted as soon as a
release without it is published, when its condition no longer holds or cannot be
checked, or after its review deadline. Everything else, including a failed
request, makes the script exit with an error. Only package names and versions are sent, to OSV and PyPI.

Stdlib only. Usage, from the environment to check:
    python scripts/audit_dependencies.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, timezone
from importlib import metadata
from typing import NamedTuple

import imagemath_guard

API = "https://api.osv.dev/v1"
PYPI = "https://pypi.org/pypi"
MAX_PROBLEMS = 20  # printed for each advisory
MAX_REVIEW_DAYS = 30
WARNING_DAYS = 7  # the last days before expiry, the deadline included


class Approval(NamedTuple):
    """Renew only with the maintainer's explicit approval, in a commit of its own.

    Dates are UTC calendar dates. The approval is valid through all of review_by.
    """

    reason: str
    check: Callable[[], list[str]]  # why the condition does not hold; empty if it does
    reviewed: date
    review_by: date
    advisory_digest: str  # of the advisory as reviewed, see advisory_digest()


def imagemath_problems():
    """Why the Pillow exception does not apply; empty if it does."""
    left_out = []
    try:
        uses = imagemath_guard.find_uses(left_out=left_out)
    except imagemath_guard.InspectionError as error:
        return [f"the search for ImageMath is incomplete: {error}"]
    for environment in left_out:
        print(f"Not searched for ImageMath, a separate environment: {environment}")
    return [f"ImageMath is used in {use}" for use in uses]


# (package, version, advisory): approval.
# Reviewed in docs/PRE_MERGE_SECURITY.md; keep both in step.
ACCEPTED = {
    ("pillow", "13.0.0", "CVE-2026-137940"): Approval(
        reason="approved 2026-12-22, while no fix is released and no use of ImageMath is found",
        check=imagemath_problems,
        reviewed=date(2026, 12, 23),
        review_by=date(2027, 1, 22),
        advisory_digest="8499ba1c10cbbf343c68bd8968efc82324b85a6558951992109ddc858ec90e32",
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


def utc_today():
    return datetime.now(timezone.utc).date()


def review_problems(approval, today):
    """Why the review dates do not allow the exception today; empty if they do."""
    if not 0 < (approval.review_by - approval.reviewed).days <= MAX_REVIEW_DAYS:
        return [f"its review deadline must be 1 to {MAX_REVIEW_DAYS} days after the review"]
    if today < approval.reviewed:
        return [f"it was reviewed on {approval.reviewed}, after today's date {today} (UTC)"]
    if today > approval.review_by:
        return [
            f"its review deadline {approval.review_by} (UTC) has passed; the maintainer must review it"
        ]
    return []


def advisory_digest(advisory):
    """Identifies the advisory's severity, affected versions and description."""
    content = [
        advisory.get("severity"),
        advisory.get("database_specific", {}).get("severity"),
        [[a.get(key) for key in ("package", "ranges", "versions")] for a in advisory["affected"]],
        advisory.get("summary"),
        advisory.get("details"),
    ]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def review_warnings(approval, advisory, today):
    """What the maintainer must look at although the exception still applies."""
    warnings = []
    days = (approval.review_by - today).days + 1
    if days <= WARNING_DAYS:
        warnings.append(
            f"must be reviewed by {approval.review_by} (UTC), {days} day(s) left including today"
        )
    if advisory_digest(advisory) != approval.advisory_digest:
        warnings.append("the advisory changed since the review; the maintainer must reassess it")
    return warnings


def exception_problems(package, version, names, fixed, approval, today):
    """Why an approved exception no longer applies; empty if it does.

    Every condition must hold. None of them can make up for another.
    """
    problems = review_problems(approval, today)
    if fixed:
        problems.append("a fixed version is released")
    elif newest := newer_release_without(package, version, names):
        problems.append(f"{newest} is released and not listed as affected")
    return problems + approval.check()


def main():
    packages = installed_packages()
    rejected = 0
    today = utc_today()
    for name, advisory_id in advisory_ids(packages):
        advisory = request(f"vulns/{advisory_id}")
        names = {advisory_id, *advisory.get("aliases", [])}
        fixed = sorted(fixed_versions(advisory, name))
        approval = next(
            (
                approval
                for (package, version, accepted), approval in ACCEPTED.items()
                if (package, version) == (name, packages[name]) and accepted in names
            ),
            None,
        )
        problems = []
        if approval:
            problems = exception_problems(name, packages[name], names, fixed, approval, today)
        accepted = approval is not None and not problems
        rejected += not accepted
        print(
            f"{'ACCEPTED' if accepted else 'VULNERABLE'}: {name} {packages[name]} "
            f"{', '.join(sorted(names))}: {advisory.get('summary', 'no summary')}"
        )
        if approval:
            print(f"  Exception: {approval.reason}")
            print(f"  Reviewed {approval.reviewed}, review again by {approval.review_by} (UTC)")
        if accepted:
            for warning in review_warnings(approval, advisory, today):
                print(f"  WARNING: {warning}")
                if os.environ.get("GITHUB_ACTIONS") == "true":  # show it on a passing run too
                    print(f"::warning title=Security exception::{name} {packages[name]}: {warning}")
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
