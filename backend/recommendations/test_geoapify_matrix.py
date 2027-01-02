"""Geoapify matrix adapter. Every response is made up; nothing leaves the machine."""

import asyncio
import copy
import io
import json
import logging
from decimal import Decimal
from unittest.mock import patch

import httpx
from django.conf import settings
from django.test import SimpleTestCase, override_settings

from config.offline_tests import LiveRequestBlocked

from . import geoapify_routing
from .geoapify_matrix import MatrixPair, MatrixResult, find_matrix
from .geoapify_routing import Coordinates, RouteStatus, TravelMode
from .test_geoapify_routing import MALFORMED_KEYS

KEY = "not-a-real-key"
WORKERS = [Coordinates(27.71234, 85.32456), Coordinates(27.65001, 85.31002), Coordinates(27.69003, 85.35004)]
JOBS = [Coordinates(27.67111, 85.42999), Coordinates(27.72222, 85.36666)]


def places(points):
    return [{"original_location": [p.longitude, p.latitude], "location": [p.longitude, p.latitude]} for p in points]


def answer(sources, destinations, /, **changes):
    """A valid answer in which every distance says which pair it belongs to."""

    return {
        "sources": places(sources), "targets": places(destinations),
        "sources_to_targets": [
            [{"distance": 1000 * (s + 1) + d, "time": 100 * (s + 1) + d, "source_index": s, "target_index": d}
             for d in range(len(destinations))]
            for s in range(len(sources))
        ],
        "units": "metric", "distance_units": "meters", "mode": "walk", **changes,
    }


def error(status, message):
    return httpx.Response(status, json={"statusCode": status, "error": "Error", "message": message})


@override_settings(GEOAPIFY_ROUTING={
    "ENABLED": True, "API_KEY": KEY, "TIMEOUT_SECONDS": 5.0, "MATRIX_MAX_PAIRS": 6,
})
class MatrixTests(SimpleTestCase):
    def setUp(self):
        self.requests = []
        self.log = io.StringIO()
        handler, root = logging.StreamHandler(self.log), logging.getLogger()
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        self.addCleanup(root.removeHandler, handler)

    def matrix(self, response, sources=WORKERS, destinations=JOBS, mode="walk"):
        def handle(request):
            self.requests.append(request)
            if isinstance(response, Exception):
                raise response
            if isinstance(response, httpx.Response):
                return response
            return httpx.Response(200, text=json.dumps(response))  # json= refuses NaN

        return find_matrix(sources, destinations, mode, transport=httpx.MockTransport(handle))

    def changed(self, change):
        data = copy.deepcopy(answer(WORKERS, JOBS))
        change(data)
        return self.matrix(data)

    def assertFailed(self, result, status, sources=WORKERS, destinations=JOBS):
        self.assertEqual(result, MatrixResult(status, len(sources), len(destinations), ()))
        self.assertFalse(result.ok)

    def test_every_shape(self):
        for sources, destinations in ((WORKERS[:1], JOBS), (WORKERS, JOBS[:1]), (WORKERS, JOBS), (JOBS, WORKERS)):
            with self.subTest(f"{len(sources)}x{len(destinations)}"):
                self.requests.clear()
                result = self.matrix(answer(sources, destinations), sources, destinations)
                self.assertTrue(result.ok)
                self.assertEqual((result.source_count, result.destination_count), (len(sources), len(destinations)))
                self.assertEqual(result.pairs, tuple(
                    MatrixPair(s, d, RouteStatus.OK, 1000 * (s + 1) + d, 100 * (s + 1) + d, 0)
                    for s in range(len(sources)) for d in range(len(destinations))
                ))
                self.assertEqual(len(self.requests), 1)

    def test_request_puts_longitude_first_and_the_key_in_a_header(self):
        self.matrix(answer(WORKERS, JOBS))
        (request,) = self.requests
        self.assertEqual((request.method, str(request.url)), ("POST", "https://api.geoapify.com/v1/routematrix"))
        self.assertEqual(request.headers["x-api-key"], KEY)
        self.assertEqual(request.headers["content-type"], "application/json")
        self.assertEqual(json.loads(request.content), {
            "mode": "walk", "units": "metric",
            "sources": [{"location": [85.32456, 27.71234]}, {"location": [85.31002, 27.65001]},
                        {"location": [85.35004, 27.69003]}],
            "targets": [{"location": [85.42999, 27.67111]}, {"location": [85.36666, 27.72222]}],
        })

    def test_decimals_are_rounded_and_still_recognised(self):
        source = Coordinates(Decimal("27.123456789"), Decimal("85.1"))
        sent = answer([Coordinates(27.12346, 85.1)], JOBS)
        self.assertTrue(self.matrix(sent, [source]).ok)
        self.assertEqual(json.loads(self.requests[0].content)["sources"], [{"location": [85.1, 27.12346]}])

    def test_supported_modes(self):
        for mode in TravelMode:
            with self.subTest(mode):
                self.assertTrue(self.matrix(answer(WORKERS, JOBS, mode=mode.value), mode=mode.value).ok)
                self.assertEqual(json.loads(self.requests[-1].content)["mode"], mode.value)

    def test_refused_before_sending(self):
        bad = Coordinates(True, 85)
        far = Coordinates(28.7, 85.32456)
        for sources, destinations, mode, status in (
            (WORKERS, JOBS, "transit", RouteStatus.UNSUPPORTED_MODE),
            (WORKERS, JOBS, None, RouteStatus.UNSUPPORTED_MODE),
            ([], JOBS, "walk", RouteStatus.EMPTY_MATRIX),
            (WORKERS, [], "walk", RouteStatus.EMPTY_MATRIX),
            (WORKERS + WORKERS[:1], JOBS, "walk", RouteStatus.MATRIX_TOO_LARGE),
            ([*WORKERS[:2], bad], JOBS, "walk", RouteStatus.INVALID_COORDINATES),
            (WORKERS, [JOBS[0], Coordinates(27, float("nan"))], "walk", RouteStatus.INVALID_COORDINATES),
            (WORKERS, [JOBS[0], (27.7, 85.3)], "walk", RouteStatus.INVALID_COORDINATES),
            (WORKERS, [JOBS[0], far], "walk", RouteStatus.DISTANCE_LIMIT_EXCEEDED),
        ):
            with self.subTest(status):
                self.assertFailed(self.matrix({}, sources, destinations, mode), status, sources, destinations)
        self.assertEqual(self.requests, [])
        self.assertTrue(self.matrix(answer(WORKERS, [JOBS[0], far], mode="drive"), WORKERS, [JOBS[0], far], "drive").ok)

    def test_limits_of_geoapify(self):
        def refused(count, destinations, pairs):
            config = {**settings.GEOAPIFY_ROUTING, "MATRIX_MAX_PAIRS": pairs}
            with override_settings(GEOAPIFY_ROUTING=config):
                return self.matrix({}, WORKERS[:1] * count, destinations, "drive").status

        self.assertEqual(refused(501, JOBS, 5000), RouteStatus.MATRIX_TOO_LARGE)
        # 20 pairs on opposite sides of the earth: about 400,000 km.
        self.assertEqual(refused(20, [Coordinates(-27.7, -94.7)], 20), RouteStatus.DISTANCE_LIMIT_EXCEEDED)
        self.assertEqual(self.requests, [])

    def test_disabled_or_without_a_key(self):
        for changes, status in (({"ENABLED": False}, RouteStatus.DISABLED),
                                ({"API_KEY": ""}, RouteStatus.NOT_CONFIGURED)):
            with self.subTest(status), override_settings(
                GEOAPIFY_ROUTING={**settings.GEOAPIFY_ROUTING, **changes}
            ):
                self.assertFailed(self.matrix({}), status)
        self.assertEqual(self.requests, [])

    def test_malformed_keys_are_refused_before_sending(self):
        for key in MALFORMED_KEYS:
            with self.subTest(ascii(key)), override_settings(
                GEOAPIFY_ROUTING={**settings.GEOAPIFY_ROUTING, "API_KEY": key}
            ):
                result = self.matrix({})
                self.assertFailed(result, "invalid_api_key")
                for text in (repr(result), self.log.getvalue()):
                    self.assertNotIn("synthetic", text)
        self.assertEqual(self.requests, [])

    def test_ordinary_keys_are_sent_unchanged(self):
        for key in ("0123456789abcdef", "a-b_c.d~e", "!%+/=&?#%", "x"):
            with self.subTest(key), override_settings(
                GEOAPIFY_ROUTING={**settings.GEOAPIFY_ROUTING, "API_KEY": key}
            ):
                self.assertTrue(self.matrix(answer(WORKERS, JOBS)).ok)
                self.assertEqual(self.requests[-1].headers["x-api-key"], key)

    def test_indexes_decide_and_not_the_order(self):
        def shuffle(data):
            data["sources_to_targets"].reverse()
            for row in data["sources_to_targets"]:
                row.reverse()

        self.assertEqual(self.changed(shuffle), self.matrix(answer(WORKERS, JOBS)))

    def test_pairs_without_a_route_do_not_affect_the_others(self):
        def change(data):
            rows = data["sources_to_targets"]
            rows[0][1].update(distance=None, time=None)
            rows[1][0].update(distance=None)
            rows[2][1].update(time=None)

        result = self.changed(change)
        self.assertTrue(result.ok)
        unreachable = {(0, 1), (1, 0), (2, 1)}
        for pair in result.pairs:
            s, d = pair.source_index, pair.destination_index
            with self.subTest(pair=(s, d)):
                self.assertEqual(pair, MatrixPair(s, d, RouteStatus.NO_ROUTE, None, None, None)
                                 if (s, d) in unreachable
                                 else MatrixPair(s, d, RouteStatus.OK, 1000 * (s + 1) + d, 100 * (s + 1) + d, 0))

    def test_cells_that_are_wrong_or_missing(self):
        nan, infinite = float("nan"), float("inf")
        for changes in (
            {"source_index": 1}, {"target_index": 1}, {"source_index": 3}, {"target_index": -1},
            {"source_index": False}, {"target_index": 0.0}, {"source_index": "0"}, {"source_index": None},
            {"distance": True}, {"time": False}, {"distance": -1}, {"time": -1}, {"distance": nan},
            {"time": infinite}, {"distance": "1000"}, {"distance": 10**400}, {"distance": 101, "time": 0},
            {"distance": None, "time": -1}, {"distance": None, "time": "x"},
        ):
            with self.subTest(str(changes)[:60]):
                self.assertFailed(
                    self.changed(lambda data: data["sources_to_targets"][0][0].update(changes)),
                    RouteStatus.INVALID_RESPONSE)
        for name in ("source_index", "target_index", "distance", "time"):
            with self.subTest(missing=name):
                self.assertFailed(self.changed(lambda data: data["sources_to_targets"][0][0].pop(name)),
                                  RouteStatus.INVALID_RESPONSE)

    def test_a_few_metres_may_take_no_time(self):
        result = self.changed(lambda data: data["sources_to_targets"][0][0].update(distance=4, time=0))
        self.assertEqual((result.pairs[0].distance_metres, result.pairs[0].duration_seconds), (4, 0))

    def test_wrong_dimensions(self):
        for name, change in {
            "row missing": lambda rows: rows.pop(), "row twice": lambda rows: rows.append(rows[0]),
            "cell missing": lambda rows: rows[1].pop(), "cell twice": lambda rows: rows[1].append(rows[1][0]),
            "cell in another row": lambda rows: rows[0].append(rows[1].pop()),
            "no row": lambda rows: rows.__setitem__(0, None), "no cell": lambda rows: rows[0].__setitem__(0, None),
            "empty": lambda rows: rows.clear(),
        }.items():
            with self.subTest(name):
                self.assertFailed(self.changed(lambda data: change(data["sources_to_targets"])),
                                  RouteStatus.INVALID_RESPONSE)

    def test_answers_about_something_else(self):
        for changes in (
            {"mode": "drive"}, {"units": "imperial"}, {"distance_units": "miles"}, {"sources_to_targets": None},
            {"sources": places(WORKERS[::-1])}, {"targets": places(JOBS[::-1])}, {"sources": places(WORKERS[:2])},
            {"targets": {}}, {"targets": [None, None]}, {"sources": [{"original_location": None}] * 3},
            # Latitude and longitude swapped.
            {"targets": [{"original_location": [p.latitude, p.longitude]} for p in JOBS]},
        ):
            with self.subTest(str(changes)[:80]):
                self.assertFailed(self.matrix(answer(WORKERS, JOBS, **changes)), RouteStatus.INVALID_RESPONSE)

    def test_malformed_bodies(self):
        for response in (httpx.Response(200, text="<html>"), httpx.Response(200, content=b"\xff"),
                         httpx.Response(200, text="[" * 200_000), [], None, {}):
            self.assertFailed(self.matrix(response), RouteStatus.INVALID_RESPONSE)
        with patch.object(geoapify_routing, "MAX_RESPONSE_BYTES", 50):
            self.assertFailed(self.matrix(answer(WORKERS, JOBS)), RouteStatus.INVALID_RESPONSE)

    def test_snapping_is_known_only_if_geoapify_says_so(self):
        def move(data):
            data["sources"][1]["location"][1] += 0.01  # about 1112 m north
            data["targets"][1]["location"] = [True, False]

        moved = [pair.snapped_metres for pair in self.changed(move).pairs]
        self.assertEqual((moved[0], moved[4], moved[1::2]), (0, 0, [None, None, None]))
        self.assertAlmostEqual(moved[2], 1112, delta=1)

        def forget(data):
            del data["sources"], data["targets"]

        result = self.changed(forget)
        self.assertTrue(result.ok)
        self.assertEqual({pair.snapped_metres for pair in result.pairs}, {None})

    def test_http_errors(self):
        for status, message, expected in (
            (400, "Matrix is too big. Matrix size should not exceed 1000 elements", RouteStatus.MATRIX_TOO_LARGE),
            (400, "Too long distance between locations. Distance should", RouteStatus.DISTANCE_LIMIT_EXCEEDED),
            (400, "Too long sum distance. Sum distance of all", RouteStatus.DISTANCE_LIMIT_EXCEEDED),
            (400, '"sources" is required', RouteStatus.REQUEST_REJECTED),
            # Not documented for a matrix, so it is not taken for "no route at all".
            (400, "No path could be found for input", RouteStatus.REQUEST_REJECTED),
            (401, "Invalid apiKey", RouteStatus.AUTHENTICATION_FAILED),
            (403, "Forbidden", RouteStatus.AUTHENTICATION_FAILED),
            (429, "Quota exceeded", RouteStatus.QUOTA_EXCEEDED),
            (500, "Request failed, please try again later", RouteStatus.PROVIDER_ERROR),
            (302, "", RouteStatus.INVALID_RESPONSE),
        ):
            with self.subTest(status=status, message=message):
                self.requests.clear()
                self.assertFailed(self.matrix(error(status, message)), expected)
                self.assertEqual(len(self.requests), 1)

    def test_network_failures(self):
        for exception, expected in ((httpx.ReadTimeout("x"), RouteStatus.TIMEOUT),
                                    (httpx.ConnectError("x"), RouteStatus.NETWORK_ERROR)):
            self.assertFailed(self.matrix(exception), expected)
        self.assertEqual(len(self.requests), 2)  # no retries

    def test_deadline_cancels_the_request(self):
        """Shared with single routes, whose tests cover it in detail."""

        cancelled = []

        async def handle(request):
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                cancelled.append(request)
                raise

        config = {**settings.GEOAPIFY_ROUTING, "TIMEOUT_SECONDS": 0.1}
        with override_settings(GEOAPIFY_ROUTING=config):
            result = find_matrix(WORKERS, JOBS, "walk", transport=httpx.MockTransport(handle))
        self.assertFailed(result, RouteStatus.TIMEOUT)
        self.assertEqual(len(cancelled), 1)

    def test_key_and_places_are_not_logged(self):
        leak = f"85.32456,27.71234 {KEY} https://api.geoapify.com/"
        shown = [repr(self.matrix(response)) for response in (
            answer(WORKERS, JOBS), error(500, leak), error(400, leak), httpx.ConnectError(leak), {"sources": leak},
        )]
        self.assertIn("Geoapify matrix failed: network_error", self.log.getvalue())
        for text in (self.log.getvalue(), *shown):
            for secret in (KEY, "27.71234", "85.32456", "27.67111", "api.geoapify.com"):
                self.assertNotIn(secret, text)

    def test_the_real_client_is_blocked_in_tests(self):
        with self.assertRaises(LiveRequestBlocked):
            find_matrix(WORKERS, JOBS, "walk")
