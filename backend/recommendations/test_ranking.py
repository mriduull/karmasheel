"""Recommendations for workers by road. All places, jobs and answers are made up."""

import json
import random
from datetime import datetime, timezone
from decimal import Decimal
from functools import partial
from unittest.mock import patch

import httpx
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from applications.models import Application
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import EmployerProfile, WorkerProfile
from profiles.test_commute_consent import make_user

from . import commute_scoring as scoring
from . import ranking, route_service, services
from .commute_scoring import CommuteView
from .commute_service import Commute
from .geoapify_routing import Coordinates, RouteStatus, _metres_between
from .models import RouteRequest
from .ranking import recommend_jobs
from .test_commute_service import Fixture
from .test_route_service import POLICY, ROUTING

HOME = Decimal("27.700000"), Decimal("85.300000")


class RoadProvider:
    """A matrix for one home. ``roads`` maps a (lat, lon) of a job to metres, or to ``None``."""

    def __init__(self):
        self.roads, self.snaps, self.default_snap = {}, {}, 0
        self.failures = []  # the responses to the first requests; None answers normally
        self.requests = []
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request):
        self.requests.append(json.loads(request.content))
        if self.failures and (failure := self.failures.pop(0)):
            return failure
        body = self.requests[-1]
        targets = [tuple(reversed(item["location"])) for item in body["targets"]]

        def used(place):
            snap = self.snaps.get(place, self.default_snap)
            return {} if snap is None else {"location": [place[1], place[0] + snap / 111194.93]}

        return httpx.Response(200, json={
            "sources": [{"location": item["location"]} for item in body["sources"]],
            "targets": [used(place) for place in targets],
            "sources_to_targets": [[
                {"source_index": 0, "target_index": index, "distance": self.roads[place],
                 "time": self.roads[place] and self.roads[place] / 5} for index, place in enumerate(targets)]],
        })


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class RankingTests(Fixture, TestCase):
    def setUp(self):
        clock = patch.object(route_service, "_now", lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
        clock.start()
        self.addCleanup(clock.stop)
        self.make()
        JobPost.objects.all().delete()
        self.provider = RoadProvider()
        self.worker = self.person("traveller", HOME)
        self.count = 0

    def place(self, road_km, snap=0, employer=None, north=None, **values):
        """A job, by default about 2.2 km north, at a road distance of its own."""

        self.count += 1
        latitude = HOME[0] + (Decimal("0.020") if north is None else Decimal(str(north)))
        longitude = HOME[1] + Decimal(self.count) / 1000
        job = self.job(latitude, longitude, employer)
        if values:
            JobPost.objects.filter(pk=job.pk).update(**values)
        key = round(float(latitude), 3), round(float(longitude), 3)
        self.provider.roads[key] = None if road_km is None else road_km * 1000
        self.provider.snaps[key] = snap
        return job

    def set_worker(self, **values):
        WorkerProfile.objects.filter(pk=self.worker.pk).update(**values)
        self.worker = WorkerProfile.objects.select_related("user").get(pk=self.worker.pk)

    def ask(self, limit=20):
        return recommend_jobs(self.worker, limit, transport=self.provider.transport)

    def ids(self, roads):
        return [road.match.job.id for road in roads]

    def assertNoCommute(self, road):
        self.assertEqual(
            (road.final_score, road.distance_score, road.travel_radius_score, road.availability_preference_score,
             road.commute.distance_km, road.commute.duration_seconds, road.commute.confidence, road.commute.radius),
            (None,) * 8)

    # Scores

    def test_the_road_counts_and_not_the_straight_line(self):
        job = self.place(9)  # 2.2 km in a straight line
        result = self.ask()
        road = result.verified[0]
        self.assertEqual((road.commute.distance_km, road.distance_score, road.travel_radius_score), (9, 55, 50))
        old = services.evaluate_match(self.worker, job, direction="worker_to_job")
        self.assertLess(old.distance_km, 2.4)
        self.assertGreater(old.final_score, road.final_score)
        # Everything without a place is the same as before.
        for name in ("skill", "experience_score", "reliability_verification_score", "reliability_sub_scores",
                     "employer_side_suitability"):
            self.assertEqual(getattr(road.match, name), getattr(old, name))
        self.assertAlmostEqual(
            road.final_score, old.final_score - 0.2 * (old.distance_score - 55), delta=0.02)
        self.assertEqual((result.ranking, result.not_checked, result.not_verified), ("complete", 0, []))

    def test_no_straight_line_is_calculated(self):
        self.place(5)
        with patch.object(services, "haversine_distance_km", side_effect=AssertionError), \
                patch("jobs.services.haversine_distance_km", side_effect=AssertionError):
            self.assertEqual(len(self.ask().verified), 1)

    def test_travel_radius(self):
        self.set_worker(preferred_travel_radius_km=10)
        inside, edge, outside = self.place(5), self.place(10), self.place(10.001)
        result = self.ask()
        self.assertEqual(self.ids(result.verified), [inside.pk, edge.pk])
        self.assertEqual([road.commute.radius for road in result.verified], ["inside", "borderline"])
        self.assertEqual([road.travel_radius_score for road in result.verified], [100, 100])
        self.assertNotIn(outside.pk, self.ids(result.not_verified))
        self.assertEqual(result.ranking, "complete")

    def test_twenty_kilometres_and_more_are_zero(self):
        self.place(19.9), self.place(20), self.place(35)
        self.assertEqual([road.distance_score for road in self.ask().verified], [0.5, 0, 0])

    def test_time_changes_nothing(self):
        self.place(5), self.place(6)
        first = self.ask()
        route_service.CachedRoute.objects.update(duration_seconds=99999)
        second = self.ask()
        self.assertEqual([road.final_score for road in first.verified], [road.final_score for road in second.verified])
        self.assertEqual({road.commute.duration_seconds for road in second.verified}, {99999})

    def test_snapping(self):
        jobs = {snap: self.place(5, snap) for snap in (0, 99, 101, 249, 251, None)}
        result = self.ask()
        states = {road.match.job.id: (road.commute.state, road.commute.confidence)
                  for road in result.verified + result.not_verified}
        self.assertEqual({snap: states[job.pk] for snap, job in jobs.items()}, {
            0: ("verified", "normal"), 99: ("verified", "normal"),
            101: ("verified", "reduced"), 249: ("verified", "reduced"),
            251: ("imprecise", None), None: ("snap_unknown", None)})
        self.assertEqual(len({road.final_score for road in result.verified}), 1)  # confidence changes no score
        for road in result.not_verified:
            self.assertNoCommute(road)
        self.assertEqual(result.ranking, "complete")

    # Unknown commutes

    def test_no_route_is_neither_zero_points_nor_an_exclusion(self):
        good, unknown = self.place(5), self.place(None)
        result = self.ask()
        self.assertEqual((self.ids(result.verified), self.ids(result.not_verified)), ([good.pk], [unknown.pk]))
        road = result.not_verified[0]
        self.assertEqual((road.commute.state, result.ranking), ("no_route", "complete"))
        self.assertNoCommute(road)
        points = result.verified[0].score_range[0]
        self.assertEqual(road.score_range, (points, round(points + 27.5, 2)))
        self.assertAlmostEqual(road.score_without_commute, points / 0.725, delta=0.02)

    def test_reasons_of_the_worker_send_nothing_and_keep_all_jobs(self):
        better, worse = self.place(5), self.place(5, required_experience_years=9)
        self.place(5, north="0.5")  # 55 km: outside the radius on any road
        self.set_worker(preferred_travel_radius_km=20)
        for state, change in {
            "no_consent": lambda: commute_consent.withdraw(self.worker),
            "mode_unsupported": lambda: self.set_worker(transport_preference="transit"),
            "mode_unspecified": lambda: self.set_worker(transport_preference="unspecified"),
            "no_location": lambda: self.set_worker(latitude=None, longitude=None),
        }.items():
            with self.subTest(state):
                self.set_worker(transport_preference="walk", latitude=HOME[0], longitude=HOME[1])
                commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
                change()
                result = self.ask()
                self.assertEqual((result.ranking, result.not_checked, result.verified), ("without_commute", 0, []))
                # Without a home, nothing says that the third job is far away.
                self.assertEqual(self.ids(result.not_verified)[0], better.pk)
                self.assertIn(worse.pk, self.ids(result.not_verified))
                self.assertEqual(len(result.not_verified), 3 if state == "no_location" else 2)
                self.assertEqual({road.commute.state for road in result.not_verified}, {state})
                for road in result.not_verified:
                    self.assertNoCommute(road)
        self.assertEqual(self.provider.requests, [])

    def test_routing_off(self):
        self.place(5)
        with self.settings(GEOAPIFY_ROUTING={**ROUTING, "ENABLED": False}):
            result = self.ask()
        self.assertEqual((result.ranking, result.not_verified[0].commute.state, self.provider.requests),
                         ("without_commute", "temporarily_unavailable", []))

    def test_failures_end_the_lookup_and_are_not_repeated(self):
        jobs = [self.place(5) for _ in range(30)]
        for response, state in (
            (httpx.Response(429), "budget_exhausted"), (httpx.Response(500), "temporarily_unavailable"),
            (httpx.Response(401), "temporarily_unavailable"), (httpx.Response(200, json={}), "temporarily_unavailable"),
        ):
            with self.subTest(response.status_code):
                self.provider.requests.clear()
                self.provider.failures = [response]
                result = self.ask(limit=50)
                self.assertEqual((result.ranking, result.not_checked, result.verified), ("interrupted", 30, []))
                self.assertEqual(sorted(self.ids(result.not_verified)), [job.pk for job in jobs])
                self.assertEqual({road.commute.state for road in result.not_verified}, {state})
                self.assertEqual(len(self.provider.requests), 1)

    def test_failure_of_the_second_matrix_keeps_the_first(self):
        for _ in range(30):
            self.place(5)
        self.provider.failures = [None, httpx.Response(503)]
        result = self.ask(limit=50)
        self.assertEqual((result.ranking, result.not_checked, len(result.verified), len(result.not_verified)),
                         ("interrupted", 5, 25, 5))
        self.assertEqual(len(self.provider.requests), 2)

    def test_our_budget(self):
        self.place(5)
        with self.settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 1}):
            result = self.ask()
        self.assertEqual((result.ranking, result.not_verified[0].commute.state, self.provider.requests),
                         ("interrupted", "budget_exhausted", []))

    # What is looked up

    def test_cache(self):
        for _ in range(30):
            self.place(5)
        first, second = self.ask(limit=50), self.ask(limit=50)
        self.assertEqual(len(self.provider.requests), 2)
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [25, 5])
        self.assertEqual([road.final_score for road in first.verified], [road.final_score for road in second.verified])

    def test_only_two_matrices_then_the_cache_helps(self):
        for number in range(80):
            self.place(10 + number / 100)
        first = self.ask(limit=50)
        self.assertEqual((first.ranking, first.not_checked, len(first.verified)), ("limited", 30, 50))
        self.assertEqual({road.commute.state for road in first.not_verified}, {"not_checked"})
        second = self.ask(limit=50)
        self.assertEqual((second.ranking, len(self.provider.requests)), ("complete", 4))

    def test_jobs_that_cannot_matter_are_not_looked_up(self):
        near = [self.place(2.5) for _ in range(25)]
        self.place(60, north="0.3")
        result = self.ask(limit=5)
        self.assertEqual((result.ranking, result.not_checked, len(result.verified)), ("complete", 0, 5))
        self.assertEqual(self.ids(result.verified), [job.pk for job in near[:5]])
        self.assertEqual(len(self.provider.requests), 1)

    def test_very_far_jobs_do_not_spoil_a_matrix(self):
        near, far = self.place(5), self.place(200, north="0.7")
        result = self.ask()
        self.assertEqual((self.ids(result.verified), self.ids(result.not_verified)), ([near.pk], [far.pk]))
        self.assertEqual(result.not_verified[0].commute.state, "too_far")
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [1])

    def test_a_complete_ranking_equals_the_full_calculation(self):
        self.compare_with_the_full_calculation(random.Random(3))

    def test_a_complete_ranking_equals_the_full_calculation_again(self):
        self.compare_with_the_full_calculation(random.Random(4))

    def compare_with_the_full_calculation(self, chance):
        seen = {"complete": 0, "limited": 0}
        for _ in range(7):
            self.provider.roads.clear()
            Application.objects.all().delete()
            JobPost.objects.all().delete()
            route_service.CachedRoute.objects.all().delete()
            RouteRequest.objects.all().delete()
            radius, limit = chance.choice([None, 8, 15]), chance.choice([3, 10, 20])
            self.set_worker(preferred_travel_radius_km=radius, expected_wage=100, experience_years=3)
            detour = chance.choice([1.2, 4])
            expected = []
            for number in range(65):
                latitude = HOME[0] + Decimal(chance.randrange(-150, 150)) / 1000 + Decimal("0.0004")
                longitude = HOME[1] + Decimal(chance.randrange(-150, 150)) / 1000 - Decimal("0.0004")
                job = self.job(latitude, longitude)
                JobPost.objects.filter(pk=job.pk).update(
                    required_experience_years=chance.choice([0, 3, 4, 6, 12]), wage_amount=chance.choice([50, 90, 100]))
                job.refresh_from_db()
                sent = round(float(latitude), 3), round(float(longitude), 3)
                snap = chance.choice([0, 0, 180, 240])
                straight = _metres_between(Coordinates(*map(float, HOME)), Coordinates(*sent))
                # The shortest road that is possible from the snapped place, and longer ones.
                road = max(straight - snap, 1) * chance.uniform(1, detour)
                if sent in self.provider.roads:  # two jobs in one cell
                    road, snap = self.provider.roads[sent], self.provider.snaps[sent]
                self.provider.roads[sent], self.provider.snaps[sent] = road, snap
                if radius is None or road / 1000 <= radius:
                    match = services.evaluate_match(self.worker, job, direction="worker_to_job")
                    availability, _ = services.calculate_availability_preference_score(self.worker, job, road / 1000)
                    expected.append((-services.calculate_final_match_score(
                        match.skill.skill_score, services.calculate_distance_score(road / 1000),
                        match.experience_score, availability, match.reliability_verification_score), job.pk))
            result = self.ask(limit)
            seen[result.ranking] += 1
            if result.ranking == "complete":
                self.assertEqual([(-road.final_score, road.match.job.id) for road in result.verified],
                                 sorted(expected)[:limit])
            else:
                self.assertGreater(result.not_checked, 0)
        self.assertGreater(seen["complete"], 2)

    # Permission and eligibility

    def test_jobs_of_employers_who_are_not_accepted(self):
        applied = self.place(5)
        application = Application.objects.create(worker=self.worker, job=applied)
        shown = self.place(5)
        client = APIClient()
        client.force_authenticate(self.worker.user)
        for change, undo in (
            (lambda: EmployerProfile.objects.update(verification_status="UNVERIFIED"),
             lambda: EmployerProfile.objects.update(verification_status="VERIFIED")),
            (lambda: User.objects.filter(pk=self.boss.pk).update(is_active=False),
             lambda: User.objects.filter(pk=self.boss.pk).update(is_active=True)),
        ):
            detail = reverse("jobs:detail", args=[shown.pk])
            self.assertEqual(client.get(detail).status_code, 200)
            self.assertEqual(len(client.get("/api/jobs/browse/").json()), 2)
            change()
            result = self.ask()
            self.assertEqual((result.verified, result.not_verified, result.ranking), ([], [], "complete"))
            self.assertEqual(client.get("/api/jobs/browse/").json(), [])
            self.assertEqual(client.get(detail).status_code, 404)
            refused = client.post(self.applications_url, {"job": shown.pk}, format="json")
            self.assertEqual(refused.status_code, 400)
            history = client.get(self.applications_url).json()
            self.assertEqual([row["id"] for row in history], [application.pk])
            undo()
        self.assertEqual(self.provider.requests, [])
        self.assertEqual(client.post(self.applications_url, {"job": shown.pk}, format="json").status_code, 201)

    applications_url = "/api/applications/"

    def during(self, name, change):
        """Make a change just before a step of the lookup."""

        real = getattr(route_service, name)

        def wrapper(*args, **kwargs):
            change()
            return real(*args, **kwargs)

        return patch.object(route_service, name, wrapper)

    def test_an_employer_who_is_no_longer_accepted_before_the_permission(self):
        other = EmployerProfile.objects.create(
            user=make_user("other boss", User.Role.EMPLOYER), verification_status="VERIFIED")
        self.place(5)
        kept = self.place(5, employer=other)
        with self.during("_authorize", lambda: EmployerProfile.objects.filter(
                pk=self.company.pk).update(verification_status="REJECTED")):
            result = self.ask()
        # Made again without that job, of which nothing was sent.
        self.assertEqual((self.ids(result.verified), result.not_verified, result.ranking), ([kept.pk], [], "complete"))
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [1])

    def test_withdrawal_after_the_first_matrix(self):
        for _ in range(30):
            self.place(5)
        real = ranking.recheck

        def recheck(commutes):
            commute_consent.withdraw(self.worker)
            return real(commutes)

        with patch.object(ranking, "recheck", recheck):
            result = self.ask(limit=50)
        self.assertEqual((result.verified, result.ranking), ([], "without_commute"))
        self.assertEqual({road.commute.state for road in result.not_verified}, {"no_consent"})
        for road in result.not_verified:
            self.assertNoCommute(road)

    # The endpoint

    def test_endpoint(self):
        self.place(5.678), self.place(None)
        client = APIClient()
        client.force_authenticate(self.worker.user)
        with patch("recommendations.views.recommend_jobs", partial(recommend_jobs, transport=self.provider.transport)):
            data = client.get("/api/recommendations/jobs/").json()
        self.assertEqual((set(data), data["ranking"]), ({"ranking", "not_checked", "verified", "not_verified"}, "complete"))
        verified, unknown = data["verified"][0], data["not_verified"][0]
        self.assertEqual(verified["commute"], {
            "state": "verified", "mode": "walk", "confidence": "normal", "radius": "not_set",
            "distance_km": 5.68, "duration_minutes": 19})
        self.assertEqual((verified["score_basis"], unknown["score_basis"]), ("with_commute", "without_commute"))
        self.assertIsNone(unknown["final_score"])
        self.assertEqual(unknown["commute"], {
            "state": "no_route", "mode": "walk", "confidence": None, "radius": None,
            "distance_km": None, "duration_minutes": None})
        codes = [code["code"] for row in (verified, unknown) for code in row["reason_codes"] + row["warning_codes"]]
        self.assertFalse([code for code in codes if "distance" in code or "radius" in code])
        self.assertNotIn("85.3", json.dumps(data))
        with self.settings(ROAD_MATCHING_ENABLED=False):
            self.assertIsInstance(client.get("/api/recommendations/jobs/").json(), list)


class ScoringTests(SimpleTestCase):
    def test_examples_of_the_contract(self):
        points = 0.4 * 85 + 0.15 * 100 + 0.075 * 90 + 0.1 * 80
        for road, radius, total in ((6, 10, 85.25), (6, None, 81.5), (12, 10, 77.75)):
            self.assertAlmostEqual(points + scoring.commute_points(road, radius), total)
        self.assertEqual(scoring.score_without_commute(points), 87.93)
        self.assertAlmostEqual(scoring.max_commute_points(), 27.5)

    def test_missing_snapping_is_not_zero(self):
        commute = Commute(1, 1, RouteStatus.OK, 5000.0, 600.0, None)
        self.assertEqual(scoring.view(commute, "walk", 10), CommuteView("snap_unknown", "walk"))
        for snap, state, confidence in (
            (100, "verified", "normal"), (100.1, "verified", "reduced"), (250, "verified", "reduced"),
            (250.1, "imprecise", None),
        ):
            seen = scoring.view(Commute(1, 1, RouteStatus.OK, 5000.0, 600.0, snap), "walk", 10)
            self.assertEqual((seen.state, seen.confidence), (state, confidence))

    def test_points_never_grow_with_the_distance(self):
        for radius in (None, 0, 1, 7, 30):
            points = [scoring.commute_points(step / 10, radius) for step in range(700)]
            self.assertEqual(points, sorted(points, reverse=True))
