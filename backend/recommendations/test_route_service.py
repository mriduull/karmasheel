"""Guarded routing service. The provider is made up; nothing leaves the machine.

``ProcessTests`` needs PostgreSQL and real processes, and is skipped on SQLite:
    manage.py test recommendations.test_route_service --settings=config.ci_postgres_settings
"""

import hashlib
import io
import json
import multiprocessing
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.conf import settings
from django.core.management import call_command
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from . import route_service
from .geoapify_routing import Coordinates, RouteStatus
from .models import CachedRoute, RouteClaim, RouteGate, RouteRequest
from .route_service import GuardedMatrix, GuardedRoute, forget_location, guarded_matrix, guarded_route, prune

A, B, C = Coordinates(27.71234, 85.32456), Coordinates(27.65001, 85.31002), Coordinates(27.69003, 85.35004)
X, Y, Z = Coordinates(27.67111, 85.42999), Coordinates(27.72222, 85.36666), Coordinates(27.70707, 85.40404)
SECRET = "synthetic-hmac-secret-of-more-than-32-characters"
ROUTING = {"ENABLED": True, "API_KEY": "not-a-real-key", "TIMEOUT_SECONDS": 5.0, "MATRIX_MAX_PAIRS": 100}
POLICY = {"HMAC_KEY": SECRET, "ROUTE_TTL_SECONDS": 604800, "NO_ROUTE_TTL_SECONDS": 3600,
          "CREDITS_PER_DAY": 2000, "VISITOR_CREDITS_PER_DAY": 200, "REQUESTS_PER_SECOND": 100,
          "MAX_CONCURRENT_REQUESTS": 100}


def metres(origin, destination):
    """A made-up distance that differs for every pair and direction."""
    return round(1e5 * abs(2 * origin[0] - destination[0] + 3 * origin[1] - destination[1])) % 90_000 + 1000


class Provider:
    """Answers like Geoapify. ``unreachable`` and ``distances`` hold (lat, lon) pairs."""

    def __init__(self, unreachable=(), distances=None, failure=None, before=None):
        self.unreachable, self.distances = set(unreachable), distances or {}
        self.failure, self.before = failure, before
        self.requests = []
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request):
        self.requests.append(request)
        if self.before:
            self.before()
        if isinstance(self.failure, BaseException):
            raise self.failure
        if self.failure:
            return self.failure
        if request.method == "GET":
            origin, destination = (
                tuple(map(float, point.split(","))) for point in request.url.params["waypoints"].split("|"))
            distance = self.distance(origin, destination)
            if distance is None:
                return httpx.Response(400, json={"message": "No path could be found for input"})
            return httpx.Response(200, json={"results": [{"distance": distance, "time": distance / 5}]})
        body = json.loads(request.content)
        origins, destinations = (
            [tuple(reversed(item["location"])) for item in body[name]] for name in ("sources", "targets"))
        return httpx.Response(200, json={"sources_to_targets": [
            [{"source_index": s, "target_index": d, "distance": distance, "time": distance and distance / 5}
             for d, distance in enumerate(self.distance(origin, target) for target in destinations)]
            for s, origin in enumerate(origins)
        ]})

    def distance(self, origin, destination):
        if (origin, destination) in self.unreachable:
            return None
        return self.distances.get((origin, destination), metres(origin, destination))


def at(point):
    return point.latitude, point.longitude


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY)
class ServiceTests(TestCase):
    def setUp(self):
        self.time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock = patch.object(route_service, "_now", lambda: self.time)
        clock.start()
        self.addCleanup(clock.stop)
        self.provider = Provider()
        self.during = None  # called once, after the authorization and before the request
        for name in ("find_route", "find_matrix"):
            adapter = patch.object(route_service, name, self.interrupted(getattr(route_service, name)))
            adapter.start()
            self.addCleanup(adapter.stop)

    def interrupted(self, find):
        def wrapper(*args, **kwargs):
            during, self.during = self.during, None
            if during:
                during()
            return find(*args, **kwargs)

        return wrapper

    def later(self, **delta):
        self.time += timedelta(**delta)

    def route(self, origin=A, destination=X, mode="walk"):
        return guarded_route(origin, destination, mode, transport=self.provider.transport)

    def matrix(self, sources, destinations, mode="walk"):
        return guarded_matrix(sources, destinations, mode, transport=self.provider.transport)

    def policy(self, **changes):
        return override_settings(ROUTE_SERVICE={**POLICY, **changes})

    def credits(self):
        return [request.credits for request in RouteRequest.objects.order_by("reserved_at")]

    def assertRoute(self, route, origin, destination, from_cache):
        distance = metres(at(origin), at(destination))
        self.assertEqual((route.status, route.distance_metres, route.duration_seconds, route.from_cache),
                         (RouteStatus.OK, distance, distance / 5, from_cache))

    # Cache

    def test_second_lookup_comes_from_the_cache_and_is_free(self):
        self.assertRoute(self.route(), A, X, False)
        self.assertRoute(self.route(), A, X, True)
        self.assertEqual((len(self.provider.requests), self.credits()), (1, [1]))
        self.assertFalse(RouteClaim.objects.exists())

    def test_direction_mode_and_profile_have_their_own_entries(self):
        self.route()
        self.assertRoute(self.route(X, A), X, A, False)
        self.assertRoute(self.route(mode="drive"), A, X, False)
        with patch.object(route_service, "PROFILE", "another"):
            self.assertRoute(self.route(), A, X, False)
        with self.policy(HMAC_KEY="another-" + SECRET):
            self.assertRoute(self.route(), A, X, False)
        self.assertEqual((len(self.provider.requests), CachedRoute.objects.count()), (5, 5))

    def test_entries_expire(self):
        self.route()
        self.later(days=7, seconds=-1)
        self.assertTrue(self.route().from_cache)
        self.later(seconds=1)
        self.assertFalse(self.route().from_cache)
        self.assertTrue(self.route().from_cache)
        self.assertEqual(CachedRoute.objects.count(), 1)

    def test_no_route_is_cached_for_an_hour_without_numbers(self):
        self.provider = Provider(unreachable=[(at(A), at(X))])
        self.assertEqual(self.route(), GuardedRoute(RouteStatus.NO_ROUTE))
        self.later(minutes=59)
        self.assertEqual(self.route(), GuardedRoute(RouteStatus.NO_ROUTE, from_cache=True))
        self.later(minutes=1)
        self.assertFalse(self.route().from_cache)

    def test_the_same_place_written_differently_is_one_entry(self):
        self.route()
        self.assertTrue(self.route(Coordinates(27.712340001, 85.324559999)).from_cache)
        self.route(Coordinates(0.0, 0.0), Coordinates(0.0, 0.5))
        self.assertTrue(self.route(Coordinates(-0.000001, -0.0), Coordinates(0, 0.5)).from_cache)

    def test_nothing_stored_or_logged_reveals_a_place(self):
        with self.assertLogs(level="DEBUG") as logs:
            self.route()
            self.matrix([A, B], [X, Y])
            self.provider.failure = httpx.Response(500, text="27.71234 not-a-real-key")
            self.route(C, X)
        stored = [str(row) for model in (CachedRoute, RouteRequest, RouteClaim, RouteGate)
                  for row in model.objects.values()]
        self.assertGreater(len(stored), 5)
        for text in (*stored, *logs.output):
            for secret in ("27.7", "85.3", "27.6", "85.4", "not-a-real-key", SECRET, "http"):
                # Measurements and times contain digits, but not these.
                self.assertNotIn(secret, text)
        row = CachedRoute.objects.first()
        self.assertRegex(row.key + row.origin_key + row.destination_key, "^[0-9a-f]{192}$")

        self.assertFalse(CachedRoute.objects.filter(
            origin_key=hashlib.sha256(b"point|27.71234|85.32456").hexdigest()).exists())

    def test_the_database_refuses_inconsistent_rows(self):
        for status, distance in (("ok", None), ("no_route", 5), ("timeout", None), ("ok", -1)):
            with self.subTest(status=status), self.assertRaises(IntegrityError), transaction.atomic():
                CachedRoute.objects.create(key="k", status=status, distance_metres=distance,
                                           created_at=self.time, expires_at=self.time)

    def test_forget_location(self):
        self.matrix([A, B], [X, Y])
        self.assertEqual(forget_location(A), 2)
        self.assertEqual(forget_location(X), 1)
        self.assertEqual(CachedRoute.objects.count(), 1)

    def test_forgetting_a_place_also_drops_a_running_lookup(self):
        self.during = lambda: forget_location(A)
        self.assertTrue(self.matrix([A, B], [X]).routes)
        self.assertEqual([row.origin_key for row in CachedRoute.objects.all()], [route_service._point_key(B)])

    def test_prune_is_limited(self):
        self.matrix([A, B, C], [X])
        self.later(days=8)
        self.route(A, Y)
        self.assertEqual(prune(limit=2), (2, 1))
        output = io.StringIO()
        call_command("prune_routes", stdout=output)
        self.assertIn("Deleted 1 expired routes and 0 old requests", output.getvalue())
        self.assertEqual((CachedRoute.objects.count(), RouteRequest.objects.count()), (1, 1))

    def test_prune_keeps_what_still_counts(self):
        self.route()
        self.later(hours=25)
        prune()
        self.assertEqual((CachedRoute.objects.count(), RouteRequest.objects.count()), (1, 1))

    # Matrix

    def test_routes_and_matrices_share_the_cache(self):
        self.route(A, X)
        result = self.matrix([A], [X, Y])
        self.assertEqual(result.status, RouteStatus.OK)
        self.assertRoute(result.routes[0][0], A, X, True)
        self.assertRoute(result.routes[0][1], A, Y, False)
        self.assertRoute(self.route(A, Y), A, Y, True)
        body = json.loads(self.provider.requests[1].content)
        self.assertEqual((len(body["sources"]), len(body["targets"])), (1, 1))

    def test_only_the_smallest_matrix_with_all_unknown_pairs_is_sent_and_paid(self):
        self.matrix([A, B, C], [X])
        self.matrix([A], [Y, Z])
        # Unknown: B-Y, B-Z, C-Y, C-Z.
        result = self.matrix([A, B, C], [X, Y, Z])
        body = json.loads(self.provider.requests[-1].content)
        self.assertEqual((len(body["sources"]), len(body["targets"])), (2, 2))
        self.assertEqual(RouteRequest.objects.order_by("-reserved_credits").first().pair_count, 4)
        for s, origin in enumerate((A, B, C)):
            for d, destination in enumerate((X, Y, Z)):
                self.assertRoute(result.routes[s][d], origin, destination, s == 0 or d == 0)
        self.assertEqual(sum(self.credits()), 3 + 2 + 4)

    def test_known_pairs_inside_the_matrix_are_paid_and_keep_their_result(self):
        self.route(A, X)
        self.route(B, Y)
        created = set(CachedRoute.objects.values_list("key", "created_at"))
        self.later(minutes=1)
        result = self.matrix([A, B], [X, Y])
        self.assertEqual([[route.from_cache for route in row] for row in result.routes],
                         [[True, False], [False, True]])
        request = RouteRequest.objects.order_by("reserved_at").last()
        self.assertEqual((request.pair_count, request.reserved_credits, request.credits), (4, 8, 4))
        self.assertLess(created, set(CachedRoute.objects.values_list("key", "created_at")))

    def test_repeated_points_are_sent_once(self):
        result = self.matrix([A, A, B], [X, X])
        body = json.loads(self.provider.requests[0].content)
        self.assertEqual((len(body["sources"]), len(body["targets"])), (2, 1))
        self.assertRoute(result.routes[1][1], A, X, False)
        self.assertRoute(result.routes[2][0], B, X, False)

    def test_unreachable_pairs_do_not_affect_the_others(self):
        self.provider = Provider(unreachable=[(at(A), at(Y))])
        result = self.matrix([A, B], [X, Y])
        self.assertEqual(result.status, RouteStatus.OK)
        self.assertEqual(result.routes[0][1], GuardedRoute(RouteStatus.NO_ROUTE))
        self.assertRoute(result.routes[1][1], B, Y, False)
        self.later(hours=2)
        self.assertEqual([route.from_cache for route in self.matrix([A, B], [X, Y]).routes[0]], [True, False])

    def test_a_failed_matrix_still_gives_the_known_pairs(self):
        self.route(A, X)
        self.provider.failure = httpx.Response(503)
        result = self.matrix([A], [X, Y])
        self.assertEqual(result.status, RouteStatus.PROVIDER_ERROR)
        self.assertRoute(result.routes[0][0], A, X, True)
        self.assertEqual(result.routes[0][1], GuardedRoute(RouteStatus.PROVIDER_ERROR))

    # Credits

    def test_base_credits(self):
        north = [Coordinates(27.7 + n / 1000, 85.3) for n in range(15)]
        east = [Coordinates(27.7, 85.4 + n / 1000) for n in range(12)]
        with override_settings(GEOAPIFY_ROUTING={**ROUTING, "MATRIX_MAX_PAIRS": 1000}):
            self.matrix(north, east)
        request = RouteRequest.objects.get()
        self.assertEqual((request.pair_count, request.reserved_credits, request.credits), (180, 330, 150))

    def test_surcharge_is_reserved_and_corrected(self):
        far = Coordinates(27.7, 95.0)  # about 954 km in a straight line: 1 + 5 credits
        for distance, charged in ((499_999, 1), (500_000, 2), (1_700_000, 4), (9_000_000, 19)):
            with self.subTest(distance):
                CachedRoute.objects.all().delete()
                self.provider = Provider(distances={(at(A), at(far)): distance})
                self.later(minutes=1)
                self.assertEqual(self.route(A, far, "drive").distance_metres, distance)
                request = RouteRequest.objects.order_by("reserved_at").last()
                self.assertEqual((request.reserved_credits, request.credits), (7, charged))

    def test_pairs_without_a_route_keep_their_reservation(self):
        self.provider = Provider(unreachable=[(at(A), at(X))])
        self.route(A, X)
        self.later(minutes=1)
        self.matrix([A], [Y, X], "drive")
        self.assertEqual(self.credits(), [2, 3])  # 2 base, 1 for the unreachable pair

    def test_failures_keep_the_reservation_and_are_not_cached(self):
        for failure, status in (
            (httpx.ReadTimeout("x"), RouteStatus.TIMEOUT), (httpx.ConnectError("x"), RouteStatus.NETWORK_ERROR),
            (httpx.Response(401), RouteStatus.AUTHENTICATION_FAILED), (httpx.Response(500), RouteStatus.PROVIDER_ERROR),
            (httpx.Response(429), RouteStatus.QUOTA_EXCEEDED), (httpx.Response(400), RouteStatus.REQUEST_REJECTED),
            (httpx.Response(200, text="?"), RouteStatus.INVALID_RESPONSE),
        ):
            with self.subTest(status):
                RouteRequest.objects.all().delete()
                self.provider = Provider(failure=failure)
                self.assertEqual(self.route(), GuardedRoute(status))
                self.assertEqual(self.credits(), [2])
                self.assertIsNotNone(RouteRequest.objects.get().finished_at)
        self.assertFalse(CachedRoute.objects.exists() or RouteClaim.objects.exists())

    def test_an_unexpected_error_keeps_the_reservation_and_ends_the_claim(self):
        self.provider.failure = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.route()
        self.assertEqual((self.credits(), RouteClaim.objects.count()), ([2], 0))
        self.assertIsNotNone(RouteRequest.objects.get().finished_at)

    def test_credits_are_released_if_the_adapter_sent_nothing(self):
        begin = route_service._begin

        def switched_off_meanwhile(*args):
            plan = begin(*args)
            switch.enable()
            self.addCleanup(switch.disable)
            return plan

        switch = override_settings(GEOAPIFY_ROUTING={**ROUTING, "ENABLED": False})
        with patch.object(route_service, "_begin", switched_off_meanwhile):
            self.assertEqual(self.route(), GuardedRoute(RouteStatus.DISABLED))
        self.assertEqual((self.credits(), self.provider.requests), ([0], []))

    def test_budget_is_checked_before_sending_and_frees_up_after_a_day(self):
        with self.policy(CREDITS_PER_DAY=4):
            self.matrix([A], [X, Y])  # reserves 4, costs 2
            self.assertEqual(self.route(B, X).status, RouteStatus.OK)  # 2 + 2, costs 1
            self.assertEqual(self.route(C, X), GuardedRoute(RouteStatus.BUDGET_EXHAUSTED))
            self.assertRoute(self.route(A, X), A, X, True)
            with override_settings(GEOAPIFY_ROUTING={**ROUTING, "API_KEY": "another-key"}):
                self.assertEqual(self.route(C, X).status, RouteStatus.BUDGET_EXHAUSTED)
            self.later(hours=24, seconds=-1)
            self.assertEqual(self.route(C, X).status, RouteStatus.BUDGET_EXHAUSTED)
            self.assertEqual(len(self.provider.requests), 2)
            self.later(seconds=1)
            self.assertEqual(self.route(C, X).status, RouteStatus.OK)

    # Limits and ownership

    def test_rate_counts_until_a_second_after_the_end(self):
        with self.policy(REQUESTS_PER_SECOND=2):
            self.route(A, X)
            self.during = lambda: self.later(seconds=3)
            self.route(A, Y)
            self.assertEqual(self.route(B, X).status, RouteStatus.OK)
            self.assertEqual(self.route(B, Y), GuardedRoute(RouteStatus.RATE_LIMITED))
            self.later(seconds=1)
            self.assertEqual(self.route(B, Y).status, RouteStatus.OK)

    def test_lookups_during_a_request(self):
        seen = {}

        def meanwhile():
            seen["same"] = self.route(A, X)
            seen["overlapping"] = self.matrix([A, B], [X])
            with self.policy(MAX_CONCURRENT_REQUESTS=1):
                seen["other"] = self.route(B, X)

        self.during = meanwhile
        self.assertEqual(self.route(A, X).status, RouteStatus.OK)
        self.assertEqual(seen["same"], GuardedRoute(RouteStatus.IN_PROGRESS))
        self.assertEqual(seen["overlapping"].status, RouteStatus.IN_PROGRESS)
        self.assertEqual(seen["other"], GuardedRoute(RouteStatus.BUSY))
        self.assertEqual(len(self.provider.requests), 1)

    def test_a_late_owner_changes_only_its_own_request(self):
        """The first owner stalls beyond its lease; a second one takes over."""

        newer = Provider(distances={(at(A), at(X)): 7777})

        def stall():
            self.later(seconds=ROUTING["TIMEOUT_SECONDS"] + route_service.LEASE_MARGIN_SECONDS)
            second = guarded_route(A, X, "walk", transport=newer.transport)
            self.assertEqual((second.distance_metres, second.from_cache), (7777, False))
            self.later(seconds=1)

        self.during = stall
        self.assertRoute(self.route(A, X), A, X, False)
        self.assertEqual(self.route(A, X).distance_metres, 7777)
        self.assertEqual(self.credits(), [1, 1])

        # And while the second owner is still working.
        CachedRoute.objects.all().delete()
        stalled = {}

        def second_is_working():
            first = RouteRequest.objects.order_by("reserved_at")[2]
            plan = stalled["plan"]
            route_service._finish(plan, stalled["permit"], stalled["keys"], RouteStatus.OK, {plan.missing[0]: GuardedRoute(
                RouteStatus.OK, 1111, 11)})
            first.refresh_from_db()
            self.assertIsNotNone(first.finished_at)
            self.assertFalse(CachedRoute.objects.exists())
            self.assertEqual(RouteClaim.objects.count(), 1)

        pair = (route_service._rounded(A), route_service._rounded(X))
        stalled["keys"] = {pair: route_service._pair_key(pair, route_service.TravelMode.WALK)}
        stalled["plan"] = route_service._begin(stalled["keys"])[2]
        stalled["permit"] = route_service._authorize(stalled["plan"])
        self.later(minutes=5)
        self.during = second_is_working
        guarded_route(A, X, "walk", transport=newer.transport)
        self.assertEqual(self.route(A, X).distance_metres, 7777)

    # Lifecycle of a reservation

    def after_reserving(self, action):
        """Do something between the reservation and everything that follows it."""

        begin = route_service._begin

        def wrapper(*args):
            result = begin(*args)
            action()
            return result

        return patch.object(route_service, "_begin", wrapper)

    def test_a_pruned_reservation_is_not_used(self):
        def suspended():
            self.later(hours=49)
            prune()
            self.assertFalse(RouteRequest.objects.exists())

        for look_up in (self.route, lambda: self.matrix([A], [X, Y])):
            with self.after_reserving(suspended):
                result = look_up()
            self.assertEqual(self.provider.requests, [])
            self.assertEqual(result.status, "reservation_lost")
            self.assertFalse(RouteRequest.objects.exists() or CachedRoute.objects.exists())

    def test_settling_twice_changes_nothing(self):
        far = Coordinates(27.7, 95.0)
        self.provider = Provider(distances={(at(A), at(far)): 2_600_000})
        finish = route_service._finish

        def twice(*args):
            finish(*args)
            before = list(RouteRequest.objects.values()), list(CachedRoute.objects.values())
            self.assertEqual(before[0][0]["credits"], 6)
            self.later(minutes=1)
            for status, answers in ((RouteStatus.DISABLED, {}), (RouteStatus.TIMEOUT, {}), args[-2:]):
                finish(*args[:-2], status, answers)
                self.assertEqual((list(RouteRequest.objects.values()), list(CachedRoute.objects.values())), before)

        with patch.object(route_service, "_finish", twice):
            self.assertEqual(self.route(A, far, "drive").status, RouteStatus.OK)

    def test_reservations_that_are_refused_cost_nothing(self):
        lease = ROUTING["TIMEOUT_SECONDS"] + route_service.LEASE_MARGIN_SECONDS

        def finish():
            RouteRequest.objects.filter(finished_at=None).update(finished_at=self.time, credits=0)
            RouteClaim.objects.all().delete()

        for name, action in {
            "expired": lambda: self.later(seconds=lease),
            "one place forgotten": lambda: forget_location(X),
            "finished": finish,
        }.items():
            for look_up in (lambda: self.route(B, X), lambda: self.matrix([A, B], [X, Y])):
                with self.subTest(name), self.after_reserving(action):
                    self.assertEqual(look_up().status, RouteStatus.RESERVATION_LOST)
                    self.assertEqual((self.provider.requests, set(self.credits())), ([], {0}))
                    self.assertFalse(RouteClaim.objects.exists() or CachedRoute.objects.exists())

    def test_a_reservation_that_was_taken_over_is_not_used(self):
        begin = route_service._begin

        def taken_over(*args):
            plan = begin(*args)
            self.later(minutes=5)
            with patch.object(route_service, "_begin", begin):
                self.assertEqual(self.route().status, RouteStatus.OK)
            return plan

        with patch.object(route_service, "_begin", taken_over):
            self.assertEqual(self.route(), GuardedRoute(RouteStatus.RESERVATION_LOST))
        self.assertEqual((len(self.provider.requests), self.credits()), (1, [0, 1]))
        self.assertTrue(self.route().from_cache)

    def test_permission_is_given_once_and_only_its_holder_can_finish(self):
        pair = (route_service._rounded(A), route_service._rounded(X))
        keys = {pair: route_service._pair_key(pair, route_service.TravelMode.WALK)}
        plan = route_service._begin(keys)[2]
        finish = lambda permit: route_service._finish(plan, permit, keys, RouteStatus.DISABLED, {})
        finish(None)
        self.assertEqual(self.credits(), [2])
        permit = route_service._authorize(plan)
        self.assertIsNotNone(permit)
        self.assertIsNone(route_service._authorize(plan))
        for wrong in (None, uuid.uuid4(), plan.request_id):
            finish(wrong)
            self.assertEqual((self.credits(), RouteClaim.objects.count()), ([2], 1))
        self.assertIsNone(RouteRequest.objects.get().finished_at)
        finish(permit)
        self.assertEqual(self.credits(), [0])

    def reserve(self, *pairs):
        pairs = [(route_service._rounded(origin), route_service._rounded(target)) for origin, target in pairs]
        keys = {pair: route_service._pair_key(pair, route_service.TravelMode.WALK) for pair in pairs}
        return route_service._begin(keys)[2], keys

    def claim(self, plan, origin, destination):
        """A claim as another lookup would make it, but owned by this request."""

        pair = route_service._rounded(origin), route_service._rounded(destination)
        RouteClaim.objects.create(
            key=route_service._pair_key(pair, route_service.TravelMode.WALK), request_id=plan.request_id,
            origin_key=route_service._point_key(pair[0]), destination_key=route_service._point_key(pair[1]))

    def test_permission_needs_exactly_the_claims_of_the_plan(self):
        def lose(plan):
            RouteClaim.objects.filter(request_id=plan.request_id).first().delete()

        def swap(*other):
            return lambda plan: (lose(plan), self.claim(plan, *other))

        def give_away(plan):
            other, _ = self.reserve((C, Z))
            RouteClaim.objects.filter(pk=RouteClaim.objects.filter(
                request_id=plan.request_id).first().pk).update(request_id=other.request_id)

        for shape, pairs in (("route", [(A, X)]), ("matrix", [(A, X), (A, Y), (B, X), (B, Y)])):
            for name, change in {
                "another pair": swap(C, Z), "the way back": swap(X, A), "missing": lose,
                "additional": lambda plan: self.claim(plan, C, Z), "owned by another request": give_away,
                "same pair, other places": lambda plan: RouteClaim.objects.filter(
                    request_id=plan.request_id).update(origin_key="0" * 64),
            }.items():
                with self.subTest(name, shape=shape):
                    RouteRequest.objects.all().delete()
                    plan, _ = self.reserve(*pairs)
                    change(plan)
                    self.assertIsNone(route_service._authorize(plan))
                    request = RouteRequest.objects.get(pk=plan.request_id)
                    self.assertEqual((request.credits, request.authorized_at), (0, None))
            with self.subTest("unchanged", shape=shape):
                RouteRequest.objects.all().delete()
                self.assertIsNotNone(route_service._authorize(self.reserve(*pairs)[0]))

    def test_a_lookup_whose_claims_were_exchanged_sends_nothing(self):
        def exchange():
            plan = RouteRequest.objects.get(finished_at=None)
            RouteClaim.objects.filter(request=plan).first().delete()
            plan.request_id = plan.pk
            self.claim(plan, C, Z)

        for look_up in (self.route, lambda: self.matrix([A, B], [X, Y])):
            with self.after_reserving(exchange):
                self.assertEqual(look_up().status, RouteStatus.RESERVATION_LOST)
        self.assertEqual((self.provider.requests, self.credits()), ([], [0, 0]))

    def test_a_permit_belongs_to_one_reservation(self):
        plans = [self.reserve((A, X)), self.reserve((B, Y))]
        permits = [route_service._authorize(plan) for plan, _ in plans]
        self.assertEqual(len(set(RouteRequest.objects.values_list("authorized_at", flat=True))), 1)
        self.assertNotEqual(permits[0], permits[1])

        def finish(number, permit, status=RouteStatus.DISABLED):
            plan, keys = plans[number]
            route_service._finish(plan, permit, keys, status, {})
            return [RouteRequest.objects.get(pk=plan.request_id).credits for plan, _ in plans]

        self.assertEqual(finish(0, permits[1]), [2, 2])
        self.assertEqual(finish(1, permits[0]), [2, 2])
        self.assertFalse(RouteRequest.objects.exclude(finished_at=None).exists())
        self.assertEqual(finish(0, permits[0]), [0, 2])
        self.assertEqual(finish(1, permits[0]), [0, 2])  # used, and not its own
        self.assertEqual(finish(1, permits[1], RouteStatus.TIMEOUT), [0, 2])
        self.assertEqual(finish(1, permits[1]), [0, 2])

    def test_suspended_after_the_permission(self):
        """The row survives, and the request counts in full once it is finished."""

        for look_up, credits in ((lambda: self.route(A, X), 1), (lambda: self.matrix([B], [X, Y]), 2)):
            with self.subTest(credits=credits):
                RouteRequest.objects.all().delete()

                def suspended():
                    self.later(hours=49)
                    prune()
                    self.assertEqual(self.credits(), [2 * credits])
                    self.assertIsNotNone(RouteRequest.objects.get().authorized_at)

                self.during = suspended
                self.assertEqual(look_up().status, RouteStatus.OK)
                request = RouteRequest.objects.get()
                self.assertEqual((request.credits, request.finished_at), (credits, self.time))
                with self.policy(CREDITS_PER_DAY=credits + 1):
                    self.assertEqual(self.route(C, X).status, RouteStatus.BUDGET_EXHAUSTED)

    def test_the_adapter_sends_nothing_after_the_lease(self):
        real = time.time
        for look_up in (self.route, lambda: self.matrix([A], [X, Y])):
            shift = {"seconds": 0}
            self.during = lambda: shift.update(seconds=36)
            with patch("recommendations.geoapify_routing.time.time", lambda: real() + shift["seconds"]):
                self.assertEqual(look_up().status, RouteStatus.RESERVATION_LOST)
        self.assertEqual((self.provider.requests, self.credits()), ([], [0, 0]))

    def test_a_failing_authorization_sends_nothing(self):
        with patch.object(route_service, "_authorize", side_effect=OperationalError("x")), \
                self.assertLogs("recommendations.route_service", "WARNING"):
            self.assertEqual(self.route(), GuardedRoute(RouteStatus.UNAVAILABLE))
        self.assertEqual((self.provider.requests, self.credits()), ([], [2]))

    def test_cache_is_read_again_after_waiting_for_the_gate(self):
        begin = route_service._begin

        def another_was_faster(*args):
            with patch.object(route_service, "_begin", begin):
                self.route()
            return begin(*args)

        with patch.object(route_service, "_begin", another_was_faster):
            self.assertRoute(self.route(), A, X, True)
        self.assertEqual(len(self.provider.requests), 1)

    # Refusals

    def test_nothing_is_read_or_sent_if_routing_is_unavailable(self):
        self.route()
        for routing, policy, status in (
            ({"ENABLED": False}, {}, RouteStatus.DISABLED), ({"API_KEY": ""}, {}, RouteStatus.NOT_CONFIGURED),
            ({"API_KEY": "a b"}, {}, RouteStatus.INVALID_API_KEY), ({}, {"HMAC_KEY": ""}, RouteStatus.NOT_CONFIGURED),
        ):
            with self.subTest(routing or policy), self.policy(**policy), self.assertNumQueries(0), \
                    override_settings(GEOAPIFY_ROUTING={**ROUTING, **routing}):
                self.assertEqual(self.route(), GuardedRoute(status))
                self.assertEqual(self.matrix([A], [X]), GuardedMatrix(status))
        self.assertEqual(len(self.provider.requests), 1)

    def test_invalid_requests_cost_nothing(self):
        with self.assertNumQueries(0):
            self.assertEqual(self.route(mode="bus").status, RouteStatus.UNSUPPORTED_MODE)
            self.assertEqual(self.route(Coordinates(True, 1)).status, RouteStatus.INVALID_COORDINATES)
            self.assertEqual(self.matrix([], [X]).status, RouteStatus.EMPTY_MATRIX)
            self.assertEqual(self.matrix([A] * 101, [X]).status, RouteStatus.MATRIX_TOO_LARGE)
            self.assertEqual(self.matrix([A], [Coordinates(29, 85)]).status, RouteStatus.DISTANCE_LIMIT_EXCEEDED)

    def test_database_failures_stop_the_request(self):
        for name in ("_read", "_begin"):
            with self.subTest(name), patch.object(
                route_service, name, side_effect=OperationalError("secret detail")
            ), self.assertLogs("recommendations.route_service", "WARNING") as logs:
                self.assertEqual(self.route(), GuardedRoute(RouteStatus.UNAVAILABLE))
                self.assertNotIn("secret detail", "".join(logs.output))
        self.assertEqual(self.provider.requests, [])

    def test_a_result_that_cannot_be_stored_is_returned_and_stays_reserved(self):
        real = route_service._gate

        def fails():
            raise OperationalError("x")

        self.during = lambda: setattr(route_service, "_gate", fails)
        self.addCleanup(setattr, route_service, "_gate", real)
        with self.assertLogs("recommendations.route_service", "WARNING"):
            self.assertRoute(self.route(), A, X, False)
        self.assertEqual((self.credits(), CachedRoute.objects.count()), ([2], 0))
        self.assertIsNone(RouteRequest.objects.get().finished_at)

    def test_undecodable_secret_does_not_raise(self):
        with self.policy(HMAC_KEY=SECRET + "\udcff"):
            self.assertTrue(self.route().status is RouteStatus.OK)


def _child(work, barrier, results, number):
    connections.close_all()  # belongs to the parent
    try:
        barrier.wait(20)
        results.put((number, work(number)))
    except BaseException as error:
        results.put((number, repr(error)))
    finally:
        connections.close_all()
        results.close()
        results.join_thread()
        os._exit(0)


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY)
class ProcessTests(TransactionTestCase):
    """Real processes, transactions and clock."""

    def setUp(self):
        self.context = multiprocessing.get_context("fork")
        self.sent = self.context.Value("i", 0)

    def provider(self, seconds=0.0, crash=False):
        def before():
            with self.sent.get_lock():
                self.sent.value += 1
            # Neither a transaction nor a lock is held during the request.
            assert not connection.in_atomic_block
            time.sleep(seconds)
            if crash:
                os._exit(1)

        return Provider(before=before)

    def run_together(self, count, work):
        connections.close_all()
        barrier, results = self.context.Barrier(count), self.context.Queue()
        children = [self.context.Process(target=_child, args=(work, barrier, results, n)) for n in range(count)]
        for child in children:
            child.start()
        answers = [results.get(timeout=30)[1] for _ in children]
        for child in children:
            child.join(10)
        return answers

    def together(self, count, *, same=False, seconds=0.5):
        provider = self.provider(seconds)
        return sorted(self.run_together(count, lambda n: str(guarded_route(
            A if same else Coordinates(27.7 + n / 100, 85.3), X, "walk", transport=provider.transport).status)))

    def test_identical_lookups_send_one_request(self):
        self.assertEqual(self.together(8, same=True), ["in_progress"] * 7 + ["ok"])
        self.assertEqual((self.sent.value, RouteRequest.objects.count()), (1, 1))

    def test_budget_is_never_overspent(self):
        with override_settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 7}):  # each reserves 2
            self.assertEqual(self.together(8), ["budget_exhausted"] * 5 + ["ok"] * 3)
        self.assertEqual((self.sent.value, RouteRequest.objects.count()), (3, 3))

    def test_concurrent_requests_are_limited(self):
        with override_settings(ROUTE_SERVICE={**POLICY, "MAX_CONCURRENT_REQUESTS": 2}):
            self.assertEqual(self.together(8, seconds=1), ["busy"] * 6 + ["ok"] * 2)
        self.assertEqual(self.sent.value, 2)

    def test_rate_is_limited(self):
        with override_settings(ROUTE_SERVICE={**POLICY, "REQUESTS_PER_SECOND": 2}):
            self.assertEqual(self.together(8), ["ok"] * 2 + ["rate_limited"] * 6)
        self.assertEqual(self.sent.value, 2)

    def test_another_process_finds_the_cache_and_the_ledger(self):
        provider = self.provider()
        look = lambda n: guarded_route(A, X, "walk", transport=provider.transport).from_cache
        self.assertEqual(self.run_together(1, look), [False])
        self.assertEqual(self.run_together(1, look), [True])
        with override_settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 2}):  # 1 is spent, 2 are needed
            self.assertEqual(self.together(1), ["budget_exhausted"])
        self.assertEqual(self.sent.value, 1)

    def test_recovery_after_a_process_dies(self):
        crashing = self.provider(crash=True)
        connections.close_all()
        child = self.context.Process(
            target=lambda: guarded_route(A, X, "walk", transport=crashing.transport))
        child.start()
        child.join(20)
        self.assertEqual((child.exitcode, self.sent.value), (1, 1))

        transport = self.provider().transport
        self.assertEqual(guarded_route(A, X, "walk", transport=transport).status, RouteStatus.IN_PROGRESS)
        RouteRequest.objects.update(lease_expires_at=route_service._now() - timedelta(seconds=2))
        self.assertEqual(guarded_route(A, X, "walk", transport=transport).status, RouteStatus.OK)
        self.assertEqual(sorted(RouteRequest.objects.values_list("credits", flat=True)), [1, 2])

    def test_only_one_process_can_authorize_or_finish(self):
        pair = (route_service._rounded(A), route_service._rounded(X))
        keys = {pair: route_service._pair_key(pair, route_service.TravelMode.WALK)}
        plan = route_service._begin(keys)[2]
        permits = self.run_together(8, lambda n: route_service._authorize(plan))
        permit, = [permit for permit in permits if permit is not None]

        def finish(n):
            answer = GuardedRoute(RouteStatus.OK, 1000 * (500 * n + 1), 60)  # costs 1 + n
            route_service._finish(plan, permit, keys, RouteStatus.OK, {pair: answer})
            return RouteRequest.objects.get().credits, CachedRoute.objects.get().distance_metres

        seen = set(self.run_together(8, finish))
        self.assertEqual(len(seen), 1)  # the first one, and never anything else
        credits, distance = seen.pop()
        self.assertEqual(distance, 1000 * (500 * (credits - 1) + 1))

    def test_waiting_for_the_gate_is_limited(self):
        guarded_route(B, X, "walk", transport=self.provider().transport)  # creates the row
        other = connection.copy()
        self.addCleanup(other.close)
        provider = self.provider()
        with patch.object(route_service, "LOCK_TIMEOUT_MILLISECONDS", 200):
            other.set_autocommit(False)
            with other.cursor() as cursor:
                cursor.execute("UPDATE recommendations_routegate SET uses = uses")
            start = time.monotonic()
            with self.assertLogs("recommendations.route_service", "WARNING"):
                result = guarded_route(A, X, "walk", transport=provider.transport)
            self.assertLess(time.monotonic() - start, 3)
            other.rollback()
        self.assertEqual((result, provider.requests), (GuardedRoute(RouteStatus.UNAVAILABLE), []))
        self.assertEqual(guarded_route(A, X, "walk", transport=provider.transport).status, RouteStatus.OK)

    def test_refuses_to_run_inside_a_transaction(self):
        provider = self.provider()
        with self.assertRaises(RuntimeError), transaction.atomic():
            guarded_route(A, X, "walk", transport=provider.transport)
        self.assertEqual(provider.requests, [])


class RouteServiceSettingsTests(SimpleTestCase):
    NAMES = ("ROUTE_CACHE_HMAC_KEY", "ROUTE_CACHE_TTL_SECONDS", "ROUTE_CACHE_NO_ROUTE_TTL_SECONDS",
             "ROUTE_CREDITS_PER_DAY", "ROUTE_VISITOR_CREDITS_PER_DAY", "ROUTE_REQUESTS_PER_SECOND",
             "ROUTE_MAX_CONCURRENT_REQUESTS")

    def load(self, **environment):
        code = ("import dotenv; dotenv.load_dotenv = lambda *a, **k: None\n"
                "import json, config.test_settings, config.settings as s; print(json.dumps(s.ROUTE_SERVICE))")
        return subprocess.run(
            [sys.executable, "-c", code], cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=60,
            env={**{k: v for k, v in os.environ.items() if k not in self.NAMES}, **environment})

    def test_defaults(self):
        self.assertEqual(json.loads(self.load().stdout), {
            "HMAC_KEY": "", "ROUTE_TTL_SECONDS": 604800, "NO_ROUTE_TTL_SECONDS": 3600,
            "CREDITS_PER_DAY": 2000, "VISITOR_CREDITS_PER_DAY": 200,
            "REQUESTS_PER_SECOND": 2, "MAX_CONCURRENT_REQUESTS": 2})

    def test_refused_values(self):
        shared = "synthetic-shared-secret-" * 3
        for environment, message in (
            ({"ROUTE_CACHE_HMAC_KEY": "synthetic-short"}, "ROUTE_CACHE_HMAC_KEY must be"),
            ({"ROUTE_CACHE_HMAC_KEY": shared, "DJANGO_SECRET_KEY": shared}, "ROUTE_CACHE_HMAC_KEY must be"),
            ({"ROUTE_CREDITS_PER_DAY": "0"}, "must be at least 1"),
            ({"ROUTE_VISITOR_CREDITS_PER_DAY": "0"}, "must be at least 1"),
            ({"ROUTE_VISITOR_CREDITS_PER_DAY": "201"}, "must be at most 200"),
        ):
            with self.subTest(message):
                result = self.load(**environment)
                self.assertIn(message, result.stderr)
                self.assertNotIn("synthetic", result.stderr)
