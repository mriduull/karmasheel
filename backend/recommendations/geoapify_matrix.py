"""Road distances and travel times between many points, from the Geoapify Route Matrix API.

Not used by the recommendation engine or by any endpoint yet. Shares the settings,
the deadline and the failure handling of ``geoapify_routing``. Limits and costs are
in docs/GEOAPIFY_ROUTING.md.

Contract: https://apidocs.geoapify.com/docs/route-matrix/ and the OpenAPI file it links.
"""

import logging
from dataclasses import dataclass

from django.conf import settings

from .geoapify_routing import (
    COORDINATE_DECIMALS, HOST, Coordinates, RouteStatus, TravelMode, _is_valid, _load,
    _metres_between, _number, _send, _unavailable,
)

logger = logging.getLogger(__name__)

URL = f"https://{HOST}/v1/routematrix"
PROVIDER_MAX_PAIRS = 1000
# Between two points, in a straight line. Documented for walking only.
MAX_PAIR_METRES = {TravelMode.WALK: 100_000}
MAX_SUM_METRES = 300_000_000
# Times may be rounded to seconds, so only a longer way in no time at all is wrong.
MAX_METRES_IN_NO_TIME = 100

MATRIX_ERRORS = {
    "Matrix is too big": RouteStatus.MATRIX_TOO_LARGE,
    "Too long distance between": RouteStatus.DISTANCE_LIMIT_EXCEEDED,
    "Too long sum distance": RouteStatus.DISTANCE_LIMIT_EXCEEDED,
}


@dataclass(frozen=True, slots=True)
class MatrixPair:
    """One source and one destination, by their positions in the request."""

    source_index: int
    destination_index: int
    status: RouteStatus  # OK or NO_ROUTE
    distance_metres: float | None = None
    duration_seconds: float | None = None
    snapped_metres: float | None = None  # as in RouteResult


@dataclass(frozen=True, slots=True)
class MatrixResult:
    """``OK`` means a complete matrix, in which single pairs may have no route.

    With any other status there are no pairs, and nothing is known about them.
    """

    status: RouteStatus
    source_count: int
    destination_count: int
    pairs: tuple[MatrixPair, ...] = ()  # by source, then by destination

    @property
    def ok(self):
        return self.status is RouteStatus.OK


def find_matrix(sources, destinations, mode, *, transport=None, not_after=None, sent=None):
    """Look up every route from ``sources`` to ``destinations`` in one request.

    A matrix that is too large is refused, never shortened or split. The deadline
    has the limits described in ``find_route``, and async code must call this in a
    thread as well. ``transport`` and ``not_after`` are those of ``find_route``,
    and ``sent`` is explained in ``_send``.
    """

    sources, destinations = tuple(sources), tuple(destinations)
    config = settings.GEOAPIFY_ROUTING

    def failed(status):
        return MatrixResult(status, len(sources), len(destinations))

    if refusal := _refusal(sources, destinations, mode, config):
        return failed(refusal)
    mode = TravelMode(mode)
    sent_sources, sent_destinations = _locations(sources), _locations(destinations)
    error, body = _send(
        "POST", URL, config["TIMEOUT_SECONDS"], transport, MATRIX_ERRORS, not_after, sent,
        # Not in the URL, where it could be logged on the way.
        headers={"x-api-key": config["API_KEY"]},
        json={
            "mode": mode.value,
            "units": "metric",
            "sources": [{"location": location} for location in sent_sources],
            "targets": [{"location": location} for location in sent_destinations],
        },
    )
    if error is None:
        pairs = _parse_matrix(_load(body), sent_sources, sent_destinations, mode)
        if pairs is not None:
            return MatrixResult(RouteStatus.OK, len(sources), len(destinations), pairs)
        error = RouteStatus.INVALID_RESPONSE
    # Only the category: exceptions and error messages may quote the request.
    logger.warning("Geoapify matrix failed: %s", error.value)
    return failed(error)


def is_admitted(source, destination, mode):
    """Whether this pair may be part of a matrix. A single one that is not spoils all others."""

    return _metres_between(source, destination) <= MAX_PAIR_METRES.get(mode, MAX_SUM_METRES)


def _refusal(sources, destinations, mode, config):
    """Return why this matrix must not be sent, or ``None``."""

    if unavailable := _unavailable(config):
        return unavailable
    try:
        mode = TravelMode(mode)
    except ValueError:
        return RouteStatus.UNSUPPORTED_MODE
    if not (sources and destinations):
        return RouteStatus.EMPTY_MATRIX
    if len(sources) * len(destinations) > min(config["MATRIX_MAX_PAIRS"], PROVIDER_MAX_PAIRS):
        return RouteStatus.MATRIX_TOO_LARGE
    if not all(map(_is_valid, sources + destinations)):
        return RouteStatus.INVALID_COORDINATES
    # A road is never shorter than the straight line, so Geoapify would refuse these.
    pairs = [(a, b) for a in sources for b in destinations]
    if not all(is_admitted(a, b, mode) for a, b in pairs) or (
        sum(_metres_between(a, b) for a, b in pairs) > MAX_SUM_METRES
    ):
        return RouteStatus.DISTANCE_LIMIT_EXCEEDED
    return None


def _locations(points):
    # Longitude first, unlike the waypoints of a single route.
    return [
        [round(float(point.longitude), COORDINATE_DECIMALS), round(float(point.latitude), COORDINATE_DECIMALS)]
        for point in points
    ]


def _parse_matrix(data, sources, destinations, mode):
    """Return every pair, or ``None`` if it is not certain which numbers belong to which."""

    if data is None:
        return None
    if (
        data.get("mode", mode.value) != mode.value
        or data.get("units", "metric") != "metric"
        or str(data.get("distance_units", "meters")).lower() != "meters"
    ):
        return None
    source_moves = _moves(data.get("sources"), sources)
    destination_moves = _moves(data.get("targets"), destinations)
    if source_moves is None or destination_moves is None:
        return None

    rows = data.get("sources_to_targets")
    if not isinstance(rows, list) or len(rows) != len(sources):
        return None
    if not all(isinstance(row, list) and len(row) == len(destinations) for row in rows):
        return None

    # The indexes decide, not the order. As many different pairs as cells, all in
    # range, also means that none is missing.
    pairs = {}
    for cell in (cell for row in rows for cell in row):
        if not isinstance(cell, dict):
            return None
        source, destination = cell.get("source_index"), cell.get("target_index")
        if not (_is_index(source, sources) and _is_index(destination, destinations)):
            return None
        if (source, destination) in pairs or "distance" not in cell or "time" not in cell:
            return None

        distance, duration = _number(cell["distance"]), _number(cell["time"])
        if (distance is None and cell["distance"] is not None) or (
            duration is None and cell["time"] is not None
        ):
            return None
        if distance is None or duration is None:
            # Documented: "distance or time can be null when no route is available".
            pair = MatrixPair(source, destination, RouteStatus.NO_ROUTE)
        elif duration == 0 and distance > MAX_METRES_IN_NO_TIME:
            return None
        else:
            moves = source_moves[source], destination_moves[destination]
            pair = MatrixPair(
                source, destination, RouteStatus.OK, distance, duration,
                None if None in moves else max(moves),
            )
        pairs[source, destination] = pair
    return tuple(pairs[key] for key in sorted(pairs))


def _is_index(value, points):
    return type(value) is int and 0 <= value < len(points)


def _moves(answered, sent):
    """How far Geoapify moved each point to reach a road, ``None`` where unknown.

    The answer repeats the points. If they are not the ones that were sent, in the
    same order, the indexes cannot be trusted and the result is ``None``.
    """

    if answered is None:
        return [None] * len(sent)
    if not isinstance(answered, list) or len(answered) != len(sent):
        return None
    moves = []
    for entry, location in zip(answered, sent):
        if not isinstance(entry, dict):
            return None
        wanted = Coordinates(location[1], location[0])
        if "original_location" in entry:
            original = _point(entry["original_location"])
            # Far less than the last digit that is sent.
            if original is None or max(
                abs(original.latitude - wanted.latitude), abs(original.longitude - wanted.longitude)
            ) > 1e-6:
                return None
        used = _point(entry.get("location"))
        moves.append(None if used is None else _metres_between(used, wanted))
    return moves


def _point(location):
    if not isinstance(location, list) or len(location) != 2:
        return None
    point = Coordinates(latitude=location[1], longitude=location[0])
    return point if _is_valid(point) else None
