"""Evaluate Geoapify routing between public landmarks in Nepal.

    python scripts/evaluate_routing.py                             a dry run
    python scripts/evaluate_routing.py --live --confirm-credits N  real requests, once

The dry run uses a fake provider and a database in memory, reads no key and sends
nothing. See "Evaluation" in docs/GEOAPIFY_ROUTING.md before a live run.
"""

import argparse
import hmac
import json
import os
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
KEY_NAME = "GEOAPIFY_ROUTING_API_KEY"
PUBLIC_KEY_NAME = "VITE_GEOAPIFY_API_KEY"
# Outside the repository. A live run leaves its folder behind, which prevents a second one.
PRIVATE = Path.home() / "karmasheel-evaluation"
KEY_FILE = PRIVATE / "routing.env"
LIVE_DIRECTORY = PRIVATE / "routing-live"


def frontend_keys(root=ROOT):
    """The keys of the frontend, here and in the main checkout if this is a worktree."""

    roots = {root}
    git = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         capture_output=True, text=True, check=False)
    if git.returncode == 0:
        roots.add(Path(git.stdout.strip()).parent)
    files = [file for folder in roots for file in (folder / "frontend").glob(".env*") if file.is_file()]
    found = [os.environ.get(PUBLIC_KEY_NAME), *(dotenv_values(file).get(PUBLIC_KEY_NAME) for file in files)]
    return [key.strip() for key in found if key and key.strip()]


def read_key(file, public_keys):
    """The key for the backend. The messages never contain any part of it."""

    if not file.is_file():
        sys.exit(f"Not started: {file} does not exist. It must contain {KEY_NAME}=...")
    if file.stat().st_mode & 0o077:
        sys.exit(f"Not started: others can read {file}. Use: chmod 600 {file}")
    key = dotenv_values(file, interpolate=False).get(KEY_NAME) or ""
    if not key:
        sys.exit(f"Not started: {KEY_NAME} is empty in {file}.")
    if not (key.isascii() and key.isprintable() and " " not in key):
        sys.exit(f"Not started: {KEY_NAME} contains spaces or invisible characters.")
    if any(hmac.compare_digest(key.encode(), public.encode()) for public in public_keys):
        sys.exit("Not started: this is the public key of the frontend. Create a separate one.")
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="send real requests to Geoapify")
    parser.add_argument("--confirm-credits", type=int, metavar="N", help="the reserved credits of the plan")
    options = parser.parse_args()

    sys.path.insert(0, str(ROOT / "backend"))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.routing_evaluation_settings"
    os.environ["ROUTING_EVALUATION_DATABASE"] = (
        str(LIVE_DIRECTORY / "evaluation.sqlite3") if options.live else ":memory:")
    import django

    django.setup()
    from django.core.management import call_command

    from recommendations.routing_evaluation import Evaluation, plan_summary

    key = None
    if options.live:
        credits = plan_summary()["reserved_credits"]
        if options.confirm_credits != credits:
            sys.exit(f"Not started: a live run needs --confirm-credits {credits}.")
        key = read_key(KEY_FILE, frontend_keys())
        try:
            LIVE_DIRECTORY.mkdir(mode=0o700)
        except FileExistsError:
            sys.exit(f"Not started: {LIVE_DIRECTORY} exists, so there was a live run already.")
    call_command("migrate", verbosity=0, interactive=False)

    evaluation = Evaluation(key)
    try:
        evaluation.run()
    finally:
        text = json.dumps(evaluation.report, indent=2)
        print(text)
        if options.live:
            (LIVE_DIRECTORY / "report.json").write_text(text + "\n")
    return 0 if evaluation.report["completed"] else 1


if __name__ == "__main__":
    sys.exit(main())
