"""What an employer cannot find out about one worker, also not from the others.

Regression tests of the review of Phase 3E.3. Everything is made up.
"""

import json
import math
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

import httpx
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from applications import commute_confirmations
from applications.models import CommuteConfirmation
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, WorkerProfile

from . import route_service
from . import test_candidates as shared
from .geoapify_routing import Coordinates
from .models import CachedRoute, CommuteUse, RouteRequest
from .ranking import recommend_jobs
from .test_route_service import POLICY, ROUTING


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class Privacy(shared.Employers, TestCase):
    def setUp(self):
        clock = patch.object(route_service, "_now", lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
        clock.start()
        self.addCleanup(clock.stop)
        self.make()


class OtherWorkersTests(Privacy):
    """The private data and the routing of one worker, and what is shown of all the others.

    The review found that automatic labels of others changed with the target, because all
    lookups shared credits, rates, matrices and stored routes. The same cases are here.
    """

    def make(self):
        super().make()
        self.target = self.candidate("target", ("27.900000", "85.300000"))
        modes = ["walk", "drive", "bicycle"]
        self.others = [self.candidate(f"worker {n}", mode=modes[n % 3]) for n in range(9)]
        for worker in self.others[::2]:
            self.confirm(worker)

    def states(self):
        def edit(**values):
            return lambda: WorkerProfile.objects.filter(pk=self.target.pk).update(**values)

        return {
            "too far": lambda: None, "withdrawn": lambda: commute_consent.withdraw(self.target),
            "never agreed": lambda: CommuteConsent.objects.filter(worker=self.target).delete(),
            "other way": edit(transport_preference="motorcycle"), "transit": edit(transport_preference="transit"),
            "no place": edit(latitude=None, longitude=None), "very far": edit(latitude=Decimal("29.3")),
            "near": edit(latitude=Decimal("27.71")), "small radius": edit(preferred_travel_radius_km=2),
            "address": edit(address="Exact private home address"),
        }

    def assertAlwaysTheSame(self, failure=None, **policy):
        """Whole answers, after the target and others have used routing for themselves."""

        found, sent = set(), set()
        with self.settings(ROUTE_SERVICE={**POLICY, **policy}):
            for change in self.states().values():
                for model in (CachedRoute, CommuteUse, RouteRequest):
                    model.objects.all().delete()
                self.roads.requests.clear()
                self.roads.failure = failure and httpx.Response(failure)
                WorkerProfile.objects.filter(pk=self.target.pk).update(
                    latitude=Decimal("27.9"), longitude=Decimal("85.3"), transport_preference="walk",
                    preferred_travel_radius_km=None, address="")
                commute_consent.grant(self.target, commute_consent.POLICY_VERSION)
                change()
                for worker in (self.target, self.others[0]):
                    recommend_jobs(worker, 5, transport=self.roads.transport)
                sent.add(len(self.roads.requests))
                with self.api() as client:
                    found.update((limit, client.get(self.url(), {"limit": limit}).content) for limit in (3, 50))
        self.assertEqual(len(found), 2)  # one for each limit
        rows = json.loads(dict(found)[50])
        self.assertEqual([row["commute"] for row in rows],
                         ["not_confirmed"] + (["confirmed", "not_confirmed"] * 5)[:9])
        return sent

    def test_whatever_the_target_does(self):
        # The control: routing itself did depend on the target.
        self.assertGreater(len(self.assertAlwaysTheSame()), 1)

    def test_with_few_credits(self):
        for credits in (1, 4):
            self.assertAlwaysTheSame(CREDITS_PER_DAY=credits)

    def test_with_few_requests(self):
        self.assertAlwaysTheSame(REQUESTS_PER_SECOND=2)
        self.assertAlwaysTheSame(MAX_CONCURRENT_REQUESTS=1)

    def test_with_failures_of_the_provider(self):
        for status in (429, 500):
            self.assertAlwaysTheSame(failure=status)

    def test_a_confirmation_changes_only_its_own_row(self):
        def answer():
            with self.api() as client:
                return client.get(self.url(), {"limit": 50}).json()

        before = answer()
        self.confirm(self.target)
        after = answer()
        self.assertEqual(after[0].pop("commute"), "confirmed")
        self.assertEqual(before[0].pop("commute"), "not_confirmed")
        self.assertEqual(after, before)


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

    def test_the_whole_valley(self):
        """What is seen of 693 homes at 110 places depends on nothing but who has confirmed, and where."""

        homes, workers = self.whole_valley()
        willing = {worker.pk for worker in workers[::3]}
        place = {"address": "x", "latitude": Decimal(shared.PLACE[0]), "longitude": Decimal(shared.PLACE[1])}
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        CommuteConfirmation.objects.bulk_create(CommuteConfirmation(
            worker_id=pk, job=self.site, employer=self.company, confirmed_at=now, **place) for pk in willing)
        copy = self.job(*shared.PLACE)
        seen = {pk: [] for pk in homes}
        for step, (latitude, longitude) in enumerate([*self.spiral(), tuple(map(Decimal, shared.PLACE))]):
            job = JobPost.objects.get(pk=(self.site.pk, copy.pk)[step % 2 if step < self.PLACES else 0])
            job.latitude, job.longitude = latitude, longitude
            job.save()
            with self.no_routing():
                confirmed = commute_confirmations.confirmed_workers(job, list(homes), self.boss)
            for pk, answers in seen.items():
                answers.append(pk in confirmed)
        groups = {}
        for pk, answers in seen.items():
            groups.setdefault(tuple(answers), set()).add(pk)
        # Only at the first place, and not when the job is back there.
        first = (True,) + (False,) * self.PLACES
        self.assertEqual((len(homes), set(groups), groups[first]), (693, {first, (False,) * (self.PLACES + 1)}, willing))

    def attack_the_api(self):
        """The same with whole answers, for homes in all directions."""

        homes = {}
        for latitude, longitude in ((27.6, 85.2), (27.7, 85.3), (27.72, 85.33), (27.74, 85.36), (27.8, 85.52)):
            homes[self.candidate(f"home {latitude}", (f"{latitude}", f"{longitude}")).pk] = latitude
        for pk in list(homes)[1:3]:
            self.confirm(WorkerProfile.objects.get(pk=pk))
        seen = {pk: [] for pk in homes}
        jobs = [self.site, self.job(*shared.PLACE)]
        client = APIClient()
        client.force_authenticate(self.boss)
        for step, (latitude, longitude) in enumerate(self.spiral()):
            if step % 20 == 19:  # deleted and created again
                jobs[0].delete()
                jobs[0] = self.job(*shared.PLACE)
            job = jobs[step % 2]
            self.assertEqual(client.patch(reverse("jobs:detail", args=[job.pk]), {
                "latitude": str(latitude), "longitude": str(longitude)}, format="json").status_code, 200)
            with self.no_routing():
                rows = client.get(self.url(job), {"limit": 50 - step % 3}).json()
            self.assertEqual([row["worker"]["id"] for row in rows], list(homes))
            for row in rows:
                pk = row["worker"].pop("id")
                del row["worker"]["username"], row["worker"]["display_name"]
                seen[pk].append(json.dumps(row, sort_keys=True))
        groups = {}
        for pk, answers in seen.items():
            groups.setdefault(tuple(answers), []).append(pk)
        return list(homes), sorted(groups.values())

    def test_the_api(self):
        homes, groups = self.attack_the_api()
        self.assertEqual(groups, sorted([homes[1:3], [homes[0], *homes[3:]]]))
