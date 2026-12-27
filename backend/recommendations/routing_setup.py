"""Whether the settings for road routing are ready. Sends nothing and shows no secret.

Used by ``manage.py check_routing_setup``. Settings that are wrong in themselves (limits
below 1, a short secret) already stop Django at the start; this names what is missing.
"""

import hmac
import os
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from dotenv import dotenv_values

from .geoapify_routing import RouteStatus, _unavailable

OK, MISSING, CONFIRM = "ok", "MISSING", "CONFIRM"
PUBLIC_KEY = "VITE_GEOAPIFY_API_KEY"


def public_keys(folder):
    """The keys that the frontend shows to every visitor, from its files and the environment."""

    found = [os.environ.get(PUBLIC_KEY)]
    if Path(folder).is_dir():
        found += [dotenv_values(file, interpolate=False).get(PUBLIC_KEY)
                  for file in sorted(Path(folder).glob(".env*")) if file.is_file()]
    return {key.strip() for key in found if key and key.strip()}


def check(frontend):
    """[(state, text)]. ``MISSING`` prevents routing; ``CONFIRM`` is for a person."""

    routing, service = settings.GEOAPIFY_ROUTING, settings.ROUTE_SERVICE
    # As if it were switched on, because the check is made before that.
    key_state = _unavailable({**routing, "ENABLED": True})
    public = public_keys(frontend)
    if key_state == RouteStatus.NOT_CONFIGURED:
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY is not set."
    elif key_state:
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY contains spaces or invisible characters."
    elif any(hmac.compare_digest(routing["API_KEY"].encode(), other.encode()) for other in public):
        key = MISSING, "GEOAPIFY_ROUTING_API_KEY is the public key of the frontend. Create a separate one."
    elif public:
        key = OK, "The routing key is set and is not the key of the frontend. Whether Geoapify accepts it is not known."
    else:
        key = CONFIRM, "The routing key is set. No frontend key was found to compare: check that it is a separate one."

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
