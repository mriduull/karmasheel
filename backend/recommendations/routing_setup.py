"""Whether the settings for road routing are ready. Sends nothing and shows no secret.

Used by ``manage.py check_routing_setup``. Settings that are wrong in themselves (limits
below 1, a short secret) already stop Django at the start; this names what is missing.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from dotenv import dotenv_values

from .geoapify_routing import RouteStatus, _unavailable

OK, MISSING, CONFIRM = "ok", "MISSING", "CONFIRM"
PUBLIC_KEY = "VITE_GEOAPIFY_API_KEY"
SCRIPT = Path(__file__).with_name("frontend_key.mjs")


def compare_with_frontend(key, folder, modes=()):
    """``{target: (same, known)}``: whether the frontend publishes this key, and whether that is certain.

    What is examined, and nothing else: the commands ``vite`` and ``vite build``, and ``vite build --mode``
    for each of ``modes``, in this folder and environment. The installed Vite of the frontend resolves
    them itself (frontend_key.mjs); nothing here interprets its files. Without Node, Vite or a clear
    answer, nothing is known.
    """

    targets = [{"name": "development (vite)", "command": "serve"}, {"name": "production (vite build)", "command": "build"}]
    targets += [{"name": f"{mode} (vite build --mode {mode})", "command": "build", "mode": mode}
                for mode in dict.fromkeys(modes) if mode != "production"]
    unknown = {target["name"]: (False, False) for target in targets}
    node = shutil.which("node")
    if not node or not Path(folder).is_dir():
        return unknown
    here = dict(os.environ)
    # Django has added the .env file of the backend. A build in the same shell would not have it.
    added = dotenv_values(settings.BASE_DIR.parent / ".env", interpolate=False)
    question = {
        "key": key, "name": PUBLIC_KEY, "targets": targets, "others": [{}],
        "builds": [here, {name: value for name, value in here.items() if name not in added}],
    }
    try:
        # A nearly empty environment, so that nothing in it changes Node or lets Vite print what it loads.
        done = subprocess.run(
            [node, "--input-type=module", "-e", SCRIPT.read_text(encoding="utf-8")], cwd=folder, timeout=60,
            env={"PATH": here.get("PATH", "")}, input=json.dumps(question), capture_output=True, text=True, encoding="utf-8")
        answer = json.loads(done.stdout.splitlines()[-1]) if done.returncode == 0 else {}
        return {name: (answer[name]["same"] is True, answer[name]["known"] is True) for name in unknown}
    except (OSError, ValueError, LookupError, TypeError, subprocess.SubprocessError):
        return unknown  # without the reason, which may quote a value


def check(frontend, built_here=False, modes=()):
    """[(state, text)]. ``MISSING`` prevents routing; ``CONFIRM`` is for a person.

    ``built_here``: the person says that the frontend is built in this folder and environment.
    ``modes``: further modes that the frontend is built with.
    """

    routing, service = settings.GEOAPIFY_ROUTING, settings.ROUTE_SERVICE
    # As if it were switched on, because the check is made before that.
    key_state = _unavailable({**routing, "ENABLED": True})
    compared = {} if key_state else compare_with_frontend(routing["API_KEY"], frontend, modes)
    same = [target for target, result in compared.items() if result[0]]
    unclear = [target for target, result in compared.items() if not result[1]]
    if key_state == RouteStatus.NOT_CONFIGURED:
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY is not set."
    elif key_state:
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY contains spaces or invisible characters."
    elif same:
        key = MISSING, ("GEOAPIFY_ROUTING_API_KEY is the public key of the frontend. Create a separate one. "
                        f"Found in: {', '.join(same)}.")
    elif unclear:
        key = CONFIRM, ("The routing key is set, but the comparison with the frontend is UNVERIFIED. Vite is not installed in "
                        f"its folder, or gives no clear key for: {', '.join(unclear)}. A person has to compare the keys.")
    elif not built_here:
        key = CONFIRM, ("The routing key is set, but the comparison with the frontend is UNVERIFIED. Vite resolves another key "
                        f"here for: {', '.join(compared)}. But the frontend may be built elsewhere. If it is built in this folder "
                        "and environment, repeat with --built-here. Otherwise a person has to compare the keys.")
    else:
        key = OK, ("The routing key is set. In this folder and environment, Vite resolves another key for: "
                   f"{', '.join(compared)}. No other mode or place was examined (--mode adds one). "
                   "Whether Geoapify accepts the routing key is not known.")

    executor = MigrationExecutor(connection)
    behind = len(executor.migration_plan(executor.loader.graph.leaf_nodes()))
    proxies = settings.REST_FRAMEWORK["NUM_PROXIES"]
    return [
        (OK, f"GEOAPIFY_ROUTING_ENABLED={routing['ENABLED']}, ROAD_MATCHING_ENABLED={settings.ROAD_MATCHING_ENABLED}"),
        key,
        (OK, "ROUTE_CACHE_HMAC_KEY is set.") if service["HMAC_KEY"] else (MISSING, "ROUTE_CACHE_HMAC_KEY is not set."),
        (OK, "PostgreSQL") if connection.vendor == "postgresql" else (MISSING, "The limits need PostgreSQL."),
        (MISSING, f"{behind} migrations are not applied.") if behind else (OK, "All migrations are applied."),
        (OK, "Credits in 24 hours: {CREDITS_PER_DAY}, of these for visitors {VISITOR_CREDITS_PER_DAY}. Requests: "
             "{REQUESTS_PER_SECOND} a second, {MAX_CONCURRENT_REQUESTS} at once.".format(**service)),
        (OK, "Cache: {ROUTE_TTL_SECONDS} s, without a route {NO_ROUTE_TTL_SECONDS} s. ".format(**service)
             + "Timeout {TIMEOUT_SECONDS:g} s, at most {MATRIX_MAX_PAIRS} pairs in a request.".format(**routing)),
        (CONFIRM, f"API_NUM_PROXIES={proxies}. Right only if exactly {proxies} trusted proxies add to X-Forwarded-For."),
    ]
