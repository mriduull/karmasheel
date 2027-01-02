"""Geoapify routing adapter. Every response is made up; nothing leaves the machine."""

import io
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from decimal import Decimal
from unittest.mock import patch

import httpx
from django.conf import settings
from django.test import SimpleTestCase, override_settings

from config.offline_tests import LiveRequestBlocked

from . import geoapify_routing
from .geoapify_routing import Coordinates, RouteResult, RouteStatus, TravelMode, find_route

KEY = "not-a-real-key"
MALFORMED_KEYS = [
    *(f"synthetic{character}key" for character in (
        "\u200b", "\n", "\r", "\r\nX-Other: 1", "\t", " ", "\0", "\x1b", "\x7f", "\x85", "\xa0", "é", "क", "\ud800",
    )),
    "synthetic-key\n", " synthetic-key", "\ufeffsynthetic-key", " ", "\t\n",
]
HOME = Coordinates(latitude=27.71234, longitude=85.32456)
JOB = Coordinates(latitude=27.67111, longitude=85.42999)
SECRETS = (KEY, "27.71234", "85.32456", "27.67111", "85.42999", "api.geoapify.com")


def point(coordinates):
    return {"lat": coordinates.latitude, "lon": coordinates.longitude}


def body(**changes):
    route = {
        "mode": "walk", "distance": 14210, "distance_units": "meters", "time": 9904.11,
        "geometry": [[point(HOME), point(JOB)]], **changes,
    }
    return {"properties": {"mode": "walk"}, "results": [
        {key: value for key, value in route.items() if value is not ...}
    ]}


def error(status, message):
    return httpx.Response(status, json={"statusCode": status, "error": "Error", "message": message})


@override_settings(GEOAPIFY_ROUTING={"ENABLED": True, "API_KEY": KEY, "TIMEOUT_SECONDS": 5.0})
class RoutingTests(SimpleTestCase):
    def setUp(self):
        self.requests = []
        # Everything that any logger writes, down to DEBUG.
        self.log = io.StringIO()
        handler, root = logging.StreamHandler(self.log), logging.getLogger()
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        self.addCleanup(root.removeHandler, handler)

    def route(self, answer=None, origin=HOME, destination=JOB, mode="walk"):
        def handle(request):
            self.requests.append(request)
            if isinstance(answer, Exception):
                raise answer
            return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

        return find_route(origin, destination, mode, transport=httpx.MockTransport(handle))

    def assertFailed(self, result, status):
        self.assertEqual(result, RouteResult(status, None, None, None))
        self.assertFalse(result.ok)

    def assertNothingLeaked(self, *texts):
        for text in (self.log.getvalue(), *texts):
            for secret in SECRETS:
                self.assertNotIn(secret, text)

    def test_distance_and_duration(self):
        result = self.route(body())
        self.assertTrue(result.ok)
        self.assertEqual((result.distance_metres, result.duration_seconds), (14210.0, 9904.11))
        self.assertEqual(result.snapped_metres, 0)

    def test_request_puts_latitude_first(self):
        self.route(body())
        (request,) = self.requests
        self.assertEqual((request.method, request.url.host, request.url.path),
                         ("GET", "api.geoapify.com", "/v1/routing"))
        self.assertEqual(dict(request.url.params), {
            "waypoints": "27.71234,85.32456|27.67111,85.42999",
            "mode": "walk", "units": "metric", "format": "json", "apiKey": KEY,
        })

    def test_numbers_are_sent_plainly_and_rounded(self):
        self.route(body(), Coordinates(Decimal("27.123456789"), 1e-7), Coordinates(-90, 180))
        self.assertEqual(self.requests[0].url.params["waypoints"], "27.12346,0.00000|-90.00000,180.00000")

    def test_supported_modes(self):
        self.assertEqual([mode.value for mode in TravelMode], ["walk", "bicycle", "motorcycle", "drive"])
        for mode in TravelMode:
            for given in (mode, mode.value):
                with self.subTest(given):
                    self.requests.clear()
                    self.assertTrue(self.route(body(mode=mode.value), mode=given).ok)
                    self.assertEqual(self.requests[0].url.params["mode"], mode.value)

    def test_other_modes_are_refused_and_not_replaced(self):
        for mode in ("transit", "bus", "scooter", "cycling", "WALK", "", None):
            with self.subTest(mode):
                self.assertFailed(self.route(body(), mode=mode), RouteStatus.UNSUPPORTED_MODE)
        self.assertEqual(self.requests, [])

    def test_invalid_coordinates_are_not_sent(self):
        nan, infinite = float("nan"), float("inf")
        for bad in (
            Coordinates(90.01, 85), Coordinates(-91, 85), Coordinates(27, 180.01), Coordinates(27, -181),
            Coordinates(85.3, 270.7), Coordinates(nan, 85), Coordinates(27, infinite),
            Coordinates(Decimal("NaN"), 85), Coordinates(Decimal("sNaN"), 85), Coordinates(None, 85),
            Coordinates("27.7", "85.3"), Coordinates(True, 85), (27.7, 85.3), None,
        ):
            with self.subTest(type(bad).__name__):
                self.assertFailed(self.route(body(), origin=bad), RouteStatus.INVALID_COORDINATES)
                self.assertFailed(self.route(body(), destination=bad), RouteStatus.INVALID_COORDINATES)
        self.assertEqual(self.requests, [])

    def test_disabled_or_without_a_key(self):
        for changes, status in (({"ENABLED": False}, RouteStatus.DISABLED),
                                ({"API_KEY": ""}, RouteStatus.NOT_CONFIGURED)):
            with self.subTest(status), override_settings(
                GEOAPIFY_ROUTING={**settings.GEOAPIFY_ROUTING, **changes}
            ):
                self.assertFailed(self.route(body()), status)
        self.assertEqual(self.requests, [])

    def test_malformed_keys_are_refused_before_sending(self):
        for key in MALFORMED_KEYS:
            with self.subTest(ascii(key)), override_settings(
                GEOAPIFY_ROUTING={**settings.GEOAPIFY_ROUTING, "API_KEY": key}
            ):
                result = self.route(body())
                self.assertFailed(result, "invalid_api_key")
                for text in (repr(result), self.log.getvalue()):
                    self.assertNotIn("synthetic", text)
        self.assertEqual(self.requests, [])

    def test_ordinary_keys_are_sent_unchanged(self):
        for key in ("0123456789abcdef", "a-b_c.d~e", "!%+/=&?#%", "x"):
            with self.subTest(key), override_settings(
                GEOAPIFY_ROUTING={**settings.GEOAPIFY_ROUTING, "API_KEY": key}
            ):
                self.assertTrue(self.route(body()).ok)
                self.assertEqual(self.requests[-1].url.params["apiKey"], key)

    def test_no_route(self):
        for message in (
            "No path could be found for input",
            "No suitable edges near location. Please check waypoint coordinate order (lat/lon).",
            "Too long distance between locations. Distance should not exceed 100000 meters",
        ):
            with self.subTest(message):
                self.assertFailed(self.route(error(400, message)), RouteStatus.NO_ROUTE)
        self.assertFailed(self.route({"results": []}), RouteStatus.NO_ROUTE)

    def test_http_errors(self):
        for status, message, expected in (
            (400, "Failed to parse location", RouteStatus.INVALID_COORDINATES),
            (400, '"waypoints" is required', RouteStatus.REQUEST_REJECTED),
            (404, "Not Found", RouteStatus.REQUEST_REJECTED),
            (401, "Invalid apiKey", RouteStatus.AUTHENTICATION_FAILED),
            (403, "Forbidden", RouteStatus.AUTHENTICATION_FAILED),
            (429, "Quota exceeded", RouteStatus.QUOTA_EXCEEDED),
            (500, "Request failed, please try again later", RouteStatus.PROVIDER_ERROR),
            (503, "No path could be found for input", RouteStatus.PROVIDER_ERROR),
        ):
            with self.subTest(status=status, message=message):
                self.assertFailed(self.route(error(status, message)), expected)
        for answer in (httpx.Response(400, text="<html>"), httpx.Response(400, json=["x"])):
            self.assertFailed(self.route(answer), RouteStatus.REQUEST_REJECTED)

    def test_redirects_are_not_followed(self):
        answer = httpx.Response(302, headers={"Location": "https://example.com/"})
        self.assertFailed(self.route(answer), RouteStatus.INVALID_RESPONSE)
        self.assertEqual(len(self.requests), 1)

    def test_malformed_responses(self):
        huge = "9" * 400
        for answer in (
            httpx.Response(200, text="<html>"), httpx.Response(200, content=b"\xff\xfe\x00"),
            httpx.Response(200, text='{"results": [{"distance": NaN, "time": 5}]}'),
            httpx.Response(200, text='{"results": [{"distance": %s, "time": 5}]}' % huge),
            httpx.Response(200, text="[" * 200_000),
            httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"not gzip")),
            [], None, {}, {"results": None}, {"results": {}}, {"results": [None]},
            body(distance=...), body(time=...), body(distance=None), body(time="9904"),
            body(distance=True), body(distance=-1), body(time=-0.5), body(time=0),
            body(distance_units="miles"), body(mode="drive"),
        ):
            with self.subTest(str(answer)[:80]):
                self.assertFailed(self.route(answer), RouteStatus.INVALID_RESPONSE)
        with patch.object(geoapify_routing, "MAX_RESPONSE_BYTES", 50):
            self.assertFailed(self.route(body()), RouteStatus.INVALID_RESPONSE)

    def test_network_failures(self):
        leak = f"https://api.geoapify.com/v1/routing?waypoints=27.71234,85.32456&apiKey={KEY}"
        for exception, expected in (
            (httpx.ConnectTimeout(leak), RouteStatus.TIMEOUT),
            (httpx.ReadTimeout(leak), RouteStatus.TIMEOUT),
            (httpx.ConnectError(leak), RouteStatus.NETWORK_ERROR),
            (httpx.RemoteProtocolError(leak), RouteStatus.NETWORK_ERROR),
        ):
            with self.subTest(type(exception).__name__):
                result = self.route(exception)
                self.assertFailed(result, expected)
                self.assertNothingLeaked(repr(result))
        self.assertEqual(len(self.requests), 4)  # no retries

    def test_key_and_places_are_not_logged(self):
        self.route(body())
        self.route(error(500, f"Failed for 27.71234,85.32456 with {KEY}"))
        self.assertNothingLeaked(repr(HOME), str(JOB))
        self.assertIn("Geoapify routing failed: provider_error", self.log.getvalue())

    def test_other_requests_are_still_logged(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(200))
        with httpx.Client(transport=transport) as client:
            client.get("https://example.com/")
        self.assertIn("example.com", self.log.getvalue())

    def test_a_route_that_starts_somewhere_else_says_so(self):
        moved = Coordinates(HOME.latitude + 0.01, HOME.longitude)
        result = self.route(body(geometry=[[point(moved), point(JOB)]]))
        self.assertTrue(result.ok)
        self.assertAlmostEqual(result.snapped_metres, 1112, delta=1)

    def test_malformed_geometry_gives_no_snapping_distance(self):
        good, nan, infinite = point(HOME), float("nan"), float("inf")
        bad_points = [
            {"lat": True, "lon": False}, {"lat": True, "lon": 85.3}, {"lat": 27.7, "lon": False},
            {"lat": nan, "lon": 85.3}, {"lat": 27.7, "lon": infinite}, {"lat": 27.7, "lon": -infinite},
            {"lat": 90.01, "lon": 85.3}, {"lat": 27.7, "lon": -180.01}, {"lat": 10**400, "lon": 85.3},
            {"lat": "27.7", "lon": "85.3"}, {"lat": None, "lon": 85.3}, {"lat": 27.7}, {}, [85.3, 27.7], None,
        ]
        geometries = [[[bad, good]] for bad in bad_points] + [[[good, bad]] for bad in bad_points]
        for geometry in (*geometries, ..., None, [], [[]], [[good], []], [None], {}, "x", 5, True):
            with self.subTest(str(geometry)[:80]):
                # Not json=...: httpx refuses to write NaN, but json.loads reads it.
                result = self.route(httpx.Response(200, text=json.dumps(body(geometry=geometry))))
                self.assertEqual(result, RouteResult(RouteStatus.OK, 14210, 9904.11, None))

    def test_whole_numbers_and_several_lines_are_valid_geometry(self):
        middle = {"lat": 27.7, "lon": 85.4}
        result = self.route(
            body(geometry=[[{"lat": 27, "lon": 85}, middle], [middle, {"lat": 28, "lon": 85}]]),
            Coordinates(27, 85), Coordinates(28, 85),
        )
        self.assertEqual(result.snapped_metres, 0)

    def test_the_real_client_is_blocked_in_tests(self):
        with self.assertRaises(LiveRequestBlocked):
            find_route(HOME, JOB, "walk")


class DeadlineTests(SimpleTestCase):
    """Slow answers from a server on this machine, over real connections."""

    TIMEOUT = 0.5
    OK = json.dumps(body()).encode()
    HEADERS = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(OK)

    def ask(self, *parts):
        """Send ``(delay, bytes)`` parts; return the result, the time and the server's view."""

        seen = {"requests": 0, "closed": False}

        def serve():
            connection, _ = server.accept()
            with connection:
                connection.settimeout(3)
                seen["requests"] += connection.recv(65536).startswith(b"GET ")
                try:
                    for delay, data in parts:
                        time.sleep(delay)
                        connection.sendall(data)
                    seen["closed"] = connection.recv(1) == b""
                except ConnectionError:
                    seen["closed"] = True
            server.settimeout(0.1)
            try:
                server.accept()[0].close()
                seen["requests"] += 1
            except TimeoutError:
                pass

        with socket.create_server(("127.0.0.1", 0)) as server:
            thread = threading.Thread(target=serve)
            before = threading.active_count()
            thread.start()
            config = {"ENABLED": True, "API_KEY": KEY, "TIMEOUT_SECONDS": self.TIMEOUT}
            url = "http://127.0.0.1:%d/" % server.getsockname()[1]
            with override_settings(GEOAPIFY_ROUTING=config), patch.object(geoapify_routing, "URL", url):
                start = time.monotonic()
                result = find_route(HOME, JOB, "walk")
                elapsed = time.monotonic() - start
            thread.join()
        self.assertEqual(threading.active_count(), before)
        self.assertEqual(seen, {"requests": 1, "closed": True})  # no retry, connection closed
        return result, elapsed

    def assertTimesOut(self, *parts):
        result, elapsed = self.ask(*parts)
        self.assertEqual(result, RouteResult(RouteStatus.TIMEOUT))
        self.assertGreaterEqual(elapsed, self.TIMEOUT)
        # Generous for a busy machine, but well before the slow answers below end.
        self.assertLess(elapsed, self.TIMEOUT + 1)

    # No single wait below reaches the limit, except in the first test.

    def test_no_answer(self):
        self.assertTimesOut((2.5, self.HEADERS + self.OK))

    def test_slow_headers(self):
        slow = [(0.2, b"X-Slow: 1\r\n")] * 15
        self.assertTimesOut((0, b"HTTP/1.1 200 OK\r\n"), *slow, (0, b"Content-Length: 0\r\n\r\n"))

    def test_late_empty_error(self):
        self.assertTimesOut(
            (0.35, b"HTTP/1.1 503 Service Unavailable\r\n"), (0.35, b"Content-Length: 0\r\n\r\n")
        )

    def test_slow_body(self):
        self.assertTimesOut((0, self.HEADERS), *[(0.2, self.OK[i:i + 15]) for i in range(0, len(self.OK), 15)])

    def test_answers_in_time_keep_their_status(self):
        for parts, status in (
            ([(0.1, self.HEADERS), (0.1, self.OK)], RouteStatus.OK),
            ([(0.2, b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")],
             RouteStatus.PROVIDER_ERROR),
        ):
            with self.subTest(status):
                self.assertEqual(self.ask(*parts)[0].status, status)

    @override_settings(GEOAPIFY_ROUTING={"ENABLED": True, "API_KEY": KEY, "TIMEOUT_SECONDS": 0.1})
    def test_late_answer_that_never_yields(self):
        def handle(request):
            time.sleep(0.15)
            return httpx.Response(503)

        result = find_route(HOME, JOB, "walk", transport=httpx.MockTransport(handle))
        self.assertEqual(result, RouteResult(RouteStatus.TIMEOUT))


class RoutingSettingsTests(SimpleTestCase):
    def load(self, **environment):
        # Without .env, which may set the same names.
        names = ("GEOAPIFY_ROUTING_ENABLED", "GEOAPIFY_ROUTING_API_KEY",
                 "GEOAPIFY_ROUTING_TIMEOUT_SECONDS", "GEOAPIFY_MATRIX_MAX_PAIRS")
        code = (
            "import dotenv; dotenv.load_dotenv = lambda *a, **k: None\n"
            "import json, config.test_settings, config.settings as s; print(json.dumps(s.GEOAPIFY_ROUTING))"
        )
        return subprocess.run(
            [sys.executable, "-c", code], cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=60,
            env={**{k: v for k, v in os.environ.items() if k not in names}, **environment},
        )

    def test_off_by_default_and_the_frontend_key_is_not_used(self):
        result = self.load(VITE_GEOAPIFY_API_KEY=KEY)
        self.assertEqual(json.loads(result.stdout), {
            "ENABLED": False, "API_KEY": "", "TIMEOUT_SECONDS": 10.0, "MATRIX_MAX_PAIRS": 100,
        })

    def test_the_key_is_not_repaired(self):
        for given in (" synthetic-key", "synthetic-key\n", "synthetic\u200bkey", " "):
            with self.subTest(ascii(given)):
                result = self.load(GEOAPIFY_ROUTING_API_KEY=given)
                self.assertEqual(json.loads(result.stdout)["API_KEY"], given)

    def test_timeout_must_be_sensible(self):
        for value in ("0", "-1", "61", "nan", "inf"):
            with self.subTest(value):
                result = self.load(GEOAPIFY_ROUTING_TIMEOUT_SECONDS=value)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("GEOAPIFY_ROUTING_TIMEOUT_SECONDS must be", result.stderr)

    def test_matrix_limit_stays_within_that_of_geoapify(self):
        for value in ("0", "1001"):
            with self.subTest(value):
                result = self.load(GEOAPIFY_MATRIX_MAX_PAIRS=value)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("GEOAPIFY_MATRIX_MAX_PAIRS must be", result.stderr)
