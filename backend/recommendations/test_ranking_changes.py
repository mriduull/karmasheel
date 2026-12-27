"""Rankings while something changes, their limits, and applications at the same moment.

Regression tests of the review of Phase 3E.2. Everything is made up.
"""

import math
import random
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.db import connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from applications import serializers as application_serializers
from applications.models import Application
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import EmployerProfile, WorkerProfile

from . import commute_scoring as scoring
from . import ranking, route_service
from . import test_commute_service as base
from . import test_ranking
from .geoapify_routing import Coordinates, _metres_between
from .models import CachedRoute, RouteRequest
from .ranking import recommend_jobs
from .test_ranking import HOME, RoadProvider
from .test_route_service import POLICY, ROUTING


class Setup(base.Fixture):
    """``RankingTests`` without its tests."""

    setUp = test_ranking.RankingTests.setUp
    place = test_ranking.RankingTests.place
    set_worker = test_ranking.RankingTests.set_worker
    ask = test_ranking.RankingTests.ask
    ids = test_ranking.RankingTests.ids

    def before(self, name, change, times=1, module=route_service):
        """Make a change just before a step, at most ``times`` times."""

        real, calls = getattr(module, name), []

        def wrapper(*args, **kwargs):
            calls.append(name)
            if len(calls) <= times:
                change()
            return real(*args, **kwargs)

        return patch.object(module, name, wrapper)

    def on_request(self, change):
        """Make a change after a request was sent and before its result is accepted."""

        real = route_service.find_matrix

        def find_matrix(*args, **kwargs):
            result = real(*args, **kwargs)
            change(len(self.provider.requests))
            return result

        return patch.object(route_service, "find_matrix", find_matrix)

    def update(self, job, **values):
        return lambda: JobPost.objects.filter(pk=job.pk).update(**values)

    def assertSameAsNow(self, result, limit=20):
        """The result is the one that the current data and the cache give."""

        self.worker = WorkerProfile.objects.select_related("user").get(pk=self.worker.pk)
        count = len(self.provider.requests)
        again = self.ask(limit)
        self.assertEqual(len(self.provider.requests), count)

        def shown(roads):
            return [(road.match.job.id, road.commute, road.final_score, road.score_without_commute, road.score_range,
                     road.match.job.wage_amount, road.match.worker.transport_preference) for road in roads]

        self.assertEqual((result.ranking, shown(result.verified), shown(result.not_verified)),
                         (again.ranking, shown(again.verified), shown(again.not_verified)))


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class ChangingRankingTests(Setup, TestCase):
    # 1. Completeness

    def one_certain_job(self):
        top = self.place(2.5)
        skipped = [self.place(12, north="0.1") for _ in range(3)]
        with self.settings(GEOAPIFY_ROUTING={**ROUTING, "MATRIX_MAX_PAIRS": 1}):
            result = self.ask(1)
        self.assertEqual((self.ids(result.verified), result.ranking), ([top.pk], "complete"))
        self.assertEqual(len(self.provider.requests), 1)  # the others cannot matter
        CachedRoute.objects.all().delete()
        self.provider.requests.clear()
        return top, skipped

    def test_the_best_job_is_closed_at_the_end(self):
        top, skipped = self.one_certain_job()
        with self.settings(GEOAPIFY_ROUTING={**ROUTING, "MATRIX_MAX_PAIRS": 1}), \
                self.before("recheck", self.update(top, status="CLOSED"), module=ranking):
            result = self.ask(1)
        # One request is left. It verifies one job, and the equal ones could still be better.
        self.assertEqual((self.ids(result.verified), len(self.provider.requests)), ([skipped[0].pk], 2))
        self.assertEqual((result.ranking, result.not_checked), ("limited", 2))
        with self.before("recheck", self.update(skipped[0], status="CLOSED"), module=ranking):
            result = self.ask(1)
        self.assertEqual((self.ids(result.verified), result.ranking), ([skipped[1].pk], "complete"))

    def test_the_best_job_moves_at_the_end(self):
        top, skipped = self.one_certain_job()
        for change, expected in (
            (self.update(top, longitude=HOME[1] + Decimal("0.05")), 14), (self.update(top, wage_amount=2), 14)):
            self.provider.roads[27.72, 85.35] = 14000
            with self.before("recheck", change, module=ranking):
                result = self.ask(1)
            self.assertEqual((self.ids(result.verified), result.ranking), ([skipped[0].pk], "complete"))
            self.assertSameAsNow(result, 1)

    def test_changes_that_never_end(self):
        """Then nothing is called complete, and every job that was skipped counts."""

        top, skipped = self.one_certain_job()
        wages = iter(range(2, 100))
        with self.settings(GEOAPIFY_ROUTING={**ROUTING, "MATRIX_MAX_PAIRS": 1}), \
                self.before("recheck", lambda: self.update(top, wage_amount=next(wages))(), 99, ranking):
            result = self.ask(1)
        self.assertEqual((result.verified, result.ranking, result.not_checked), ([], "interrupted", 4))
        self.assertEqual(len(self.provider.requests), 1)
        self.assertEqual(result.not_verified[0].commute.state, "temporarily_unavailable")
        with self.before("recheck", lambda: self.update(
                JobPost.objects.filter(status="ACTIVE").order_by("pk").first(), status="CLOSED")(), 99, ranking):
            result = self.ask(1)
        self.assertNotIn(result.ranking, ["complete"] if not result.verified else [])

    # 2. Requests

    def test_lost_results_count_as_requests(self):
        for name, change in {
            "closed": lambda number: JobPost.objects.filter(
                pk__in=JobPost.objects.filter(status="ACTIVE").order_by("pk")[:25]).update(status="CLOSED"),
            "home": lambda number: WorkerProfile.objects.update(latitude=HOME[0] + Decimal(number + 1) / 1000),
            "way": lambda number: WorkerProfile.objects.update(transport_preference=("drive", "walk")[number % 2]),
            "radius": lambda number: WorkerProfile.objects.update(preferred_travel_radius_km=30 + number),
        }.items():
            with self.subTest(name):
                self.set_worker(latitude=HOME[0], transport_preference="walk", preferred_travel_radius_km=None)
                Application.objects.all().delete()
                JobPost.objects.all().delete()
                CachedRoute.objects.all().delete()
                self.count, self.provider = 0, RoadProvider()
                for _ in range(75):
                    self.place(5)
                with self.on_request(change):
                    result = self.ask()
                self.assertLessEqual(len(self.provider.requests), 2)
                self.assertTrue(all(len(request["targets"]) <= 25 for request in self.provider.requests))
                self.assertIn(result.ranking, ("limited", "interrupted"))
                self.assertGreater(result.not_checked, 0)

    def test_a_failure_is_not_repeated_after_a_change(self):
        self.place(5)
        self.provider.failures = [httpx.Response(500)] * 3
        with self.on_request(lambda number: self.set_worker(preferred_travel_radius_km=30 + number)):
            result = self.ask()
        self.assertEqual((len(self.provider.requests), result.ranking, result.verified), (1, "interrupted", []))

    def test_the_cache_uses_no_requests(self):
        jobs = [self.place(5) for _ in range(100)]
        self.ask(200), self.ask(200)  # 50 each
        self.provider.requests.clear()
        extra = [self.place(5) for _ in range(50)]
        result = self.ask(200)
        self.assertEqual((len(self.provider.requests), len(result.verified), result.ranking),
                         (2, len(jobs + extra), "complete"))

    # 3. One state of the worker and the jobs

    def test_the_worker_changes_during_a_ranking(self):
        far, near = self.place(5), self.place(2.4, north="0.005")
        walk = {"transport_preference": "walk", "preferred_travel_radius_km": 10, "latitude": HOME[0],
                "expected_wage": None}
        for change in ({"transport_preference": "drive", "preferred_travel_radius_km": 1},
                       {"preferred_travel_radius_km": 3}, {"transport_preference": "bicycle"},
                       {"expected_wage": 50}, {"latitude": HOME[0] + Decimal("0.001")}):
            for step in ("start", "_read", "_begin", "_authorize", "request", "_finish", "recheck"):
                with self.subTest(change, step=step):
                    self.set_worker(**walk)
                    CachedRoute.objects.all().delete()
                    self.provider.requests.clear()
                    done = []

                    def edit(*args):
                        if not done:
                            done.append(WorkerProfile.objects.filter(pk=self.worker.pk).update(**change))

                    if step == "start":
                        edit()  # the caller still has the old worker
                        result = self.ask()
                    elif step == "request":
                        with self.on_request(edit):
                            result = self.ask()
                    else:
                        with self.before(step, edit, module=ranking if step == "recheck" else route_service):
                            result = self.ask()
                    self.assertLessEqual(len(self.provider.requests), 2)
                    mode = {**walk, **change}["transport_preference"]
                    self.assertEqual({road.commute.mode for road in result.verified + result.not_verified} - {mode}, set())
                    if step in ("start", "_read", "_begin", "_authorize"):
                        self.assertEqual({request["mode"] for request in self.provider.requests} - {mode}, set())
                    self.assertEqual(result.ranking, "complete")
                    self.assertSameAsNow(result)
        self.assertTrue(far and near)

    def test_a_job_changes_during_a_ranking(self):
        skill = base.SkillTag.objects.create(subcategory=self.kind["subcategory"], name="Synthetic skill")
        for name, change in {
            "wage": lambda job: self.update(job, wage_amount=7)(),
            "years": lambda job: self.update(job, required_experience_years=9)(),
            "skills": lambda job: job.required_skills.add(skill),
            "place": lambda job: self.update(job, latitude=HOME[0] + Decimal("0.021"))(),
            "employer": lambda job: EmployerProfile.objects.update(organization_name="Synthetic", address="x"),
        }.items():
            for step in ("_begin", "_finish", "recheck"):
                with self.subTest(name, step=step):
                    JobPost.objects.all().delete()
                    EmployerProfile.objects.update(organization_name="", address="")
                    job = self.place(5)
                    self.provider.roads[27.721, round(float(job.longitude), 3)] = 6000
                    with self.before(step, lambda: change(job), module=ranking if step == "recheck" else route_service):
                        result = self.ask()
                    self.assertEqual((len(result.verified), result.ranking), (1, "complete"))
                    self.assertSameAsNow(result)

    def test_a_change_that_is_no_reason_to_measure_again_costs_nothing(self):
        self.place(5)
        with self.on_request(lambda number: self.set_worker(expected_wage=50)):
            result = self.ask()
        self.assertEqual((len(result.verified), result.ranking, len(self.provider.requests)), (1, "complete", 1))

    # 4. Eligibility before anything is sent

    def test_nothing_is_sent_for_a_job_that_the_worker_cannot_apply_to(self):
        for name, change in {
            "deadline": lambda job: self.update(job, application_deadline=timezone.now() - timedelta(seconds=1))(),
            "applied": lambda job: Application.objects.create(worker=self.worker, job=job),
            "withdrawn before": lambda job: Application.objects.create(worker=self.worker, job=job, status="WITHDRAWN"),
            "closed": lambda job: self.update(job, status="CLOSED")(),
        }.items():
            with self.subTest(name):
                Application.objects.all().delete()
                JobPost.objects.all().delete()
                CachedRoute.objects.all().delete()
                self.provider.requests.clear()
                refused, kept = self.place(5), self.place(5)
                with self.before("_authorize", lambda: change(refused)):
                    result = self.ask()
                self.assertEqual(self.ids(result.verified + result.not_verified), [kept.pk])
                sent = [target["location"][0] for request in self.provider.requests for target in request["targets"]]
                self.assertEqual(sent, [round(float(kept.longitude), 3)])

    def test_nothing_is_sent_for_a_worker_who_is_no_longer_available(self):
        self.place(5)
        with self.before("_authorize", lambda: self.set_worker(is_available=False)):
            result = self.ask()
        self.assertEqual((self.provider.requests, result.verified, result.not_verified), ([], [], []))

    def test_an_application_after_the_validation(self):
        history = Application.objects.create(worker=self.worker, job=self.place(5))
        client = APIClient()
        client.force_authenticate(self.worker.user)
        real = application_serializers.ApplicationCreateSerializer.validate
        for name, change, undo in (
            ("employer", lambda job: EmployerProfile.objects.update(verification_status="REJECTED"),
             lambda: EmployerProfile.objects.update(verification_status="VERIFIED")),
            ("account", lambda job: self.boss_active(False), lambda: self.boss_active(True)),
            ("closed", lambda job: self.update(job, status="CLOSED")(), lambda: None),
            ("deadline", lambda job: self.update(job, application_deadline=timezone.now())(), lambda: None),
            ("deleted", lambda job: JobPost.objects.filter(pk=job.pk).delete(), lambda: None),
        ):
            with self.subTest(name):
                job = self.place(5)

                def validate(serializer, attrs):
                    attrs = real(serializer, attrs)
                    change(job)
                    return attrs

                with patch.object(application_serializers.ApplicationCreateSerializer, "validate", validate):
                    response = client.post("/api/applications/", {"job": job.pk}, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("job", response.json())
                self.assertEqual(list(Application.objects.all()), [history])
                self.assertEqual([row["id"] for row in client.get("/api/applications/").json()], [history.pk])
                undo()
        response = client.post("/api/applications/", {"job": self.place(5).pk, "worker_note": "Hello"}, format="json")
        self.assertEqual((response.status_code, response.json()["worker_note"]), (201, "Hello"))

    def boss_active(self, active):
        type(self.boss).objects.filter(pk=self.boss.pk).update(is_active=active)

    # 5. The cache first

    def with_one_stored_job(self):
        stored = self.place(12, north="0.1")
        self.ask()
        self.provider.requests.clear()
        self.near = [self.place(5) for _ in range(30)]
        return stored

    def test_stored_measurements_are_used_without_any_budget(self):
        stored = self.with_one_stored_job()
        with self.settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 1}):
            result = self.ask(50)
        self.assertEqual((self.ids(result.verified), self.provider.requests), ([stored.pk], []))
        self.assertEqual((result.ranking, result.not_checked, len(result.not_verified)), ("interrupted", 30, 30))
        self.provider.failures = [httpx.Response(429)]
        result = self.ask(50)
        self.assertEqual((self.ids(result.verified), len(self.provider.requests)), ([stored.pk], 1))

    def test_stored_measurements_can_make_a_request_unnecessary(self):
        best = self.place(2.5)
        self.ask()
        self.provider.requests.clear()
        for _ in range(5):
            self.place(12, north="0.1")
        result = self.ask(1)
        self.assertEqual((self.ids(result.verified), result.ranking, self.provider.requests), ([best.pk], "complete", []))

    def test_the_cache_gives_nothing_without_permission_or_eligibility(self):
        stored = self.with_one_stored_job()
        JobPost.objects.exclude(pk=stored.pk).delete()
        row = CachedRoute.objects.get()

        def restore():
            row.save(force_insert=not CachedRoute.objects.exists())

        for name, change, undo in (
            ("closed", self.update(stored, status="CLOSED"), self.update(stored, status="ACTIVE")),
            ("employer", lambda: EmployerProfile.objects.update(verification_status="REJECTED"),
             lambda: EmployerProfile.objects.update(verification_status="VERIFIED")),
            ("unavailable", lambda: self.set_worker(is_available=False), lambda: self.set_worker(is_available=True)),
            ("way", lambda: self.set_worker(transport_preference="transit"),
             lambda: self.set_worker(transport_preference="walk")),
            ("permission", lambda: commute_consent.withdraw(self.worker), lambda: None),
        ):
            for step in ("start", "_read"):
                with self.subTest(name, step=step):
                    if step == "start":
                        change()
                        result = self.ask()
                    else:
                        with self.before("_read", change):
                            result = self.ask()
                    self.assertEqual((result.verified, self.provider.requests), ([], []))
                    undo()
                    restore()


class LowerBoundTests(SimpleTestCase):
    # 6

    def box(self, one, two):
        return scoring.box_km(*(SimpleNamespace(latitude=Decimal(str(lat)), longitude=Decimal(str(lon)))
                                for lat, lon in (one, two)))

    def test_across_180_degrees(self):
        self.assertAlmostEqual(self.box((27, 179.999), (27, -179.999)), 0.198, delta=0.001)
        self.assertEqual(scoring.lowest_road_km(self.box((27, 179.999), (27, -179.999))), 0)
        self.assertLess(self.box((27, 180), (27, -180)), 1e-9)
        self.assertAlmostEqual(self.box((27.7, 85.3), (27.7, 85.4)), 9.845, delta=0.001)  # as before

    def test_over_a_pole(self):
        self.assertLess(self.box((89.99, 0), (89.99, 180)), 2.3)
        self.assertLess(self.box((60, 0), (60, 180)), 6672)

    def test_never_more_than_the_straight_line_anywhere(self):
        chance = random.Random(5)
        for _ in range(60000):
            one = chance.uniform(-90, 90), chance.choice([chance.uniform(-180, 180), 180, -180, 179.99])
            size = chance.choice([0.01, 0.3, 5, 360])
            two = (max(-90, min(90, one[0] + chance.uniform(-size, size))),
                   (one[1] + chance.uniform(-size, size) + 540) % 360 - 180)
            real = _metres_between(Coordinates(*one), Coordinates(*two)) / 1000
            self.assertLessEqual(self.box(one, two) * 0.99999, real + 1e-6, (one, two))

    def test_the_bound_holds_on_the_ellipsoid_with_rounding_and_snapping(self):
        """Against the straight tunnel through WGS84, which is shorter than any road."""

        def point(latitude, longitude):
            phi, theta = math.radians(latitude), math.radians(longitude)
            normal = 6378.137 / math.sqrt(1 - 0.00669437999014 * math.sin(phi) ** 2)
            return (normal * math.cos(phi) * math.cos(theta), normal * math.cos(phi) * math.sin(theta),
                    normal * (1 - 0.00669437999014) * math.sin(phi))

        chance = random.Random(6)
        for number in range(40000):
            latitude = chance.choice([0, chance.uniform(-85, 85), chance.uniform(26, 31)])
            longitude = chance.choice([179.9995, chance.uniform(-180, 180)])
            size = chance.choice([0.01, 0.1, 1])
            other = (latitude + chance.uniform(-size, size),
                     (longitude + chance.uniform(-size, size) + 540) % 360 - 180)
            lowest = scoring.lowest_road_km(self.box((latitude, longitude), other))
            # Rounded, and then moved by 250 m towards each other.
            ends = [point(round(a, 3), round(b, 3)) for a, b in ((latitude, longitude), other)]
            self.assertLessEqual(lowest, max(0, math.dist(*ends) - 0.5) + 1e-9, (latitude, longitude, other))


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class ConcurrentRankingTests(base.Fixture, TransactionTestCase):
    """Real processes and transactions."""

    run_together, process = base.ConcurrentCommuteTests.run_together, base.ConcurrentCommuteTests.process

    def setUp(self):
        self.context = base.multiprocessing.get_context("fork")
        self.make()

    def apply(self, worker, job):
        client = APIClient()
        client.force_authenticate(worker.user)
        return client.post("/api/applications/", {"job": job.pk}, format="json").status_code

    def test_an_application_waits_for_a_change_that_is_being_made(self):
        answer = self.context.Value("i", 0)
        for name, change in {
            "employer": lambda: EmployerProfile.objects.update(verification_status="REJECTED"),
            "account": lambda: type(self.boss).objects.filter(pk=self.boss.pk).update(is_active=False),
            "job": lambda: JobPost.objects.update(status="CLOSED"),
        }.items():
            with self.subTest(name):
                EmployerProfile.objects.update(verification_status="VERIFIED")
                type(self.boss).objects.update(is_active=True)
                JobPost.objects.update(status="ACTIVE")
                go, done = self.process(
                    lambda: setattr(answer, "value", self.apply(self.worker, self.near)))
                with transaction.atomic():
                    change()
                    go.set()
                    self.assertFalse(done.wait(1.5), "the application did not wait")
                self.assertTrue(done.wait(10))
                self.assertEqual(answer.value, 400)
                self.assertFalse(Application.objects.exists())

    def test_a_change_waits_for_an_application_that_is_being_stored(self):
        checked, answer = self.context.Event(), self.context.Value("i", 0)
        from applications import services
        real = services.check_open_for_applications

        def slow(job):
            real(job)
            if connection.in_atomic_block:
                checked.set()
                base.time.sleep(1)

        def work():
            with patch.object(services, "check_open_for_applications", slow):
                answer.value = self.apply(self.worker, self.near)

        go, done = self.process(work)
        go.set()
        self.assertTrue(checked.wait(10))
        EmployerProfile.objects.update(verification_status="REJECTED")
        self.assertTrue(Application.objects.exists())  # it was first
        self.assertTrue(done.wait(10))
        self.assertEqual(answer.value, 201)

    def test_a_snapshot_shows_one_moment(self):
        from .commute_service import snapshot
        go, done = self.process(lambda: WorkerProfile.objects.update(preferred_travel_radius_km=1))
        with snapshot():
            before = WorkerProfile.objects.get(pk=self.worker.pk).preferred_travel_radius_km
            go.set()
            self.assertTrue(done.wait(10))
            self.assertEqual(WorkerProfile.objects.get(pk=self.worker.pk).preferred_travel_radius_km, before)
        self.assertEqual(WorkerProfile.objects.get(pk=self.worker.pk).preferred_travel_radius_km, 1)

    def test_rankings_applications_and_changes_never_wait_in_a_circle(self):
        workers = [self.person(f"worker {n}") for n in range(3)]
        jobs = [self.job(f"27.7{n}0000", "85.330000") for n in range(1, 7)]

        def work(n):
            for step in range(6):
                if n < 3:
                    with self.assertNoLogs("recommendations.commute_service", "WARNING"), \
                            self.assertNoLogs("recommendations.route_service", "WARNING"):
                        recommend_jobs(workers[n], 5, transport=self.provider.transport)
                    self.apply(workers[n], jobs[(n + step) % 6])
                elif n == 3:
                    job = JobPost.objects.get(pk=jobs[step].pk)
                    job.latitude += Decimal("0.001")
                    job.save()
                elif n == 4:
                    commute_consent.withdraw(workers[step % 3])
                    commute_consent.grant(workers[step % 3], commute_consent.POLICY_VERSION)
                else:
                    company = EmployerProfile.objects.get(pk=self.company.pk)
                    company.verification_status = ("REJECTED", "VERIFIED")[step % 2]
                    company.save()
            return True

        self.assertEqual(self.run_together(6, work), [True] * 6)
        self.assertGreater(RouteRequest.objects.count(), 0)
