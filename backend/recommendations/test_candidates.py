"""What an employer sees of workers, and what they cannot find out. Everything is made up."""

import json
import math
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from functools import partial
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from profiles.test_commute_consent import make_user
from taxonomy.models import SkillTag

from . import commute_labels, route_service, services
from . import test_commute_service as base
from .candidates import recommend_candidates
from .geoapify_routing import Coordinates, _metres_between
from .models import CachedRoute, CommuteUse, EmployerCommuteLabel, RouteRequest
from .test_route_service import POLICY, ROUTING

PLACE = "27.700000", "85.300000"
# Everything that an employer may receive. A new field must be added here on purpose.
FIELDS = {
    "worker", "non_commute_compatibility", "commute", "skill", "experience_score", "wage_compatibility_score",
    "reliability_verification_score", "reliability_sub_scores", "employer_side_suitability",
    "worker_side_suitability", "reciprocal_preference_score", "reasons", "warnings", "reason_codes", "warning_codes",
}
WORKER_FIELDS = {"id", "username", "display_name", "experience_years", "is_available", "expected_wage", "skills"}
RELIABILITY_FIELDS = {
    "contact_verified", "profile_completeness", "base_reliability_score", "average_rating", "rating_count",
    "rating_score", "rating_history_weight", "completed_job_count", "completed_job_bonus",
}
CODES = {
    "match_required_skills", "match_missing_required_skills", "match_preferred_skills", "match_experience_met",
    "match_experience_short", "match_worker_available", "match_wage_met", "match_wage_below",
    "match_worker_contact_verified", "match_worker_completed_jobs", "match_worker_rating",
}


class Roads:
    """Roads are 1.4 times the straight line, unless ``answer`` says something else."""

    def __init__(self):
        self.requests, self.answer, self.snap, self.failure = [], None, 0, None
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        if self.failure:
            return self.failure
        homes, places = ([Coordinates(*reversed(item["location"])) for item in body[side]]
                         for side in ("sources", "targets"))

        def used(place):
            if self.snap is None:
                return {}
            return {"location": [place.longitude, place.latitude + self.snap / 111194.93]}

        def cell(row, column):
            metres = 1.4 * _metres_between(homes[row], places[column]) if self.answer is None else self.answer()
            return {"source_index": row, "target_index": column, "distance": metres,
                    "time": None if metres is None else metres / 5 + 1}

        return httpx.Response(200, json={
            "sources": list(map(used, homes)), "targets": list(map(used, places)),
            "sources_to_targets": [[cell(row, column) for column in range(len(places))] for row in range(len(homes))],
        })

    def places(self):
        return {tuple(item["location"]) for body in self.requests for item in body["targets"]}


class Employers(base.Fixture):
    def make(self):
        super().make()
        JobPost.objects.all().delete()
        WorkerProfile.objects.all().delete()
        self.roads = Roads()
        self.skill = SkillTag.objects.create(subcategory=self.kind["subcategory"], name="Synthetic skill")
        self.site = self.job(*PLACE)

    def candidate(self, name, home=("27.710000", "85.310000"), mode="walk", agrees=True, **values):
        worker = self.person(name, tuple(map(Decimal, home)) if home else (None, None), mode, agrees)
        worker.skills.add(self.skill)
        WorkerProfile.objects.filter(pk=worker.pk).update(**{"preferred_travel_radius_km": 10, **values})
        worker.refresh_from_db()
        return worker

    def ask(self, job=None, limit=50):
        job = JobPost.objects.select_related("employer__user").get(pk=(job or self.site).pk)
        return recommend_candidates(job, limit, transport=self.roads.transport)

    def labels(self, job=None):
        return {candidate.match.worker.pk: candidate.commute for candidate in self.ask(job)}

    def label(self, worker, job=None):
        return self.labels(job)[worker.pk]

    @contextmanager
    def api(self):
        """The API as the employer uses it, with the fake provider."""

        client = APIClient()
        client.force_authenticate(self.boss)
        with patch("recommendations.views.recommend_candidates",
                   partial(recommend_candidates, transport=self.roads.transport)):
            yield client

    def url(self, job=None):
        return reverse("recommendations:job_worker_recommendations", args=[(job or self.site).pk])


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class CandidateTests(Employers, TestCase):
    def setUp(self):
        clock = patch.object(route_service, "_now", lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
        clock.start()
        self.addCleanup(clock.stop)
        self.make()

    # The label

    def test_label(self):
        near, far = self.candidate("near"), self.candidate("far", ("27.800000", "85.400000"))
        self.assertEqual(self.labels(), {near.pk: "workable", far.pk: "not_confirmed"})
        self.assertEqual(len(self.roads.requests), 1)
        self.labels()
        self.assertEqual(len(self.roads.requests), 1)
        # Homes are sent rounded to about 1 km.
        self.assertEqual({tuple(item["location"]) for item in self.roads.requests[0]["sources"]},
                         {(85.31, 27.71), (85.4, 27.8)})

    def test_limits(self):
        for name, metres, radius, expected in (
            ("edge", 10000, 10, "workable"), ("over", 10001, 10, "not_confirmed"), ("no radius", 20000, None, "workable"),
            ("no radius, over", 20001, None, "not_confirmed"), ("smallest", 100, 5, "workable"),
            ("small", 100, 4, "not_confirmed"),
        ):
            with self.subTest(name):
                WorkerProfile.objects.all().delete()
                CachedRoute.objects.all().delete()
                self.roads.answer = lambda: metres
                self.assertEqual(self.label(self.candidate(name, preferred_travel_radius_km=radius)), expected)

    def test_all_reasons_for_no_look_the_same(self):
        """Byte for byte, and the worker is always listed."""

        worker = self.candidate("somebody")
        original = {field: getattr(worker, field) for field in (
            "latitude", "longitude", "transport_preference", "preferred_travel_radius_km")}

        def edit(**values):
            return lambda: WorkerProfile.objects.filter(pk=worker.pk).update(**values)

        def roads(**values):
            return lambda: [setattr(self.roads, name, value) for name, value in values.items()]

        answers = {}
        for name, change in {
            "workable": lambda: None,
            "far": edit(latitude=Decimal("27.9")),
            "very far": edit(latitude=Decimal("29.3")),
            "withdrawn": lambda: commute_consent.withdraw(worker),
            "never asked": lambda: CommuteConsent.objects.all().delete(),
            "transit": edit(transport_preference="transit"),
            "unspecified": edit(transport_preference="unspecified"),
            "no place": edit(latitude=None, longitude=None),
            "small radius": edit(preferred_travel_radius_km=2),
            "no route": roads(answer=lambda: None),
            "imprecise": roads(snap=300),
            "no snapping": roads(snap=None),
            "failure": roads(failure=httpx.Response(500)),
            "quota": roads(failure=httpx.Response(429)),
            "another place first": lambda: self.ask(self.job("27.750000", "85.300000")),
        }.items():
            WorkerProfile.objects.filter(pk=worker.pk).update(**original)
            commute_consent.grant(worker, commute_consent.POLICY_VERSION)
            EmployerCommuteLabel.objects.all().delete()
            CachedRoute.objects.all().delete()
            roads(answer=None, snap=0, failure=None)()
            change()
            with self.api() as client:
                answers[name] = client.get(self.url()).content
        expected = answers.pop("workable")
        self.assertIn(b'"commute":"workable"', expected)
        self.assertEqual(set(answers.values()), {expected.replace(b'"workable"', b'"not_confirmed"')})

    def test_switched_off(self):
        worker = self.candidate("near")
        self.label(worker)
        for change in ({"ROAD_MATCHING_ENABLED": False}, {"GEOAPIFY_ROUTING": {**ROUTING, "ENABLED": False}}):
            EmployerCommuteLabel.objects.all().delete()
            with self.settings(**change):
                self.assertEqual(self.label(worker), "not_confirmed")
            self.assertFalse(EmployerCommuteLabel.objects.exists())  # no place is used up
        self.assertEqual(len(self.roads.requests), 1)

    # Order and membership

    def test_the_commute_changes_neither_order_nor_membership(self):
        better = self.candidate("better, far", ("27.900000", "85.300000"), experience_years=5)
        same = [self.candidate(f"same {n}", home) for n, home in enumerate(
            (("27.900000", "85.300000"), PLACE, None, ("28.209600", "83.985600")))]
        self.candidate("inactive")
        JobPost.objects.update(required_experience_years=5)
        User.objects.filter(username="inactive").update(is_active=False)
        order = [better.pk, *(worker.pk for worker in same)]
        for metres in (100, 9000, 90000, None):
            for limit in (1, 3, 50):
                EmployerCommuteLabel.objects.all().delete()
                CachedRoute.objects.all().delete()
                self.roads.answer = lambda: metres
                self.assertEqual([c.match.worker.pk for c in self.ask(limit=limit)], order[:limit])
        with self.api() as client:
            listed = client.get(reverse("jobs:candidates", args=[self.site.pk])).data
            refused = client.get(reverse("jobs:candidates", args=[self.site.pk]), {"max_distance_km": 5})
        self.assertEqual([worker["id"] for worker in listed], sorted(order))
        self.assertEqual((refused.status_code, "max_distance_km is not supported here." in refused.content.decode()), (400, True))

    def test_recommendations_at_several_sites(self):
        """Another site gets the same workers and scores, only without a confirmed commute."""

        workers = [self.candidate(f"worker {n}", experience_years=n) for n in range(3)]
        JobPost.objects.update(required_experience_years=2)
        other = self.job("27.650000", "85.350000", required_experience_years=2)
        first, second = self.ask(), self.ask(other)
        for one, two in zip(first, second, strict=True):
            self.assertEqual((one.match.worker.pk, one.non_commute_compatibility, one.reciprocal_preference_score),
                             (two.match.worker.pk, two.non_commute_compatibility, two.reciprocal_preference_score))
        self.assertEqual([c.match.worker.pk for c in first], [worker.pk for worker in reversed(workers)])
        self.assertEqual({c.commute for c in first}, {"workable"})
        self.assertEqual({c.commute for c in second}, {"not_confirmed"})

    def test_fields(self):
        self.candidate("near")
        with self.api() as client:
            response = client.get(self.url())
            row = response.json()[0]
        self.assertEqual((set(row), set(row["worker"]), set(row["reliability_sub_scores"])),
                         (FIELDS, WORKER_FIELDS, RELIABILITY_FIELDS))
        self.assertLessEqual({code["code"] for code in row["reason_codes"] + row["warning_codes"]}, CODES)
        text = response.content.decode()
        for word in ("distance", "duration", "radius", "final_score", "latitude", "consent", "27.7", "85.3", "address"):
            self.assertNotIn(word, text)

    def test_inspection_command(self):
        self.candidate("near")
        output = StringIO()
        call_command("show_job_recommendations", self.site.pk, stdout=output)
        self.assertIn("Without commute", output.getvalue())
        self.assertNotIn("Distance", output.getvalue())
        self.assertEqual(self.roads.requests, [])

    # Who is asked for

    def test_nothing_is_sent_for_others(self):
        self.candidate("no consent", agrees=False)
        self.candidate("transit", mode="transit")
        busy, gone = self.candidate("busy"), self.candidate("gone")
        WorkerProfile.objects.filter(pk=busy.pk).update(is_available=False)
        User.objects.filter(pk=gone.user_id).update(is_active=False)
        self.person("unskilled")
        self.assertEqual(len(self.ask()), 2)
        self.assertEqual((self.roads.requests, EmployerCommuteLabel.objects.count()), ([], 0))

        self.candidate("fine")
        with self.api() as client:
            client.force_authenticate(make_user("another", User.Role.EMPLOYER))
            self.assertEqual(client.get(self.url()).status_code, 403)
        for model, change in ((JobPost, {"status": "CLOSED"}), (EmployerProfile, {"verification_status": "PENDING"})):
            old = model.objects.values_list(*change).get()
            model.objects.update(**change)
            self.ask()
            model.objects.update(**dict(zip(change, old)))
        self.assertEqual((self.roads.requests, EmployerCommuteLabel.objects.count()), ([], 0))

    def test_employer_no_longer_verified_before_the_permission(self):
        self.candidate("near")
        real = route_service._authorize

        def authorize(*args):
            EmployerProfile.objects.update(verification_status="REJECTED")
            return real(*args)

        with patch.object(route_service, "_authorize", authorize):
            self.assertEqual(set(self.labels().values()), {"not_confirmed"})
        self.assertEqual(self.roads.requests, [])

    def test_at_most_25_new_labels(self):
        for number in range(28):
            self.candidate(f"worker {number}")
        self.assertEqual(list(self.labels().values()).count("workable"), 25)
        self.assertEqual(list(self.labels().values()).count("workable"), 28)

    # One place

    def test_nothing_gives_a_second_place(self):
        worker = self.candidate("near")
        self.assertEqual(self.label(worker), "workable")
        first = self.roads.places()

        def move(**values):
            with self.api() as client:
                self.assertEqual(client.patch(
                    reverse("jobs:detail", args=[self.site.pk]), values, format="json").status_code, 200)

        def again():
            commute_consent.withdraw(worker)
            commute_consent.grant(worker, commute_consent.POLICY_VERSION)

        def recreate():
            with self.api() as client:
                self.assertEqual(client.delete(reverse("jobs:detail", args=[self.site.pk])).status_code, 204)
            self.site = self.job("27.730000", "85.330000")

        def new_home():
            worker.refresh_from_db()
            worker.latitude, worker.transport_preference = Decimal("27.72"), "drive"
            worker.save()

        for name, change in {
            "moved": lambda: move(latitude="27.750000"), "cache": lambda: CachedRoute.objects.all().delete(),
            "uses": lambda: CommuteUse.objects.all().delete(), "ledger": lambda: RouteRequest.objects.all().delete(),
            "deleted and created": recreate, "permission": again, "home": new_home,
        }.items():
            with self.subTest(name):
                change()
                for limit in (1, 50):
                    self.assertEqual([c.commute for c in self.ask(limit=limit)], ["not_confirmed"])
                self.assertEqual((self.roads.places(), len(self.roads.requests)), (first, 1))
        # Back at the first place, the same question may be answered for the new home.
        self.assertEqual(self.label(worker, self.job(*PLACE)), "workable")
        self.assertEqual((self.roads.places(), len(self.roads.requests)), (first, 2))
        self.assertEqual(EmployerCommuteLabel.objects.count(), 1)

    def test_a_failure_does_not_free_the_place(self):
        worker = self.candidate("near")
        self.roads.failure = httpx.Response(503)
        self.assertEqual(self.label(worker), "not_confirmed")
        self.roads.failure = None
        self.assertEqual(self.label(worker, self.job("27.750000", "85.300000")), "not_confirmed")
        self.assertEqual(len(self.roads.requests), 1)
        self.assertEqual(self.label(worker), "workable")

    def test_a_job_that_moves_during_the_lookup(self):
        worker = self.candidate("near")
        real = commute_labels.employer_commutes

        def lookup(*args, **kwargs):
            JobPost.objects.filter(pk=self.site.pk).update(latitude=Decimal("27.72"))
            return real(*args, **kwargs)

        with patch.object(commute_labels, "employer_commutes", lookup):
            self.assertEqual(self.label(worker), "not_confirmed")
        row = EmployerCommuteLabel.objects.get()
        self.assertEqual((row.worker_state, row.workable, row.latitude), ("", False, Decimal("27.7")))

    # Changes of the worker

    def test_every_change_ends_the_label_at_once(self):
        worker = self.candidate("near")
        for name, change in {
            "withdrawal": lambda: commute_consent.withdraw(worker),
            "home": lambda: WorkerProfile.objects.update(latitude=Decimal("27.710001")),
            "way": lambda: WorkerProfile.objects.update(transport_preference="drive"),
            "radius": lambda: WorkerProfile.objects.update(preferred_travel_radius_km=9),
        }.items():
            for moment in ("before", "during", "after"):
                with self.subTest(name, moment=moment):
                    WorkerProfile.objects.update(
                        latitude=Decimal("27.71"), transport_preference="walk", preferred_travel_radius_km=10)
                    commute_consent.grant(worker, commute_consent.POLICY_VERSION)
                    EmployerCommuteLabel.objects.all().delete()
                    CachedRoute.objects.all().delete()
                    if moment == "before":
                        self.assertEqual(self.label(worker), "workable")
                        change()
                        # Nothing new can be asked for, so only the stored answer could show.
                        with self.settings(GEOAPIFY_ROUTING={**ROUTING, "ENABLED": False}):
                            self.assertEqual(self.label(worker), "not_confirmed")
                        continue
                    real = commute_labels.employer_commutes

                    def lookup(*args, **kwargs):
                        if moment == "during":
                            with patch.object(route_service, "find_matrix", self.changing(change)):
                                return real(*args, **kwargs)
                        result = real(*args, **kwargs)
                        change()
                        return result

                    with patch.object(commute_labels, "employer_commutes", lookup):
                        self.assertEqual(self.label(worker), "not_confirmed")

    def changing(self, change):
        real = route_service.find_matrix

        def find_matrix(*args, **kwargs):
            change()
            return real(*args, **kwargs)

        return find_matrix

    def test_deleting_the_worker_or_the_employer(self):
        worker = self.candidate("near")
        self.label(worker)
        worker.delete()
        self.assertFalse(EmployerCommuteLabel.objects.exists())
        self.label(self.candidate("next"))
        self.company.delete()
        self.assertFalse(EmployerCommuteLabel.objects.exists())

    # Finding a home

    def test_today_s_distances_find_a_home(self):
        """The control: the attack works on the results that employers received before."""

        worker = self.candidate("victim", ("27.683210", "85.347650"))
        places = [("27.700000", "85.300000"), ("27.650000", "85.330000"), ("27.700000", "85.380000")]
        measured = []
        for place in places:
            result = services.evaluate_match(worker, self.job(*place), direction="job_to_worker")
            measured.append((tuple(map(float, place)), result.distance_km))
        found = self.locate(measured)
        self.assertLess(_metres_between(found, Coordinates(27.68321, 85.34765)), 100)

    def locate(self, measured):
        centre, step = (27.69, 85.34), 0.01
        while step > 0.00001:
            centre = min(
                ((centre[0] + row * step, centre[1] + column * step) for row in range(-6, 7) for column in range(-6, 7)),
                key=lambda point: sum(
                    (_metres_between(Coordinates(*point), Coordinates(*place)) / 1000 - km) ** 2 for place, km in measured))
            step /= 2
        return Coordinates(*centre)

    def test_moving_a_job_around_finds_nothing(self):
        """Homes on a grid, one employer, 40 places. All that is seen must be one yes or no."""

        homes = {}
        for row in range(5):
            for column in range(5):
                home = f"{27.62 + row * 0.04:.6f}", f"{85.22 + column * 0.04:.6f}"
                homes[self.candidate(f"home {row}{column}", home).pk] = Coordinates(*map(float, home))
        seen = {pk: [] for pk in homes}
        copy = self.job("27.700000", "85.300000")
        with self.api() as client:
            for step in range(40):
                angle, reach = step * 2.4, 0.002 * step  # a spiral from the first place outwards
                latitude, longitude = 27.7 + reach * math.sin(angle), 85.3 + reach * math.cos(angle)
                job = self.site if step % 2 else copy
                self.assertEqual(client.patch(reverse("jobs:detail", args=[job.pk]), {
                    "latitude": f"{latitude:.6f}", "longitude": f"{longitude:.6f}"}, format="json").status_code, 200)
                if step % 5 == 0:
                    CachedRoute.objects.all().delete()
                response = client.get(self.url(job), {"limit": 50 if step % 3 else 25})
                for rank, row in enumerate(response.json()):
                    pk = row["worker"].pop("id")
                    del row["worker"]["username"], row["worker"]["display_name"]
                    self.assertEqual(rank, list(homes).index(pk))
                    seen[pk].append(json.dumps(row, sort_keys=True))
        groups = {}
        for pk, transcript in seen.items():
            groups.setdefault(tuple(transcript), set()).add(pk)
        self.assertEqual(len(groups), 2)
        self.assertEqual(self.roads.places(), {(85.3, 27.7)})
        workable = next(group for transcript, group in groups.items() if '"workable"' in transcript[0])
        first = Coordinates(27.7, 85.3)
        road = {pk: 1.4 * _metres_between(home, first) / 1000 for pk, home in homes.items()}
        self.assertEqual(workable, {pk for pk in homes if road[pk] <= 10})
        self.assertLess({pk for pk in homes if road[pk] <= 5}, workable)


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class ConcurrentLabelTests(Employers, TransactionTestCase):
    """Real processes and transactions."""

    run_together = base.ConcurrentCommuteTests.run_together
    process = base.ConcurrentCommuteTests.process

    def setUp(self):
        self.context = base.multiprocessing.get_context("fork")
        self.make()

    def test_simultaneous_first_requests_use_one_place(self):
        for trial in range(4):
            EmployerCommuteLabel.objects.all().delete()
            CachedRoute.objects.all().delete()
            workers = [self.candidate(f"worker {trial}{n}") for n in range(3)]
            jobs = [self.job(f"27.7{n}0000", "85.300000") for n in range(6)]

            def work(n):
                labels = self.labels(jobs[n])
                return [labels[worker.pk] for worker in workers], sorted(self.roads.places())

            answers = self.run_together(6, work)
            rows = EmployerCommuteLabel.objects.filter(worker__in=workers)
            self.assertEqual(rows.count(), 3)
            asked = {place for _, places in answers for place in places}
            self.assertLessEqual(asked, {(float(row.longitude), float(row.latitude)) for row in rows})
            # However it went, each worker has at most one job with a confirmed commute.
            for position in range(3):
                self.assertLessEqual([labels[position] for labels, _ in answers].count("workable"), 1)

    def test_requests_and_changes_never_wait_in_a_circle(self):
        workers = [self.candidate(f"worker {n}") for n in range(4)]
        other = self.job("27.720000", "85.300000")

        def work(n):
            for step in range(6):
                if n < 3:
                    # In this process: a deadlock or a timeout would only be logged.
                    with self.assertNoLogs("recommendations.commute_labels", "WARNING"):
                        self.ask(self.site if n else other)
                else:
                    worker = WorkerProfile.objects.get(pk=workers[(n + step) % 4].pk)
                    worker.latitude += Decimal("0.001")
                    worker.save()
                    commute_consent.withdraw(worker)
                    commute_consent.grant(worker, commute_consent.POLICY_VERSION)
            return True

        self.assertEqual(self.run_together(6, work), [True] * 6)
        self.assertEqual(EmployerCommuteLabel.objects.count(), 4)

    def test_deletion_during_lookups(self):
        workers = [self.candidate(f"worker {n}") for n in range(6)]

        def work(n):
            if n < 3:
                return [len(self.ask()) for _ in range(5)] and "asked"
            for worker in workers[(n - 3) * 2:(n - 3) * 2 + 2]:
                WorkerProfile.objects.get(pk=worker.pk).delete()
            return "deleted"

        self.assertEqual(self.run_together(6, work), ["asked"] * 3 + ["deleted"] * 3)
        self.assertEqual((WorkerProfile.objects.count(), EmployerCommuteLabel.objects.count()), (0, 0))

    def test_withdrawals_never_leave_a_workable_label(self):
        worker = self.candidate("near")

        def work(n):
            if n == 0:
                commute_consent.withdraw(worker)
            else:
                for _ in range(4):
                    self.ask()

        self.run_together(5, work)
        self.assertEqual(self.label(worker), "not_confirmed")
