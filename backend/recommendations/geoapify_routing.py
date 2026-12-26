"""Road distance and travel time between two points, from the Geoapify Routing API.

Not used by the recommendation engine or by any endpoint yet. ``find_route`` never
raises for a failed lookup and never estimates: unless the status is ``OK``, the
distance and the duration are ``None``.

Contract: https://apidocs.geoapify.com/docs/routing/ and, for the error messages,
https://apidocs.geoapify.com/how-to/routing/handle-unreachable-waypoints/
"""

import asyncio
import json
import logging
import math
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

HOST = "api.geoapify.com"
URL = f"https://{HOST}/v1/routing"
# About one metre. More digits would only say more about where somebody lives.
COORDINATE_DECIMALS = 5
MAX_RESPONSE_BYTES = 10_000_000
EARTH_RADIUS_METRES = 6_371_000


class TravelMode(StrEnum):
    """The supported modes. The values are Geoapify's own identifiers."""

    WALK = "walk"
    BICYCLE = "bicycle"
    MOTORCYCLE = "motorcycle"
    DRIVE = "drive"


class RouteStatus(StrEnum):
    OK = "ok"
    NO_ROUTE = "no_route"
    INVALID_COORDINATES = "invalid_coordinates"
    UNSUPPORTED_MODE = "unsupported_mode"
    DISABLED = "disabled"
    NOT_CONFIGURED = "not_configured"
    INVALID_API_KEY = "invalid_api_key"  # malformed; Geoapify never saw it
    AUTHENTICATION_FAILED = "authentication_failed"
    QUOTA_EXCEEDED = "quota_exceeded"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    PROVIDER_ERROR = "provider_error"
    REQUEST_REJECTED = "request_rejected"
    INVALID_RESPONSE = "invalid_response"
    # Only for a matrix (geoapify_matrix.py).
    EMPTY_MATRIX = "empty_matrix"
    MATRIX_TOO_LARGE = "matrix_too_large"
    DISTANCE_LIMIT_EXCEEDED = "distance_limit_exceeded"
    # Only from the guarded service (route_service.py). Nothing was sent.
    BUDGET_EXHAUSTED = "budget_exhausted"  # ours; QUOTA_EXCEEDED is Geoapify's
    RATE_LIMITED = "rate_limited"
    BUSY = "busy"  # too many requests at the same time
    IN_PROGRESS = "in_progress"  # another process is looking up the same pair
    UNAVAILABLE = "unavailable"  # the cache and the ledger cannot be used
    RESERVATION_LOST = "reservation_lost"  # it took too long to start, or was cancelled


# How the message of an HTTP 400 begins. Nothing else tells "there is no route"
# from "the request is wrong".
ROUTE_ERRORS = {
    "No path could be found": RouteStatus.NO_ROUTE,
    "No suitable edges near location": RouteStatus.NO_ROUTE,
    "Too long distance between": RouteStatus.NO_ROUTE,
    "Failed to parse location": RouteStatus.INVALID_COORDINATES,
}


@dataclass(frozen=True, slots=True)
class Coordinates:
    """A point in degrees. The fields are named because the order is easy to swap."""

    latitude: float
    longitude: float

    def __repr__(self):
        return "Coordinates(hidden)"  # may be somebody's home


@dataclass(frozen=True, slots=True)
class RouteResult:
    status: RouteStatus
    distance_metres: float | None = None
    duration_seconds: float | None = None
    # How far the route starts or ends from the requested points, whichever is
    # more. Geoapify moves points to the nearest road, sometimes by kilometres,
    # and still answers with a route. None: unknown.
    snapped_metres: float | None = None

    @property
    def ok(self):
        return self.status is RouteStatus.OK


class _HideRoutingRequests(logging.Filter):
    """httpx logs every URL, and that of a route holds the API key and both points."""

    def filter(self, record):
        return HOST not in record.getMessage()


logging.getLogger("httpx").addFilter(_HideRoutingRequests())


def find_route(origin, destination, mode, *, transport=None, not_after=None):
    """Look up one route. ``transport`` replaces the network in tests.

    The synchronous function applies a network deadline covering connection
    establishment, response headers and body consumption. Client initialization and
    TLS certificate loading occur before this deadline. An in-progress system DNS
    lookup may delay function return beyond the configured deadline. The timeout is
    therefore not an unconditional wall-clock bound.

    It blocks, so async code must call it in a thread.

    After ``not_after`` (as in ``time.time()``) nothing is sent any more.
    """

    config = settings.GEOAPIFY_ROUTING
    if unavailable := _unavailable(config):
        return RouteResult(unavailable)
    try:
        mode = TravelMode(mode)
    except ValueError:
        return RouteResult(RouteStatus.UNSUPPORTED_MODE)
    if not (_is_valid(origin) and _is_valid(destination)):
        return RouteResult(RouteStatus.INVALID_COORDINATES)

    params = {
        # Without a prefix, the order is latitude,longitude.
        "waypoints": f"{_format(origin)}|{_format(destination)}",
        "mode": mode.value,
        "units": "metric",
        "format": "json",
        "apiKey": config["API_KEY"],
    }
    error, body = _send(
        "GET", URL, config["TIMEOUT_SECONDS"], transport, ROUTE_ERRORS, not_after, params=params
    )
    result = RouteResult(error) if error else _parse_route(body, origin, destination, mode)
    if result.status not in (RouteStatus.OK, RouteStatus.NO_ROUTE):
        # Only the category: exceptions and error messages may quote the request.
        logger.warning("Geoapify routing failed: %s", result.status.value)
    return result


def _unavailable(config):
    """Return why no request can be made with these settings, or ``None``."""

    if not config["ENABLED"]:
        return RouteStatus.DISABLED
    if not config["API_KEY"]:
        return RouteStatus.NOT_CONFIGURED
    # Visible ASCII only. Otherwise httpx may fail with an exception that quotes the
    # key. It is not repaired, because it would then be a different key.
    if not re.fullmatch(r"[!-~]+", config["API_KEY"]):
        return RouteStatus.INVALID_API_KEY
    return None


def _is_valid(point):
    if not isinstance(point, Coordinates):
        return False
    for value, limit in ((point.latitude, 90), (point.longitude, 180)):
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            return False
        if not (Decimal(value).is_finite() and abs(value) <= limit):
            return False
    return True


def _format(point):
    return f"{point.latitude:.{COORDINATE_DECIMALS}f},{point.longitude:.{COORDINATE_DECIMALS}f}"


class _TooLate(Exception):
    pass


def _send(method, url, timeout, transport, messages, not_after, sent=None, **request):
    """Send one request and return ``(None, body)``, or ``(status, None)`` if it failed.

    ``sent`` is a list that gets a ``None`` when the request is given to the network, and
    nothing if it was refused before. Whether it then arrived is not certain.
    """

    try:
        status_code, body = asyncio.run(_exchange(method, url, timeout, transport, not_after, sent, request))
    except _TooLate:
        return RouteStatus.RESERVATION_LOST, None
    except (TimeoutError, httpx.TimeoutException):
        return RouteStatus.TIMEOUT, None
    except httpx.DecodingError:
        return RouteStatus.INVALID_RESPONSE, None
    except httpx.HTTPError:
        return RouteStatus.NETWORK_ERROR, None
    if body is None:
        return RouteStatus.INVALID_RESPONSE, None
    if status_code != 200:
        return _error_status(status_code, body, messages), None
    return None, body


async def _exchange(method, url, timeout, transport, not_after, sent, request):
    """Return the status code and the body, or ``None`` for a body that is too large.

    httpx limits each wait separately, so many short ones could add up to any length.
    The deadline here covers the connection, the headers and the body together. When
    it passes, the request is cancelled and its connection closed.
    """

    # A redirect would send the key to another address; httpx does not follow it.
    async with httpx.AsyncClient(
        timeout=timeout, transport=transport, follow_redirects=False
    ) as client:
        # The clock of the day, because others stand still while a computer sleeps.
        if not_after is not None and time.time() > not_after:
            raise _TooLate
        # Starts here: loading the certificates above is local work.
        deadline = time.monotonic() + timeout
        if sent is not None:
            sent.append(None)
        async with asyncio.timeout(timeout):
            async with client.stream(method, url, **request) as response:
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_RESPONSE_BYTES:
                        body = None
                        break
    # The cancellation needs a wait to interrupt; there may not have been one.
    if time.monotonic() > deadline:
        raise TimeoutError
    return response.status_code, body


def _load(body):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _error_status(status_code, body, messages):
    if status_code in (401, 403):
        return RouteStatus.AUTHENTICATION_FAILED
    if status_code == 429:
        return RouteStatus.QUOTA_EXCEEDED
    if status_code >= 500:
        return RouteStatus.PROVIDER_ERROR
    if status_code == 400:
        message = str((_load(body) or {}).get("message", ""))
        for start, status in messages.items():
            if message.startswith(start):
                return status
    if status_code >= 400:
        return RouteStatus.REQUEST_REJECTED
    return RouteStatus.INVALID_RESPONSE


def _parse_route(body, origin, destination, mode):
    invalid = RouteResult(RouteStatus.INVALID_RESPONSE)
    results = (_load(body) or {}).get("results")
    if not isinstance(results, list):
        return invalid
    if not results:
        return RouteResult(RouteStatus.NO_ROUTE)
    route = results[0]
    if not isinstance(route, dict):
        return invalid

    distance, duration = _number(route.get("distance")), _number(route.get("time"))
    if distance is None or duration is None or (distance > 0 and duration == 0):
        return invalid
    if str(route.get("distance_units", "meters")).lower() != "meters":
        return invalid
    if route.get("mode", mode.value) != mode.value:
        return invalid
    return RouteResult(
        RouteStatus.OK, distance, duration, _snapped(route.get("geometry"), origin, destination)
    )


def _number(value):
    """A finite number that is not negative, or ``None``."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _snapped(geometry, origin, destination):
    """See ``RouteResult``; ``None`` unless both ends of the line are valid points."""

    try:
        ends = (geometry[0][0], origin), (geometry[-1][-1], destination)
        return max(
            _metres_between(Coordinates(end["lat"], end["lon"]), point)
            for end, point in ends
        )
    except (TypeError, ValueError, KeyError, IndexError, OverflowError):
        return None


def _metres_between(a, b):
    """Straight-line distance, for ``snapped_metres`` and limits. Never a route."""

    if not (_is_valid(a) and _is_valid(b)):
        raise ValueError("not a point")
    lat_a, lat_b = math.radians(a.latitude), math.radians(b.latitude)
    d_lon = math.radians(float(b.longitude) - float(a.longitude))
    h = math.sin((lat_b - lat_a) / 2) ** 2 + math.cos(lat_a) * math.cos(lat_b) * math.sin(d_lon / 2) ** 2
    return 2 * EARTH_RADIUS_METRES * math.asin(min(1, math.sqrt(h)))
