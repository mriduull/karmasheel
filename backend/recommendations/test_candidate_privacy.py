"""What an employer cannot find out about one worker, also not from the others.

Regression tests of the review of Phase 3E.3. Everything is made up.
"""

import json
import math
import time
from datetime import datetime, timezone
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import User
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, WorkerProfile

from . import commute_labels, route_service
from . import test_candidates as shared
from . import test_commute_service as base
from .commute_labels import commute_labels as find_labels
from .geoapify_routing import Coordinates, _metres_between
from .models import CachedRoute, CommuteUse, EmployerCommuteLabel, RouteRequest
from .test_route_service import POLICY, ROUTING

LABELS_ON = override_settings(EMPLOYER_COMMUTE_LABELS=True)
FIRST = 85.3, 27.7  # the first place, as it is sent


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class Privacy(shared.Employers, TestCase):
    def setUp(self):
        clock = patch.object(route_service, "_now", lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
        clock.start()
        self.addCleanup(clock.stop)
        self.make()

    def forget(self):
        for model in (EmployerCommuteLabel, CachedRoute, CommuteUse, RouteRequest):
            model.objects.all().delete()
        self.roads.requests.clear()
        self.roads.failure = None


class OtherWorkersTests(Privacy):
    """The private data of one worker, and the labels of all the others."""

    def make(self):
        super().make()
        self.target = self.candidate("target", ("27.900000", "85.300000"))  # agreed, but too far
        modes = ["walk", "drive", "bicycle"]
        self.others = [self.candidate(f"worker {n}", mode=modes[n % 3]) for n in range(25)]

    def states(self):
        """Every one of them gives the target itself the same label."""

        def edit(**values):
            return lambda: WorkerProfile.objects.filter(pk=self.target.pk).update(**values)

        return {
            "too far": lambda: None, "withdrawn": lambda: commute_consent.withdraw(self.target),
            "never agreed": lambda: CommuteConsent.objects.filter(worker=self.target).delete(),
            "other way": edit(transport_preference="motorcycle"), "transit": edit(transport_preference="transit"),
            "no place": edit(latitude=None, longitude=None), "very far": edit(latitude=Decimal("29.3")),
            "small radius": edit(preferred_travel_radius_km=2),
            "address": edit(address="Exact private home address"),
        }

    def reset(self):
        self.forget()
        WorkerProfile.objects.filter(pk=self.target.pk).update(
            latitude=Decimal("27.9"), longitude=Decimal("85.3"), transport_preference="walk",
            preferred_travel_radius_km=10, address="")
        commute_consent.grant(self.target, commute_consent.POLICY_VERSION)

    def answers(self, times=1, limit=50, **settings):
        """The whole answers of the API for each state of the target."""

        found = {}
        for name, change in self.states().items():
            self.reset()
            change()
            if "failure" in settings:
                self.roads.failure = httpx.Response(settings["failure"])
            with self.settings(ROUTE_SERVICE={**POLICY, **settings.get("policy", {})}), self.api() as client:
                found[name] = [client.get(self.url(), {"limit": limit}).content for _ in range(times)]
        return found

    def test_the_first_25_are_fixed(self):
        """The reviewed case: worker 26 moved up when the target withdrew."""

        with LABELS_ON:
            found = self.answers(times=2)
        self.assertEqual({tuple(answers) for answers in found.values()}, {tuple(found["too far"])})
        labels = [row["commute"] for row in json.loads(found["withdrawn"][1])]
        self.assertEqual(labels, ["not_confirmed"] + ["workable"] * 24 + ["not_confirmed"])

    def assertNothingShown(self, **scarce):
        """As configured, with labels off."""

        found = self.answers(**scarce)
        self.assertEqual(len({answers[0] for answers in found.values()}), 1)
        self.assertEqual((self.roads.requests, EmployerCommuteLabel.objects.count()), ([], 0))
        self.assertNotIn(b'"workable"', found["withdrawn"][0])

    def test_as_configured_nothing_can_be_seen(self):
        self.assertNothingShown()

    def test_as_configured_without_credits(self):
        self.assertNothingShown(policy={"CREDITS_PER_DAY": 1})
        self.assertNothingShown(policy={"CREDITS_PER_DAY": 4})

    def test_as_configured_with_few_requests(self):
        self.assertNothingShown(policy={"REQUESTS_PER_SECOND": 2})
        self.assertNothingShown(policy={"MAX_CONCURRENT_REQUESTS": 1})

    def test_as_configured_with_failures_of_the_provider(self):
        self.assertNothingShown(failure=429)
        self.assertNothingShown(failure=500)

    def test_why_the_label_is_off(self):
        """The conflict in the design. If this ever fails, read section 5 of the document again."""

        def labels(answer):
            return [row["commute"] for row in json.loads(answer) if row["worker"]["id"] != self.target.pk]

        with LABELS_ON:
            for name, scarce, state in (
                ("credits", {"policy": {"CREDITS_PER_DAY": 4}}, "withdrawn"),
                ("requests in a second", {"policy": {"REQUESTS_PER_SECOND": 3}}, "other way"),  # 2 in production
            ):
                with self.subTest(name):
                    found = self.answers(**scarce)
                    self.assertNotEqual(labels(found["too far"][0]), labels(found[state][0]))
            # One change at the last moment stops the request for everybody in it.
            self.reset()
            real = route_service._authorize

            def authorize(*args):
                commute_consent.withdraw(self.target)
                return real(*args)

            with patch.object(route_service, "_authorize", authorize):
                stopped = self.labels()
            self.assertIn("not_confirmed", [stopped[worker.pk] for worker in self.others[:24]])


class PrivateFieldsTests(Privacy):
    def both(self, **query):
        with self.api() as client:
            answers = [client.get(url, query) for url in (
                self.url(), reverse("jobs:candidates", args=[self.site.pk]))]
        self.assertEqual({answer.status_code for answer in answers}, {200})
        return [answer.content for answer in answers]

    def test_private_places_change_no_score_order_or_cutoff(self):
        empty = {"address": "", "latitude": None, "longitude": None, "preferred_travel_radius_km": None,
                 "transport_preference": "unspecified"}
        full = {"address": "Exact private home address", "latitude": Decimal("27.71"), "longitude": Decimal("85.31"),
                "preferred_travel_radius_km": 10, "transport_preference": "walk"}
        workers = [self.candidate(f"worker {n}", agrees=False, **empty) for n in range(4)]
        last = workers[-1]
        before = {limit: self.both(limit=limit) for limit in (1, 3, 4)}
        for change in ({name: value} for name, value in full.items()):
            with self.subTest(change):
                WorkerProfile.objects.filter(pk=last.pk).update(**{**empty, **change})
                self.assertEqual({limit: self.both(limit=limit) for limit in before}, before)
        WorkerProfile.objects.filter(pk=last.pk).update(**full)
        commute_consent.grant(last, commute_consent.POLICY_VERSION)
        self.assertEqual({limit: self.both(limit=limit) for limit in before}, before)

    def test_only_visible_fields_count_as_complete(self):
        worker = self.candidate("somebody", expected_wage=None)

        def shown():
            row = json.loads(self.both()[0])[0]
            return row["reliability_sub_scores"]["profile_completeness"], row["worker"]["expected_wage"]

        self.assertEqual(shown(), (50, None))
        WorkerProfile.objects.filter(pk=worker.pk).update(expected_wage=500)
        self.assertEqual(shown(), (100, "500.00"))

    def test_the_worker_still_sees_the_full_completeness(self):
        from .services import calculate_worker_reliability_score
        worker = self.candidate("somebody", expected_wage=None, address="")
        self.assertEqual(calculate_worker_reliability_score(worker)[1]["profile_completeness"], 60)
        worker.address = "Somewhere"
        self.assertEqual(calculate_worker_reliability_score(worker)[1]["profile_completeness"], 80)

    def test_both_endpoints_refuse_a_distance_in_the_same_way(self):
        self.candidate("somebody")
        with self.api() as client:
            for value in ("5", "", "abc"):
                answers = [client.get(url, {"max_distance_km": value}) for url in (
                    self.url(), reverse("jobs:candidates", args=[self.site.pk]))]
                self.assertEqual([answer.status_code for answer in answers], [400, 400])
                self.assertEqual(answers[0].json(), answers[1].json())
                self.assertIn("max_distance_km is not supported here.", answers[0].content.decode())


@LABELS_ON
class FixedPlaceTests(Privacy):
    def test_a_job_that_moves_before_the_permission(self):
        """Nothing is sent, neither for the new place nor for the old one."""

        self.candidate("near")
        moved = Decimal("27.72")
        for step in ("_claim", "_current", "employer_commutes", "_read", "_begin", "_authorize"):
            with self.subTest(step):
                self.forget()
                JobPost.objects.update(latitude=Decimal("27.7"))
                module = commute_labels if hasattr(commute_labels, step) else route_service
                real = getattr(module, step)

                def wrapper(*args, **kwargs):
                    if step != "_claim":
                        JobPost.objects.update(latitude=moved)
                    result = real(*args, **kwargs)
                    JobPost.objects.update(latitude=moved)
                    return result

                with patch.object(module, step, wrapper):
                    self.assertEqual(set(self.labels().values()), {"not_confirmed"})
                self.assertEqual(self.roads.places(), set())
                self.assertEqual(str(EmployerCommuteLabel.objects.get().latitude), "27.700")
                # The credits are free again, and the first place still works.
                self.assertFalse(RouteRequest.objects.filter(credits__gt=0).exists())
                self.assertEqual(self.labels(), {self.near_id(): "not_confirmed"})
                JobPost.objects.update(latitude=Decimal("27.7"))
                self.assertEqual(self.labels(), {self.near_id(): "workable"})
                self.assertEqual(self.roads.places(), {FIRST})

    def near_id(self):
        return WorkerProfile.objects.get(user__username="near").pk

    def test_a_job_that_moves_while_the_request_is_running(self):
        self.candidate("near")
        real = route_service.find_matrix

        def find_matrix(*args, **kwargs):
            JobPost.objects.update(latitude=Decimal("27.72"))
            return real(*args, **kwargs)

        with patch.object(route_service, "find_matrix", find_matrix):
            self.assertEqual(set(self.labels().values()), {"not_confirmed"})
        self.assertEqual(self.roads.places(), {FIRST})

    def test_nothing_is_sent_without_a_fixed_place(self):
        from .commute_service import employer_commutes
        near, other = self.candidate("near"), self.candidate("other")
        place = Coordinates(27.7, 85.3)
        for rows in ({}, {near.pk: "27.7"}, {near.pk: "27.7", other.pk: "27.72"}):
            self.forget()
            for worker_id, latitude in rows.items():
                EmployerCommuteLabel.objects.create(
                    employer=self.company, worker_id=worker_id, latitude=Decimal(latitude), longitude=Decimal("85.3"))
            answers = employer_commutes(
                self.boss, self.site.pk, [near.pk, other.pk], transport=self.roads.transport, workplace=place)
            self.assertEqual([answer.distance_metres for answer in answers], [None, None])
            self.assertEqual(self.roads.requests, [])


class AttackTests(Privacy):
    """One employer moves and copies jobs over many places. What do they learn about homes?"""

    PLACES = 110

    def spiral(self):
        """The first place, and then others up to 11 km around it."""

        for step in range(self.PLACES):
            angle, reach = step * 2.4, 0.001 * step
            yield Decimal(f"{27.7 + reach * math.sin(angle):.6f}"), Decimal(f"{85.3 + reach * math.cos(angle):.6f}")

    def whole_valley(self):
        """A worker in each cell of 0.01 degrees: 27.60 to 27.80 north and 85.20 to 85.52 east."""

        homes = [(27.6 + row / 100, 85.2 + column / 100) for row in range(21) for column in range(33)]
        users = User.objects.bulk_create(
            User(username=f"home{n}", phone_number=f"97{n:08d}", role=User.Role.WORKER) for n in range(len(homes)))
        workers = WorkerProfile.objects.bulk_create(
            WorkerProfile(user=user, latitude=Decimal(f"{home[0]:.2f}"), longitude=Decimal(f"{home[1]:.2f}"),
                          transport_preference="walk", preferred_travel_radius_km=10)
            for user, home in zip(users, homes))
        CommuteConsent.objects.bulk_create(
            CommuteConsent(worker=worker, policy_version=commute_consent.POLICY_VERSION) for worker in workers)
        return {worker.pk: Coordinates(*home) for worker, home in zip(workers, homes)}, workers

    def attack_the_valley(self):
        """``{everything seen of a worker: the workers}``, for the labels of all 693 cells."""

        homes, workers = self.whole_valley()
        copy = self.job(*shared.PLACE)
        seen = {pk: [] for pk in homes}
        for step, (latitude, longitude) in enumerate(self.spiral()):
            JobPost.objects.filter(pk=(self.site.pk, copy.pk)[step % 2]).update(latitude=latitude, longitude=longitude)
            job = JobPost.objects.select_related("employer__user").get(pk=(self.site.pk, copy.pk)[step % 2])
            # 25 workers for each list. Later, every list is asked about once more in turn.
            starts = range(0, len(workers), 25) if step == 0 else [25 * (step % 28)]
            for start in starts:
                find_labels(job, workers[start:start + 25], transport=self.roads.transport)
            if step % 10 == 5:
                CachedRoute.objects.all().delete()
            for pk, workable in find_labels(job, workers, transport=self.roads.transport).items():
                seen[pk].append(workable)
        groups = {}
        for pk, answers in seen.items():
            groups.setdefault(tuple(answers), set()).add(pk)
        return homes, groups

    def test_the_whole_valley(self):
        homes, groups = self.attack_the_valley()
        self.assertEqual((len(homes), len(groups), self.roads.requests), (693, 1, []))

    @LABELS_ON
    def test_the_whole_valley_with_labels(self):
        homes, groups = self.attack_the_valley()
        self.assertEqual((len(groups), self.roads.places()), (2, {FIRST}))
        workable = next(group for answers, group in groups.items() if any(answers))
        road = {pk: 1.4 * _metres_between(home, Coordinates(27.7, 85.3)) / 1000 for pk, home in homes.items()}
        self.assertEqual(workable, {pk for pk in homes if road[pk] <= 10})
        self.assertLess({pk for pk in homes if road[pk] <= 5}, workable)

    def attack_the_api(self):
        """The same with whole answers, for homes in all directions."""

        homes = {}
        for latitude, longitude in ((27.6, 85.2), (27.7, 85.3), (27.72, 85.33), (27.74, 85.36), (27.8, 85.52)):
            homes[self.candidate(f"home {latitude}", (f"{latitude}", f"{longitude}")).pk] = latitude
        seen = {pk: [] for pk in homes}
        jobs = [self.site, self.job(*shared.PLACE)]
        with self.api() as client:
            for step, (latitude, longitude) in enumerate(self.spiral()):
                if step % 20 == 19:  # deleted and created again
                    jobs[0].delete()
                    jobs[0] = self.job(*shared.PLACE)
                job = jobs[step % 2]
                self.assertEqual(client.patch(reverse("jobs:detail", args=[job.pk]), {
                    "latitude": str(latitude), "longitude": str(longitude)}, format="json").status_code, 200)
                rows = client.get(self.url(job), {"limit": 50 - step % 3}).json()
                self.assertEqual([row["worker"]["id"] for row in rows], list(homes))
                for row in rows:
                    pk = row["worker"].pop("id")
                    del row["worker"]["username"], row["worker"]["display_name"]
                    seen[pk].append(json.dumps(row, sort_keys=True))
        return len(set(map(tuple, seen.values())))

    def test_the_api(self):
        self.assertEqual((self.attack_the_api(), self.roads.requests), (1, []))

    @LABELS_ON
    def test_the_api_with_labels(self):
        self.assertEqual((self.attack_the_api(), self.roads.places()), (2, {FIRST}))


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True,
                   EMPLOYER_COMMUTE_LABELS=True)
class ConcurrentPlaceTests(shared.Employers, TransactionTestCase):
    run_together = base.ConcurrentCommuteTests.run_together

    def setUp(self):
        self.context = base.multiprocessing.get_context("fork")
        self.make()

    def test_a_job_that_moves_all_the_time(self):
        """What the provider receives for a worker is always their one fixed place."""

        workers = [self.candidate(f"worker {n}", (f"27.7{n}0000", "85.310000")) for n in range(4)]

        real = commute_labels.employer_commutes

        def late(*args, **kwargs):
            time.sleep(0.02)  # the job may move between the choice of the place and the lookup
            return real(*args, **kwargs)

        def work(n):
            if n == 0:
                for step in range(150):
                    JobPost.objects.filter(pk=self.site.pk).update(latitude=Decimal(("27.72", "27.7")[step % 2]))
                    time.sleep(0.02)
            with patch.object(commute_labels, "employer_commutes", late):
                for _ in range(12 if n else 0):
                    # Asked again each time, but the places stay fixed.
                    CachedRoute.objects.all().delete()
                    EmployerCommuteLabel.objects.update(worker_state="")
                    self.ask()
            return [(tuple(source["location"]), tuple(target["location"])) for body in self.roads.requests
                    for source in body["sources"] for target in body["targets"]]

        sent = {pair for pairs in self.run_together(5, work) for pair in pairs}
        rows = {row.worker_id: row.place for row in EmployerCommuteLabel.objects.all()}
        fixed = {((85.31, float(worker.latitude)), (rows[worker.pk].longitude, rows[worker.pk].latitude))
                 for worker in workers}
        self.assertTrue(sent)
        self.assertLessEqual(sent, fixed)
