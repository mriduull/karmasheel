"""Advice by road. All places, jobs and answers are made up."""

import json
from functools import partial
from unittest.mock import patch

import httpx
from django.conf import settings
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from applications.models import Application
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import EmployerProfile, WorkerProfile
from taxonomy.models import SkillTag

from . import ranking, route_service, services, test_ranking
from .advisory import build_road_advisory
from .models import RouteRequest
from .ranking import recommend_jobs
from .test_commute_service import Fixture
from .test_ranking import HOME
from .test_route_service import POLICY, ROUTING

URL = "/api/recommendations/opportunities/"


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class RoadAdvisoryTests(Fixture, TestCase):
    base = test_ranking.RankingTests
    place, set_worker, ids, during = base.place, base.set_worker, base.ids, base.during

    def setUp(self):
        test_ranking.RankingTests.setUp(self)
        make = partial(SkillTag.objects.create, subcategory=self.kind["subcategory"])
        self.known, self.missing, self.other = make(name="Known"), make(name="Missing"), make(name="Other")
        self.worker.skills.add(self.known)

    def job_needing(self, road_km, *skills, **values):
        job = self.place(road_km, **values)
        job.required_skills.set(skills or (self.known, self.missing))
        return job

    def band(self, low, high):
        return self.settings(RECOMMENDATION_SETTINGS={
            **settings.RECOMMENDATION_SETTINGS, "NEAR_MISS_MIN_SCORE": low, "NEAR_MISS_MAX_SCORE": high})

    def advise(self):
        return build_road_advisory(self.worker, transport=self.provider.transport)

    def jobs(self, nears):
        return [near.road.match.job.id for near in nears]

    def score(self, job):
        """The final score by road, as recommendations give it."""

        roads = recommend_jobs(self.worker, 50, transport=self.provider.transport).verified
        return next(road.final_score for road in roads if road.match.job.id == job.pk)

    def assertUnknown(self, near):
        self.assertEqual((near.road.final_score, near.road.distance_score, near.road.travel_radius_score,
                          near.road.commute.distance_km, near.road.commute.duration_seconds), (None,) * 5)

    # Verified

    def test_the_score_by_road_decides(self):
        job = self.job_needing(18)  # 2.2 km in a straight line
        score = self.score(job)
        old = services.evaluate_match(self.worker, job, direction="worker_to_job").final_score
        self.assertGreater(old, score + 5)
        with self.band(score, score):
            advisory = self.advise()
        near = advisory.verified[0]
        self.assertEqual((near.road.match.job, near.road.final_score, near.score_certain, near.road.commute.distance_km),
                         (job, score, True, 18))
        self.assertEqual((advisory.ranking, advisory.not_checked, advisory.not_verified), ("complete", 0, []))
        for low, high in ((score + 0.01, 100), (0, score - 0.01), (old, old)):
            with self.band(low, high):
                self.assertEqual(self.advise().verified, [])

    def test_no_straight_line_is_calculated(self):
        self.job_needing(5)
        with patch.object(services, "haversine_distance_km", side_effect=AssertionError), \
                patch("jobs.services.haversine_distance_km", side_effect=AssertionError):
            self.assertEqual(len(self.advise().verified), 1)

    def test_skills_that_are_missing(self):
        first, second = self.job_needing(5), self.job_needing(6)
        third = self.job_needing(7, self.known, self.other)
        self.job_needing(5, self.known)  # nothing is missing
        with self.band(0, 100):
            skills = self.advise().missing_skills
        self.assertEqual(
            [(row.advisory.skill, row.advisory.job_ids, row.verified_count, row.not_verified_count) for row in skills],
            [(self.missing, [first.pk, second.pk], 2, 0), (self.other, [third.pk], 1, 0)])
        self.assertEqual(skills[0].advisory.reason,
                         "Learning Missing could strengthen your match for 2 near-miss jobs that require it.")

    # Unknown commutes

    def test_the_three_outcomes_are_kept_apart(self):
        self.set_worker(preferred_travel_radius_km=10)
        inside, no_route = self.job_needing(5), self.job_needing(None)
        self.job_needing(11), self.job_needing(5, north="0.5")  # one measured, one outside on any road
        with self.band(0, 100):
            advisory = self.advise()
        self.assertEqual((self.jobs(advisory.verified), self.jobs(advisory.not_verified), advisory.outside_radius),
                         ([inside.pk], [no_route.pk], 1))
        self.assertEqual(advisory.not_verified[0].road.commute.state, "no_route")
        self.assertUnknown(advisory.not_verified[0])
        skill = advisory.missing_skills[0]
        self.assertEqual((skill.advisory.missing_frequency, skill.verified_count, skill.not_verified_count), (2, 1, 1))

    def test_an_unknown_commute_is_judged_by_everything_else(self):
        self.job_needing(None)
        with self.band(0, 100):
            road = self.advise().not_verified[0].road
        known, (low, high) = road.score_without_commute, road.score_range
        with self.band(known, known):
            near, = self.advise().not_verified
            self.assertFalse(near.score_certain)
        with self.band(known + 0.01, 100):
            self.assertEqual(self.advise().not_verified, [])
        with self.band(low - 1, high + 1):
            self.assertEqual(self.advise().verified, [])

    def test_reasons_of_the_worker(self):
        job = self.job_needing(5)
        for state, change in {
            "no_consent": lambda: commute_consent.withdraw(self.worker),
            "mode_unsupported": lambda: self.set_worker(transport_preference="transit"),
            "mode_unspecified": lambda: self.set_worker(transport_preference="unspecified"),
            "no_location": lambda: self.set_worker(latitude=None, longitude=None),
        }.items():
            with self.subTest(state), self.band(0, 100):
                self.set_worker(transport_preference="walk", latitude=HOME[0], longitude=HOME[1])
                commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
                change()
                advisory = self.advise()
                self.assertEqual((advisory.ranking, advisory.verified, self.jobs(advisory.not_verified)),
                                 ("without_commute", [], [job.pk]))
                self.assertEqual(advisory.not_verified[0].road.commute.state, state)
                self.assertUnknown(advisory.not_verified[0])
                self.assertEqual(advisory.missing_skills[0].advisory.skill, self.missing)
        self.assertEqual(self.provider.requests, [])

    def test_failures(self):
        score = self.score(self.job_needing(5))
        route_service.CachedRoute.objects.all().delete()
        for response, state in ((httpx.Response(429), "budget_exhausted"), (httpx.Response(500), "temporarily_unavailable"),
                                (httpx.Response(200, json={}), "temporarily_unavailable")):
            with self.subTest(response.status_code), self.band(score - 1, score + 1):
                self.provider.failures = [response]
                advisory = self.advise()
                self.assertEqual((advisory.ranking, advisory.not_checked, advisory.verified,
                                  advisory.not_verified[0].road.commute.state), ("interrupted", 1, [], state))
                self.assertUnknown(advisory.not_verified[0])
                self.assertFalse(advisory.not_verified[0].score_certain)
                self.assertIn("Among the jobs checked, learning Missing", advisory.missing_skills[0].advisory.reason)

    def test_our_budget(self):
        self.job_needing(5)
        with self.settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 1}), self.band(0, 100):
            self.assertEqual(self.advise().not_verified[0].road.commute.state, "budget_exhausted")
        self.assertEqual(self.provider.requests, [])

    # The lookups

    def test_never_more_lookups_than_recommendations(self):
        for number in range(70):
            self.job_needing(5 + number / 100)
        with self.band(0, 100):
            advisory = self.advise()
            sent = list(self.provider.requests)
            self.assertLessEqual(len(sent), ranking.MAX_REQUESTS)
            route_service.CachedRoute.objects.all().delete()
            self.provider.requests.clear()
            recommend_jobs(self.worker, settings.RECOMMENDATION_SETTINGS["DEFAULT_RESULT_LIMIT"],
                           transport=self.provider.transport)
            self.assertEqual(self.provider.requests, sent)
            self.assertEqual(len(advisory.verified) + len(advisory.not_verified), 70)

    def test_a_job_that_was_skipped_and_is_certain(self):
        for _ in range(25):
            self.job_needing(2.5, self.known)
        skipped = self.job_needing(40, north="0.3", required_experience_years=9)
        with self.settings(RECOMMENDATION_SETTINGS={
                **settings.RECOMMENDATION_SETTINGS, "DEFAULT_RESULT_LIMIT": 5,
                "NEAR_MISS_MIN_SCORE": 1, "NEAR_MISS_MAX_SCORE": 75}):
            advisory = self.advise()
        self.assertEqual(len(self.provider.requests), 1)
        self.assertEqual(self.jobs(advisory.not_verified), [skipped.pk])
        near = advisory.not_verified[0]
        self.assertEqual((near.score_certain, near.road.commute.state), (True, "not_checked"))
        self.assertUnknown(near)
        self.assertEqual((advisory.ranking, advisory.not_checked), ("complete", 0))

    def test_a_job_that_was_skipped_and_is_open(self):
        for _ in range(25):
            self.job_needing(2.5, self.known)
        self.job_needing(40, north="0.3", required_experience_years=9)
        base = {**settings.RECOMMENDATION_SETTINGS, "DEFAULT_RESULT_LIMIT": 5}
        with self.settings(RECOMMENDATION_SETTINGS={**base, "NEAR_MISS_MIN_SCORE": 1}):
            points, most = self.advise().not_verified[0].road.score_range
        with self.settings(RECOMMENDATION_SETTINGS={
                **base, "NEAR_MISS_MIN_SCORE": points + 1, "NEAR_MISS_MAX_SCORE": 100}):
            advisory = self.advise()
        self.assertGreater(most, points + 1)
        self.assertEqual((advisory.ranking, advisory.not_checked), ("limited", 1))

    # Eligibility and changes

    def test_jobs_that_are_not_offered(self):
        self.job_needing(5, status=JobPost.Status.CLOSED)
        applied = self.job_needing(5)
        Application.objects.create(worker=self.worker, job=applied)
        with self.band(0, 100):
            self.assertEqual(self.advise().verified, [])
            self.job_needing(5)
            EmployerProfile.objects.update(verification_status="UNVERIFIED")
            advisory = self.advise()
        self.assertEqual((advisory.verified, advisory.not_verified, advisory.missing_skills), ([], [], []))
        self.assertEqual(self.provider.requests, [])

    def test_changes_during_the_lookup(self):
        for state, step, change in (
            ("no_consent", "_authorize", lambda: commute_consent.withdraw(self.worker)),
            ("no_consent", "_finish", lambda: commute_consent.withdraw(self.worker)),
            ("no_location", "_finish",
             lambda: WorkerProfile.objects.filter(pk=self.worker.pk).update(latitude=None, longitude=None)),
        ):
            with self.subTest(state=state, step=step), self.band(0, 100):
                JobPost.objects.all().delete()
                route_service.CachedRoute.objects.all().delete()
                self.set_worker(latitude=HOME[0], longitude=HOME[1])
                commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
                self.provider.requests.clear()
                self.job_needing(5)
                with self.during(step, change):
                    advisory = self.advise()
                self.assertEqual((advisory.verified, advisory.not_verified[0].road.commute.state), ([], state))
                self.assertUnknown(advisory.not_verified[0])
                self.assertEqual(len(self.provider.requests), step == "_finish")

    def test_a_job_closed_after_the_answer(self):
        self.job_needing(5)
        with self.during("_finish", lambda: JobPost.objects.update(status=JobPost.Status.CLOSED)), self.band(0, 100):
            advisory = self.advise()
        self.assertEqual((advisory.verified, advisory.not_verified, advisory.missing_skills), ([], [], []))

    # The endpoint

    def test_endpoint(self):
        self.job_needing(5.678), self.job_needing(None)
        client = APIClient()
        client.force_authenticate(self.worker.user)
        with patch("recommendations.views.build_road_advisory",
                   partial(build_road_advisory, transport=self.provider.transport)), self.band(0, 100):
            data = client.get(URL).json()
        self.assertEqual(set(data), {
            "ranking", "not_checked", "outside_radius", "verified", "not_verified", "missing_skills"})
        self.assertEqual((data["verified"][0]["commute"]["distance_km"], data["verified"][0]["score_certain"]), (5.68, True))
        unknown = data["not_verified"][0]
        self.assertEqual((unknown["commute"]["state"], unknown["final_score"], unknown["commute"]["distance_km"]),
                         ("no_route", None, None))
        skill = data["missing_skills"][0]
        self.assertEqual((skill["skill"]["id"], skill["missing_frequency"], skill["verified_count"],
                          skill["not_verified_count"], skill["reason_code"]["code"]),
                         (self.missing.pk, 2, 1, 1, "advisory_learn_skill"))
        self.assertNotIn("85.3", json.dumps(data))
        self.assertFalse(RouteRequest.objects.filter(for_visitor=True).exists())
        with self.settings(ROAD_MATCHING_ENABLED=False):
            self.assertEqual(set(client.get(URL).json()), {"near_miss_jobs", "missing_skills"})
        client.force_authenticate(self.boss)
        self.assertEqual(client.get(URL).status_code, 403)
