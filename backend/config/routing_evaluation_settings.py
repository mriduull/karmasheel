"""Settings of scripts/evaluate_routing.py only. Never the application's database.

Every provider is off here, routing too: the script turns routing on for its own run,
with a fake provider unless a live run was asked for.
"""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "routing-evaluation-only-key-never-use-in-production-123456789")
os.environ["DJANGO_DEBUG"] = "True"
for _name in ("DB_NAME", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_name, "unused-in-the-evaluation")

from .offline_tests import offline_ai_settings
from .settings import *  # noqa: F401,F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        # In memory, unless the script names the file of a live run.
        "NAME": os.environ.get("ROUTING_EVALUATION_DATABASE", ":memory:"),
    }
}
globals().update(offline_ai_settings(globals()))
