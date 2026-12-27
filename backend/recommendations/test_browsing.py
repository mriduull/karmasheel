"""Browsing by road. All places, jobs and answers are made up.

``ConcurrentVisitorTests`` needs PostgreSQL (``--settings=config.ci_postgres_settings``).
"""

import json
import logging
import multiprocessing
import threading
from datetime import datetime, timedelta, timezone
from functools import partial
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.core.exceptions import PermissionDenied
from django.db import OperationalError, connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from applications.models import Application
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from profiles.test_commute_consent import make_user

from . import browsing, route_service, services, test_ranking
from .geoapify_routing import Coordinates
from .models import CachedRoute, CommuteUse, RouteClaim, RouteRequest, VisitorSearch
from .test_commute_service import ConcurrentCommuteTests, Fixture
from .test_ranking import HOME, RoadProvider
from .test_route_service import POLICY, ROUTING

URL, BROWSE = "/api/jobs/browse/road/", "/api/jobs/browse/"
PLACE = {"latitude": 27.7043, "longitude": 85.3049}  # rounded to 27.70, 85.30
EXACT = ("27.7043", "85.3049")


class Roads(Fixture):
    place = test_ranking.RankingTests.place
    set_worker = test_ranking.RankingTests.set_worker

    def setUp(self):
        self.time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock = patch.object(route_service, "_now", lambda: self.time)
        clock.start()
        self.addCleanup(clock.stop)
        self.make()
        JobPost.objects.all().delete()
        self.provider = RoadProvider()
        self.worker = self.person("traveller", HOME)
        self.count = 0
        for name in ("browse_from_place", "browse_from_profile"):
            self.enterContext(patch(f"jobs.views.{name}", partial(
                getattr(browsing, name), transport=self.provider.transport)))
        self.client = APIClient()

    def search(self, status=200, address="203.0.113.1", **values):
        body = {**PLACE, "mode": "walk", "max_distance_km": 10, **values}
        response = self.client.post(URL, body, format="json", REMOTE_ADDR=address)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def browse(self, status=200, **values):
        response = self.client.get(BROWSE, values)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def sign_in(self, user=None):
        self.client.force_authenticate(user or self.worker.user)

    def ids(self, rows):
        return [row["job"]["id"] for row in rows]

    def states(self, data):
        return {row["commute"]["state"] for row in data["not_verified"]}

    def assertNoNumbers(self, data):
        for row in data["not_verified"]:
            self.assertEqual({row["commute"][name] for name in (
                "distance_km", "duration_minutes", "confidence", "radius")}, {None})


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class VisitorTests(Roads, TestCase):
    # The search

    def test_jobs_near_a_place(self):
        far, near = self.place(8), self.place(3)
        edge, outside, unknown = self.place(10), self.place(10.001), self.place(None)
        self.place(5, north="0.5")  # too far on any road: not sent, not listed
        data = self.search()
        self.assertEqual(set(data), {
            "ranking", "not_checked", "outside_radius", "retry_after_seconds", "verified", "not_verified"})
        self.assertEqual(self.ids(data["verified"]), [near.pk, far.pk, edge.pk])
        self.assertEqual(self.ids(data["not_verified"]), [unknown.pk])
        self.assertNotIn(outside.pk, self.ids(data["not_verified"]))
        self.assertEqual((data["ranking"], data["not_checked"], data["outside_radius"], data["retry_after_seconds"]),
                         ("complete", 0, 1, None))
        self.assertEqual(data["verified"][0]["commute"], {
            "state": "verified", "mode": "walk", "confidence": "normal", "radius": "inside",
            "distance_km": 3.0, "duration_minutes": 10})
        self.assertEqual(self.states(data), {"no_route"})
        self.assertNoNumbers(data)
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [5])

    def test_the_rounding_of_the_place_makes_the_edge_uncertain(self):
        for road in (8.62, 8.64):
            self.place(road)
        self.assertEqual([row["commute"]["radius"] for row in self.search()["verified"]], ["inside", "borderline"])

    def test_no_straight_line_is_calculated(self):
        self.place(5)
        with patch.object(services, "haversine_distance_km", side_effect=AssertionError), \
                patch("jobs.services.haversine_distance_km", side_effect=AssertionError):
            self.assertEqual(len(self.search()["verified"]), 1)

    def test_no_job_that_could_be_near_enough_is_left_out(self):
        # The shortest road there can be, with the accepted snapping at both ends.
        for thousandths in range(80, 105, 2):
            self.place(max(thousandths / 1000 * 111.19 - 0.58, 0), north=thousandths / 1000)
        expected = sum(metres <= 10_000 for metres in self.provider.roads.values())
        data = self.search()
        self.assertEqual(len(data["verified"]), expected)
        self.assertGreater(expected, 5)

    def test_filters(self):
        self.place(5)
        kind = next(kind for kind in JobPost.WorkType.values if kind != JobPost.objects.get().work_type)
        other = self.place(5, work_type=kind)
        self.assertEqual(self.ids(self.search(work_type=kind)["verified"]), [other.pk])
        self.assertEqual(len(self.search(category=self.kind["category"].pk, work_type=None)["verified"]), 2)
        self.assertEqual(self.search(subcategory=999999)["verified"], [])

    def test_only_active_jobs_of_accepted_employers(self):
        shown = self.place(5)
        self.place(5, status=JobPost.Status.CLOSED)
        self.place(5, application_deadline=datetime(2020, 1, 1, tzinfo=timezone.utc))
        for name, values, account in (("new", {"verification_status": "UNVERIFIED"}, {}),
                                      ("gone", {"verification_status": "VERIFIED"}, {"is_active": False})):
            boss = make_user(name, User.Role.EMPLOYER)
            self.place(5, employer=EmployerProfile.objects.create(user=boss, **values))
            User.objects.filter(pk=boss.pk).update(**account)
        data = self.search()
        self.assertEqual((self.ids(data["verified"]), data["not_verified"]), ([shown.pk], []))
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [1])

    def test_ways_without_routes_are_answered_and_not_replaced(self):
        self.place(5)
        for mode, state in (("unspecified", "mode_unspecified"), ("transit", "mode_unsupported")):
            data = self.search(mode=mode)
            self.assertEqual((data["ranking"], self.states(data), data["not_checked"], data["verified"]),
                             ("without_commute", {state}, 1, []))
            self.assertNoNumbers(data)
        self.assertEqual((self.provider.requests, VisitorSearch.objects.count()), ([], 0))

    def test_each_way_is_sent_as_it_was_chosen(self):
        self.place(5)
        for mode in ("walk", "bicycle", "motorcycle", "drive"):
            self.assertEqual(self.search(mode=mode)["verified"][0]["commute"]["mode"], mode)
        self.assertEqual([request["mode"] for request in self.provider.requests],
                         ["walk", "bicycle", "motorcycle", "drive"])

    def test_refused_values(self):
        for values in (
            {"latitude": None}, {"latitude": 91}, {"longitude": -181}, {"latitude": "NaN"}, {"latitude": True},
            {"longitude": "Infinity"}, {"latitude": 10 ** 400}, {"mode": "fly"}, {"mode": None},
            {"max_distance_km": 30.1}, {"max_distance_km": -1}, {"max_distance_km": None}, {"category": "x"},
        ):
            with self.subTest(str(values)[:40]):
                text = json.dumps(self.search(400, **values))
                self.assertFalse([value for value in EXACT if value in text])
        for missing in ("latitude", "longitude", "mode", "max_distance_km"):
            body = {**PLACE, "mode": "walk", "max_distance_km": 5}
            del body[missing]
            self.assertEqual(self.client.post(URL, body, format="json").status_code, 400)
        self.assertEqual((self.provider.requests, VisitorSearch.objects.count()), ([], 0))

    # Limits

    def test_one_request_of_25_jobs_and_then_the_cache(self):
        for _ in range(30):
            self.place(5)
        first = self.search()
        self.assertEqual((first["ranking"], first["not_checked"], len(first["verified"]), self.states(first)),
                         ("limited", 5, 25, {"not_checked"}))
        second = self.search()
        self.assertEqual((second["ranking"], len(second["verified"])), ("complete", 30))
        self.search(), self.search()
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [25, 5])

    def test_places_in_one_cell_share_the_cache(self):
        self.place(5)
        self.search(), self.search(latitude=27.6957, longitude=85.2951, address="198.51.100.7")
        self.assertEqual(len(self.provider.requests), 1)

    def test_visitors_never_get_or_use_results_of_workers(self):
        self.place(5)
        self.sign_in()
        self.browse(max_distance_km=10)
        self.client.force_authenticate(None)
        self.search()
        self.assertEqual(len(self.provider.requests), 2)

    def test_the_part_of_visitors(self):
        self.place(5)
        # One credit each, and one more that is reserved until the length of the road is known.
        with self.settings(ROUTE_SERVICE={**POLICY, "VISITOR_CREDITS_PER_DAY": 4}):
            for number in range(3):
                self.assertEqual(len(self.search(latitude=27.70 + number / 100)["verified"]), 1)
            data = self.search(latitude=27.67)
            self.assertEqual((data["ranking"], self.states(data), len(data["not_verified"])),
                             ("interrupted", {"budget_exhausted"}, 1))
            self.assertNoNumbers(data)
            self.assertEqual(len(self.provider.requests), 3)
            # Known routes are still shown, and workers still have their credits.
            self.assertEqual(len(self.search()["verified"]), 1)
            self.sign_in()
            self.assertEqual(len(self.browse(max_distance_km=10)["verified"]), 1)
            self.client.force_authenticate(None)
            self.assertEqual(list(RouteRequest.objects.order_by("for_visitor").values_list("for_visitor", flat=True)),
                             [False, True, True, True])
            self.time += timedelta(hours=24, seconds=61)
            self.assertEqual(len(self.search(latitude=27.67)["verified"]), 1)

    def test_workers_may_use_everything(self):
        self.place(5)
        with self.settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 2}):
            self.sign_in()
            self.assertEqual(len(self.browse(max_distance_km=10)["verified"]), 1)
            self.client.force_authenticate(None)
            self.assertEqual(self.states(self.search()), {"budget_exhausted"})
        self.assertEqual(len(self.provider.requests), 1)

    def test_five_a_minute_and_cached_answers_count(self):
        self.place(5)
        for _ in range(5):
            self.search()
            self.time += timedelta(seconds=1)
        data = self.search()
        self.assertEqual((data["ranking"], self.states(data), data["retry_after_seconds"], data["verified"]),
                         ("without_commute", {"visitor_limit"}, 55, []))
        self.assertNoNumbers(data)
        self.assertEqual(len(self.search(address="203.0.113.2")["verified"]), 1)
        self.time += timedelta(seconds=54)
        self.assertEqual(self.states(self.search()), {"visitor_limit"})  # and refused ones do not count
        self.time += timedelta(seconds=1)
        self.assertEqual(len(self.search()["verified"]), 1)
        self.assertEqual(len(self.provider.requests), 1)
        self.assertEqual(len(self.browse()), 1)  # ordinary browsing goes on

    def test_twenty_a_day(self):
        self.place(5)
        for _ in range(20):
            self.assertEqual(len(self.search()["verified"]), 1)
            self.time += timedelta(minutes=2)
        self.assertEqual(self.search()["retry_after_seconds"], 86400 - 40 * 60)
        self.time += timedelta(hours=24) - timedelta(minutes=40)
        self.assertEqual(len(self.search()["verified"]), 1)

    @override_settings(REST_FRAMEWORK={"NUM_PROXIES": 1})
    def test_addresses_behind_a_proxy(self):
        self.place(5)
        with patch.object(browsing, "PER_MINUTE", 1):
            for spoofed in ("1.1.1.1", "2.2.2.2"):
                response = self.client.post(URL, {**PLACE, "mode": "walk", "max_distance_km": 10}, format="json",
                                            HTTP_X_FORWARDED_FOR=f"{spoofed}, 203.0.113.9").json()
            self.assertEqual(self.states(response), {"visitor_limit"})

    def test_one_ipv6_connection_has_one_limit(self):
        self.assertEqual(browsing._network("2001:db8::1"), browsing._network("2001:db8::ffff:1"))
        self.assertNotEqual(browsing._network("2001:db8::1"), browsing._network("2001:db8:0:1::1"))
        self.assertEqual(browsing._network("::ffff:203.0.113.1"), "203.0.113.1")

    def test_old_searches_are_deleted(self):
        self.place(5)
        self.search()
        self.time += timedelta(hours=24)
        call_command("prune_routes", stdout=StringIO())
        self.assertEqual(VisitorSearch.objects.count(), 0)

    # Failures

    def test_failures(self):
        job = self.place(5)
        for response, state in (
            (httpx.Response(429), "budget_exhausted"), (httpx.Response(500), "temporarily_unavailable"),
            (httpx.Response(401), "temporarily_unavailable"), (httpx.Response(200, json={}), "temporarily_unavailable"),
            (httpx.Response(200, content=b"<html>"), "temporarily_unavailable"),
        ):
            with self.subTest(response.status_code):
                VisitorSearch.objects.all().delete()
                self.provider.requests.clear()
                self.provider.failures = [response]
                data = self.search()
                self.assertEqual((data["ranking"], self.ids(data["not_verified"]), self.states(data), data["verified"]),
                                 ("interrupted", [job.pk], {state}, []))
                self.assertNoNumbers(data)
                self.assertEqual(len(self.provider.requests), 1)

    def test_uncertain_places(self):
        imprecise, unclear = self.place(5, 251), self.place(5, None)
        data = self.search()
        self.assertEqual({row["job"]["id"]: row["commute"]["state"] for row in data["not_verified"]},
                         {imprecise.pk: "imprecise", unclear.pk: "snap_unknown"})
        self.assertNoNumbers(data)

    def test_without_routing(self):
        self.place(5)
        with self.settings(GEOAPIFY_ROUTING={**ROUTING, "ENABLED": False}):
            self.assertEqual(self.states(self.search()), {"temporarily_unavailable"})
        with self.settings(ROAD_MATCHING_ENABLED=False):
            self.assertEqual(self.search(503)["localization"][0]["code"], "road_browse_off")
        self.assertEqual((self.provider.requests, VisitorSearch.objects.count()), ([], 0))

    def test_storage_that_fails(self):
        self.place(5)
        for owner, name in ((browsing, "_count_search"), (route_service, "_read"), (route_service, "_begin")):
            with self.subTest(name), patch.object(owner, name, side_effect=OperationalError("synthetic")), \
                    self.assertLogs("recommendations", "WARNING"):
                data = self.search()
            self.assertEqual((data["ranking"] != "complete", self.states(data)), (True, {"temporarily_unavailable"}))
        self.assertEqual(self.provider.requests, [])

    # Changes meanwhile

    def during(self, name, change):
        real, done = getattr(route_service, name), []

        def wrapper(*args, **kwargs):
            if not done:
                done.append(True)
                change()
            return real(*args, **kwargs)

        return patch.object(route_service, name, wrapper)

    def test_a_job_that_changes_before_the_permission(self):
        kept, gone = self.place(5), self.place(5)
        for change in (
            lambda: JobPost.objects.filter(pk=gone.pk).update(status=JobPost.Status.CLOSED),
            lambda: JobPost.objects.filter(pk=gone.pk).update(
                application_deadline=datetime(2020, 1, 1, tzinfo=timezone.utc)),
        ):
            JobPost.objects.filter(pk=gone.pk).update(status=JobPost.Status.ACTIVE, application_deadline=None)
            CachedRoute.objects.all().delete()
            self.provider.requests.clear()
            with self.during("_authorize", change):
                data = self.search()
            self.assertEqual((self.ids(data["verified"]), data["not_verified"], data["ranking"]),
                             ([kept.pk], [], "complete"))
            self.assertEqual([len(request["targets"]) for request in self.provider.requests], [1])

    def refused_accounts(self):
        """Every way to lose the right to search, for a new worker each."""

        for name, values in (("closed", {"is_active": False}), ("employer", {"role": User.Role.EMPLOYER})):
            user = make_user(f"{self.count} {name}")
            self.sign_in(user)
            yield name, partial(User.objects.filter(pk=user.pk).update, **values)

    def refuse(self):
        self.assertEqual(self.search(403)["localization"][0]["code"], "workers_only")

    def test_an_account_that_loses_the_right_before_the_permission(self):
        self.place(5)
        for name, change in self.refused_accounts():
            with self.subTest(name), self.during("_authorize", change):
                self.refuse()
        self.assertEqual(self.provider.requests, [])
        self.assertEqual(list(RouteRequest.objects.values_list("credits", "outcome", "for_visitor")),
                         [(0, "reservation_lost", True)] * 2)
        self.assertFalse(RouteClaim.objects.exists())
        self.client.force_authenticate(None)
        self.assertEqual(len(self.search()["verified"]), 1)

    def test_an_account_that_loses_the_right_after_the_answer(self):
        self.place(5)
        for name, change in self.refused_accounts():
            CachedRoute.objects.all().delete()
            with self.subTest(name), self.during("_finish", change):
                self.refuse()
        # They were sent, so they are paid for, and what was measured is kept for others.
        self.assertEqual(len(self.provider.requests), 2)
        self.assertEqual(list(RouteRequest.objects.values_list("credits", "outcome")), [(1, "ok")] * 2)
        self.client.force_authenticate(None)
        self.assertEqual(len(self.search()["verified"]), 1)
        self.assertEqual(len(self.provider.requests), 2)

    def test_an_account_that_loses_the_right_while_the_cache_answers(self):
        self.place(5)
        self.search()
        for name, change in self.refused_accounts():
            with self.subTest(name), self.during("_read", change):
                self.refuse()
        self.assertEqual(len(self.provider.requests), 1)

    def test_an_account_that_loses_the_right_without_any_route(self):
        self.place(5)
        for name, change in self.refused_accounts():
            real = browsing._FromPlace.recheck

            def recheck(commutes, change=change):
                change()
                return real(commutes)

            with self.subTest(name), patch.object(browsing._FromPlace, "recheck", recheck):
                self.assertEqual(self.search(403, mode="transit")["localization"][0]["code"], "workers_only")

    def test_an_account_without_the_right_is_not_counted(self):
        for name, change in self.refused_accounts():
            change()
            with self.subTest(name):
                self.refuse()  # the signed-in user is still the old one
        self.assertEqual(VisitorSearch.objects.count(), 0)

    def test_the_moment_of_the_deadline(self):
        now = datetime(2026, 5, 1, tzinfo=timezone.utc)
        self.place(5, application_deadline=now)
        later = self.place(5, application_deadline=now + timedelta(microseconds=1))
        never = self.place(5)
        with patch("django.utils.timezone.now", lambda: now):
            for _ in range(2):  # measured, then from the cache
                data = self.search()
                self.assertEqual((sorted(self.ids(data["verified"])), data["not_verified"]), ([later.pk, never.pk], []))
            self.assertEqual(len(self.search(mode="transit")["not_verified"]), 2)
            for enabled in (True, False):
                with self.settings(ROAD_MATCHING_ENABLED=enabled):
                    self.assertEqual(sorted(row["id"] for row in self.browse()), [later.pk, never.pk])
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [2])

    def test_a_deadline_that_comes_meanwhile(self):
        now = datetime(2026, 5, 1, tzinfo=timezone.utc)
        for step, targets in (("_authorize", [1]), ("_finish", [2]), ("_read", [1])):
            JobPost.objects.all().delete()
            CachedRoute.objects.all().delete()
            VisitorSearch.objects.all().delete()
            self.provider.requests.clear()
            kept = self.place(5)
            self.place(5, application_deadline=now)
            clock = [now - timedelta(microseconds=1)]
            with self.subTest(step), patch("django.utils.timezone.now", lambda: clock[0]), \
                    self.during(step, lambda: clock.__setitem__(0, now)):
                data = self.search()
                self.assertEqual((self.ids(data["verified"]), data["not_verified"]), ([kept.pk], []))
                self.assertEqual([len(request["targets"]) for request in self.provider.requests], targets)

    def test_a_job_that_closes_while_the_cache_answers(self):
        kept, gone = self.place(5), self.place(5)
        self.search()
        with self.during("_read", lambda: JobPost.objects.filter(pk=gone.pk).update(status=JobPost.Status.CLOSED)):
            data = self.search()
        self.assertEqual((self.ids(data["verified"]), data["not_verified"], data["ranking"]), ([kept.pk], [], "complete"))
        self.assertEqual(len(self.provider.requests), 1)

    def test_an_employer_who_is_refused_after_the_answer(self):
        self.place(5)
        with self.during("_finish", lambda: EmployerProfile.objects.update(verification_status="REJECTED")):
            data = self.search()
        self.assertEqual((data["verified"], data["not_verified"]), ([], []))
        self.assertEqual(len(self.provider.requests), 1)

    def test_a_workplace_that_moves_after_the_answer(self):
        job = self.place(5)
        with self.during("_finish", lambda: JobPost.objects.filter(pk=job.pk).update(latitude="27.750000")):
            data = self.search()
        # One request is the limit, so the new place is not asked for.
        self.assertEqual((data["ranking"], data["verified"], self.states(data)), ("limited", [], {"not_checked"}))
        self.assertEqual(len(self.provider.requests), 1)

    # Privacy

    def test_the_place_is_rounded_and_kept_nowhere(self):
        self.place(5)
        records = []
        handler = logging.Handler()
        handler.emit = lambda record: records.append(record.getMessage())
        root = logging.getLogger()
        root.addHandler(handler)
        self.addCleanup(root.removeHandler, handler)
        level = root.level
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        answer = json.dumps(self.search())
        self.assertEqual(self.provider.requests[0]["sources"], [{"location": [85.3, 27.7]}])
        logs = "\n".join(line for line in records if "INSERT" not in line and "SELECT" not in line)
        rows = [list(model.objects.values()) for model in (RouteRequest, CachedRoute, VisitorSearch)]
        self.assertTrue(all(rows))
        for text in (answer, logs, str(rows)):
            for value in (*EXACT, "203.0.113.1", "85.3,", "27.7,"):
                self.assertNotIn(value, text)

    def test_coordinates_in_the_url_are_refused(self):
        for name in ("latitude", "longitude"):
            for response in (
                self.client.get(BROWSE, {name: "27.7"}),
                self.client.post(f"{URL}?{name}=27.7", {**PLACE, "mode": "walk", "max_distance_km": 5}, format="json"),
            ):
                self.assertEqual((response.status_code, response.json()["localization"][0]["code"]),
                                 (400, "query_not_supported"))
                self.assertNotIn("27.7", response.content.decode())
        self.assertEqual(self.client.get(URL).status_code, 405)

    def test_a_worker_who_enters_another_place(self):
        self.place(5)
        commute_consent.withdraw(self.worker)
        before = [list(model.objects.values()) for model in (WorkerProfile, CommuteConsent, CommuteUse)]
        self.sign_in()
        self.assertEqual(len(self.search(latitude=27.71)["verified"]), 1)
        self.assertEqual(
            [list(model.objects.values()) for model in (WorkerProfile, CommuteConsent, CommuteUse)], before)
        self.assertEqual(self.provider.requests[0]["sources"], [{"location": [85.3, 27.71]}])

    def test_employers_get_no_routing(self):
        self.place(5)
        self.sign_in(self.boss)
        self.search(403)
        self.browse(400, max_distance_km=5)
        self.assertEqual(self.provider.requests, [])


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class ProfileBrowseTests(Roads, TestCase):
    def test_ordinary_browsing_needs_no_place(self):
        jobs = [self.place(5), self.place(5, north="0.9")]
        newest_first = [job.pk for job in reversed(jobs)]
        self.assertEqual([row["id"] for row in self.browse()], newest_first)
        # The radius of the profile hides nothing any more.
        self.set_worker(preferred_travel_radius_km=1)
        self.sign_in()
        self.assertEqual([row["id"] for row in self.browse()], newest_first)
        self.assertEqual(self.provider.requests, [])

    def test_a_distance_needs_a_worker(self):
        self.assertEqual(self.browse(400, max_distance_km=5)["localization"][0]["code"], "query_distance_needs_profile")

    def test_by_road_from_home(self):
        self.set_worker(preferred_travel_radius_km=2)  # the distance that was asked for counts, not this one
        near, unknown = self.place(5), self.place(None)
        self.place(11)
        self.sign_in()
        with patch("jobs.services.haversine_distance_km", side_effect=AssertionError):
            data = self.browse(max_distance_km=10)
        self.assertEqual((self.ids(data["verified"]), self.ids(data["not_verified"]), data["outside_radius"]),
                         ([near.pk], [unknown.pk], 1))
        self.assertEqual((data["ranking"], data["verified"][0]["commute"]["radius"]), ("complete", "inside"))
        self.assertEqual(VisitorSearch.objects.count(), 0)
        self.assertFalse(RouteRequest.objects.get().for_visitor)

    def test_two_requests_at_most(self):
        for _ in range(60):
            self.place(5)
        self.sign_in()
        data = self.browse(max_distance_km=10)
        self.assertEqual((data["ranking"], data["not_checked"], len(data["verified"]), len(data["not_verified"])),
                         ("limited", 10, 50, 10))
        self.assertEqual(len(self.provider.requests), 2)

    def test_reasons_of_the_worker(self):
        self.place(5)
        self.sign_in()
        for state, change in {
            "no_consent": lambda: commute_consent.withdraw(self.worker),
            "mode_unsupported": lambda: self.set_worker(transport_preference="transit"),
            "mode_unspecified": lambda: self.set_worker(transport_preference="unspecified"),
            "no_location": lambda: self.set_worker(latitude=None, longitude=None),
            "not_calculated": lambda: self.set_worker(is_available=False),
        }.items():
            with self.subTest(state):
                self.set_worker(transport_preference="walk", latitude=HOME[0], longitude=HOME[1], is_available=True)
                commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
                change()
                data = self.browse(max_distance_km=10)
                self.assertEqual((data["ranking"], self.states(data), data["not_checked"], data["verified"]),
                                 ("without_commute", {state}, 1, []))
                self.assertNoNumbers(data)
        self.assertEqual(self.provider.requests, [])

    def test_a_job_applied_to_is_shown_but_not_sent(self):
        applied, other = self.place(5), self.place(5)
        Application.objects.create(worker=self.worker, job=applied)
        self.sign_in()
        data = self.browse(max_distance_km=10)
        self.assertEqual((self.ids(data["verified"]), self.ids(data["not_verified"]), self.states(data)),
                         ([other.pk], [applied.pk], {"not_calculated"}))
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [1])

    def test_the_moment_of_the_deadline(self):
        now = datetime(2026, 5, 1, tzinfo=timezone.utc)
        kept, _, applied = self.place(5), self.place(5, application_deadline=now), self.place(5)
        Application.objects.create(worker=self.worker, job=applied)
        JobPost.objects.filter(pk=applied.pk).update(application_deadline=now)
        self.sign_in()
        with patch("django.utils.timezone.now", lambda: now):
            data = self.browse(max_distance_km=10)
        self.assertEqual((self.ids(data["verified"]), data["not_verified"]), ([kept.pk], []))
        clock = [now - timedelta(microseconds=1)]
        with patch("django.utils.timezone.now", lambda: clock[0]), \
                VisitorTests.during(self, "_finish", lambda: clock.__setitem__(0, now)):
            data = self.browse(max_distance_km=10)
        self.assertEqual((self.ids(data["verified"]), data["not_verified"]), ([kept.pk], []))

    def test_a_job_too_far_to_ask_is_not_called_complete(self):
        far = self.place(200, north="0.9")
        self.sign_in()
        data = self.browse(max_distance_km=500)
        self.assertEqual((data["ranking"], self.ids(data["not_verified"]), self.states(data), data["not_checked"]),
                         ("limited", [far.pk], {"too_far"}, 1))

    def test_withdrawal_and_move_after_the_answer(self):
        self.place(5)
        self.sign_in()
        for state, change in (
            ("no_location", lambda: WorkerProfile.objects.filter(pk=self.worker.pk).update(latitude=None, longitude=None)),
            ("no_consent", lambda: commute_consent.withdraw(self.worker)),
        ):
            self.set_worker(latitude=HOME[0], longitude=HOME[1])
            CachedRoute.objects.all().delete()
            with VisitorTests.during(self, "_finish", change):
                data = self.browse(max_distance_km=10)
            self.assertEqual((data["verified"], self.states(data)), ([], {state}))
            self.assertNoNumbers(data)

    def test_without_the_flag_nothing_changes(self):
        self.place(5)
        with self.settings(ROAD_MATCHING_ENABLED=False):
            self.assertEqual(len(self.browse(latitude="27.7", longitude="85.3", max_distance_km=5)), 1)
            self.sign_in()
            self.assertEqual(len(self.browse(max_distance_km=5)), 1)
        self.assertEqual(self.provider.requests, [])


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROAD_MATCHING_ENABLED=True,
                   ROUTE_SERVICE={**POLICY, "VISITOR_CREDITS_PER_DAY": 6})
class ConcurrentVisitorTests(Fixture, TransactionTestCase):
    """Real processes and transactions.

    Every request reserves two credits. The provider answers only when all others were refused,
    so that no reservation is corrected before.
    """

    run_together, process = ConcurrentCommuteTests.run_together, ConcurrentCommuteTests.process

    def setUp(self):
        self.context = multiprocessing.get_context("fork")
        self.make()
        JobPost.objects.all().delete()
        self.shop = self.job("27.720000", "85.300000")
        self.roads = RoadProvider()
        self.roads.roads[27.72, 85.3] = 5000
        self.refused, self.expected = self.context.Semaphore(0), 0
        self.one_at_a_time = self.context.Lock()  # or two could each hold some of the tokens for ever
        self.transport = httpx.MockTransport(self.answer)

    def answer(self, request):
        with self.one_at_a_time:
            for _ in range(self.expected):
                if not self.refused.acquire(timeout=5):
                    raise AssertionError("too many were allowed")
            for _ in range(self.expected):
                self.refused.release()
        return self.roads.handle(request)

    def search(self, number, address=None):
        result = browsing.browse_from_place(
            Coordinates(27.70 + number / 100, 85.30), "walk", 30, address or f"203.0.113.{number}",
            transport=self.transport)
        if not self.roads.requests:
            self.refused.release()
        return [str(found.commute.state) for found in result.verified + result.not_verified], len(self.roads.requests)

    def test_visitors_together_never_use_more_than_their_part(self):
        def work(number):
            if number < 8:
                return self.search(number)
            worker = WorkerProfile.objects.get(pk=self.worker.pk)
            result = browsing.browse_from_profile(worker, 30, transport=self.transport)
            return [str(found.commute.state) for found in result.verified], len(self.roads.requests)

        self.expected = 5
        *visitors, worker = self.run_together(9, work)
        self.assertEqual(sorted(visitors), [(["budget_exhausted"], 0)] * 5 + [(["verified"], 1)] * 3)
        self.assertEqual(worker, (["verified"], 1))
        spent = RouteRequest.objects.filter(for_visitor=True)
        self.assertEqual((sum(row.credits for row in spent), spent.count()), (3, 3))

    def test_the_shared_ceiling_holds_for_everybody(self):
        self.expected = 4
        with self.settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 4}):
            answers = self.run_together(6, self.search)
        self.assertEqual(sum(requests for _, requests in answers), 2)
        self.assertEqual(sum(row.credits for row in RouteRequest.objects.all()), 2)

    def test_searches_of_one_address_at_the_same_time(self):
        answers = self.run_together(9, lambda number: self.search(0, "203.0.113.1"))
        self.assertEqual(sum(states == ["visitor_limit"] for states, _ in answers), 4)
        self.assertEqual(VisitorSearch.objects.count(), 5)
        self.assertLessEqual(sum(requests for _, requests in answers), 1)

    # Changes at the same moment

    def subjects(self):
        """Every change that has to be kept apart from the permission to send."""

        account = User.objects.filter(pk=self.worker.user_id)
        job, boss = JobPost.objects.filter(pk=self.shop.pk), User.objects.filter(pk=self.boss.pk)
        company = EmployerProfile.objects.filter(pk=self.company.pk)
        past = datetime(2020, 1, 1, tzinfo=timezone.utc)
        return {
            "account": lambda: account.update(is_active=False),
            "role": lambda: account.update(role=User.Role.EMPLOYER),
            "job closed": lambda: job.update(status=JobPost.Status.CLOSED),
            "deadline": lambda: job.update(application_deadline=past),
            "workplace": lambda: job.update(latitude="27.900000"),
            "employer verification": lambda: company.update(verification_status="REJECTED"),
            "employer account": lambda: boss.update(is_active=False),
            "employer role": lambda: boss.update(role=User.Role.WORKER),
        }

    def for_each_change(self, test):
        for name in self.subjects():
            User.objects.filter(pk=self.boss.pk).update(is_active=True, role=User.Role.EMPLOYER)
            User.objects.filter(pk=self.worker.user_id).update(is_active=True, role=User.Role.WORKER)
            EmployerProfile.objects.filter(pk=self.company.pk).update(verification_status="VERIFIED")
            JobPost.objects.filter(pk=self.shop.pk).update(
                status=JobPost.Status.ACTIVE, application_deadline=None, latitude="27.720000")
            for model in (CachedRoute, RouteRequest, VisitorSearch):
                model.objects.all().delete()
            self.roads.requests.clear()
            with self.subTest(name):
                test(self.subjects()[name], name in ("account", "role"))

    def ask(self, refused):
        """The verified jobs from one place, signed in as the worker."""

        def search():
            return browsing.browse_from_place(
                Coordinates(27.70, 85.30), "walk", 10, "203.0.113.1", self.worker.user_id,
                transport=self.transport).verified

        if not refused:
            return search()
        with self.assertRaises(PermissionDenied):
            search()
        return []

    def test_the_permission_waits_for_a_change_that_is_being_made(self):
        def test(change, refused):
            holding, commit = self.context.Event(), self.context.Event()

            def slow():
                with transaction.atomic():
                    change()
                    holding.set()
                    commit.wait(10)

            go, done = self.process(slow)
            real, permits = route_service._authorize, []

            def authorize(*args):
                go.set()
                self.assertTrue(holding.wait(10))
                timer = threading.Timer(0.3, commit.set)
                timer.start()
                permits.append(real(*args))
                timer.join()
                return permits[-1]

            with patch.object(route_service, "_authorize", authorize):
                verified = self.ask(refused)
            self.assertTrue(done.wait(10))
            self.assertEqual((permits, self.roads.requests, verified), ([None], [], []))
            self.assertEqual(sum(row.credits for row in RouteRequest.objects.all()), 0)

        self.for_each_change(test)

    def test_no_change_fits_between_the_check_and_the_permission(self):
        def test(change, refused):
            go, done = self.process(change)
            real, finished = browsing._FromPlace._holds, []

            def holds(*args):
                result = real(*args)
                go.set()
                finished.append(done.wait(0.4))
                return result

            with patch.object(browsing._FromPlace, "_holds", holds):
                verified = self.ask_until_done(done, refused)
            self.assertTrue(done.wait(10))
            self.assertEqual((finished, len(self.roads.requests), verified), ([False], 1, []))

        self.for_each_change(test)

    def ask_until_done(self, done, refused):
        """The change is complete before the result is accepted."""

        real = browsing._FromPlace._accept

        def accept(commutes, found):
            if found:  # not for the empty cache, before the request
                done.wait(10)
            return real(commutes, found)

        with patch.object(browsing._FromPlace, "_accept", accept):
            return self.ask(refused)

    def test_nothing_is_locked_while_the_request_is_running(self):
        other = connection.copy()
        self.addCleanup(other.close)
        real, checked = route_service.find_matrix, []

        def find_matrix(*args, **kwargs):
            self.assertFalse(connection.in_atomic_block)
            with other.cursor() as cursor:
                for table in ("jobs_jobpost", "profiles_employerprofile", "accounts_user",
                              "recommendations_routegate", "recommendations_routerequest"):
                    cursor.execute(f"SELECT 1 FROM {table} FOR UPDATE NOWAIT")
                    checked.append(cursor.rowcount)
            return real(*args, **kwargs)

        with patch.object(route_service, "find_matrix", find_matrix):
            self.assertEqual(len(self.ask(False)), 1)
        self.assertEqual((len(checked), 0 in checked), (5, False))
