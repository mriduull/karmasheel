"""Whether the settings for road routing are ready. Sends nothing and shows no secret.

Used by ``manage.py check_routing_setup``. Settings that are wrong in themselves (limits
below 1, a short secret) already stop Django at the start; this names what is missing.
"""

import hmac
import os
import re
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from dotenv.parser import parse_stream

from .geoapify_routing import RouteStatus, _unavailable

OK, MISSING, CONFIRM = "ok", "MISSING", "CONFIRM"
PUBLIC_KEY = "VITE_GEOAPIFY_API_KEY"


def public_keys(folder):
    """(the keys that the frontend may show to every visitor, whether these are surely the ones).

    Follows Vite: for each mode the four files in this order, then ``$NAME`` and ``${NAME}``,
    where the environment of the build counts more than the files. That environment is not known
    here. So the second value is ``False`` if the result depends on it or cannot be read with certainty.
    """

    folder, found, certain = Path(folder), set(), True
    outside = dict(os.environ)
    own = outside.get(PUBLIC_KEY, "").strip()
    files = {file.name: _parse(file) for file in sorted(folder.glob(".env*")) if file.is_file()}
    modes = {name.removeprefix(".env.").removesuffix(".local") for name in files if name not in (".env", ".env.local")}
    used = {"development", "production"}
    for mode in used | {mode for mode in modes if not mode.endswith("example")}:
        values = {}
        for name in (".env", ".env.local", f".env.{mode}", f".env.{mode}.local"):
            parsed, readable = files.get(name, ({}, True))
            values.update(parsed)
            certain &= readable
        text = values.get(PUBLIC_KEY, "")
        (alone, depends), (here, _) = _expand(text, values, {}), _expand(text, values, outside)
        found |= {key.strip() for key in (text, alone, here)}
        if alone.strip():
            certain &= not depends and alone == here and bool(re.fullmatch(r"[A-Za-z0-9_-]+", alone.strip()))
        elif text or (mode in used and not own):
            certain = False  # empty after all, or known only where the frontend is built
    return {*found, own} - {""}, certain


def _parse(file):
    """(values as they are written, whether every line was understood)"""

    try:
        lines = list(parse_stream(StringIO(file.read_text(encoding="utf-8"))))
    except (OSError, UnicodeDecodeError):
        return {}, False
    return ({line.key: line.value for line in lines if line.key and line.value is not None},
            not any(line.error for line in lines))


def _expand(value, files, outside):
    """(the value with its references replaced, whether it needs anything besides the files)"""

    known, depends = {**files, **outside}, False
    for _ in range(50):
        match = re.search(r"(?<!\\)\$(?:\{([^{}]+)\}|([A-Za-z_][A-Za-z0-9_]*))", value)
        if not match:
            return value.replace("\\$", "$"), depends
        name, operator, other = re.fullmatch(r"(?s)(.*?)(?:(:\+|\+|:-|-)(.*))?", match[1] or match[2]).groups()
        depends |= bool(operator) or name not in files
        held = known.get(name, "")
        if operator in (":+", "+"):
            held = other if held else ""
        value = value[:match.start()] + (held or (other if operator in (":-", "-") else "")) + value[match.end():]
    return "", True  # they refer to each other


def check(frontend):
    """[(state, text)]. ``MISSING`` prevents routing; ``CONFIRM`` is for a person."""

    routing, service = settings.GEOAPIFY_ROUTING, settings.ROUTE_SERVICE
    # As if it were switched on, because the check is made before that.
    key_state = _unavailable({**routing, "ENABLED": True})
    public, certain = public_keys(frontend)
    if key_state == RouteStatus.NOT_CONFIGURED:
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY is not set."
    elif key_state:
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY contains spaces or invisible characters."
    elif any(hmac.compare_digest(routing["API_KEY"].encode(), other.encode()) for other in public):
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY is the public key of the frontend. Create a separate one."
    elif certain:
        key = OK, ("The routing key is set and is not the key in the files of the frontend. Not known: a key that is set only "
                   "where the frontend is built, and whether Geoapify accepts this one.")
    else:
        key = CONFIRM, ("The routing key is set, but the comparison is UNVERIFIED: the key of the frontend is missing or "
                        "cannot be established from its files. A person has to check that they are different.")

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
