"""What an employer sees of workers, and what they cannot find out. Everything is made up."""

import json
import math
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import httpx
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from applications import commute_confirmations
from applications.models import Application
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import EmployerProfile, WorkerProfile
from profiles.test_commute_consent import make_user
from taxonomy.models import SkillTag, Subcategory

from . import candidates, commute_service, geoapify_matrix, geoapify_routing, route_service, services
from . import test_commute_service as base
from .candidates import recommend_candidates
from .geoapify_routing import Coordinates, _metres_between
from .models import CommuteUse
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


class RoutingUsed(BaseException):
    """Not an ``Exception``, so that nothing can hide it."""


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

    def confirm(self, worker, job=None):
        place = JobPost.objects.values(*commute_confirmations.WORKPLACE).get(pk=(job or self.site).pk)
        commute_confirmations.confirm(worker.pk, (job or self.site).pk, place)

    def ask(self, job=None, limit=50):
        job = JobPost.objects.select_related("employer__user").get(pk=(job or self.site).pk)
        with self.no_routing():
            return recommend_candidates(job, limit, job.employer.user)

    def labels(self, job=None):
        return {candidate.match.worker.pk: candidate.commute for candidate in self.ask(job)}

    @contextmanager
    def no_routing(self):
        """Fails at any use of routing: the provider, the ledger, the cache, or one of their tables."""

        def used(*args, **kwargs):
            raise RoutingUsed

        def execute(run, sql, *args):
            if "recommendations_" in sql or "commuteconsent" in sql:
                raise RoutingUsed(sql)
            return run(sql, *args)

        with patch.object(route_service, "_gate", used), patch.object(route_service, "_look_up", used), \
                patch.object(geoapify_routing, "_exchange", used), patch.object(geoapify_matrix, "_send", used), \
                connection.execute_wrapper(execute):
            yield

    @contextmanager
    def api(self):
        """The API as the employer uses it, without any routing."""

        client = APIClient()
        client.force_authenticate(self.boss)
        with self.no_routing():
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

    def test_routing_would_be_noticed(self):
        """The control of ``no_routing``."""

        worker = self.candidate("near")
        for use in (lambda: self.commutes([self.site], worker), route_service.prune,
                    lambda: commute_consent.latest(worker)):
            with self.assertRaises(RoutingUsed), self.no_routing():
                use()

    # The one word

    def test_only_the_confirmation_for_this_job_is_shown(self):
        one, two = self.candidate("one"), self.candidate("two", ("27.900000", "85.300000"), agrees=False)
        other = self.job("27.750000", "85.300000")
        self.confirm(two)
        self.confirm(one, other)
        self.assertEqual(self.labels(), {one.pk: "not_confirmed", two.pk: "confirmed"})
        self.assertEqual(self.labels(other), {one.pk: "confirmed", two.pk: "not_confirmed"})

    def test_all_reasons_for_no_look_the_same(self):
        """Byte for byte, and the worker is always listed."""

        worker = self.candidate("somebody")

        def ended():
            self.confirm(worker)
            for latitude in ("27.720000", PLACE[0]):
                job = JobPost.objects.get(pk=self.site.pk)
                job.latitude = latitude
                job.save()

        def withdrawn():
            self.confirm(worker)
            commute_confirmations.withdraw(worker.pk, self.site.pk)

        def answer():
            with self.api() as client:
                return client.get(self.url()).content

        answers = {"never": answer()}
        for change in (withdrawn, ended, lambda: self.confirm(worker, self.job(*PLACE)),
                       lambda: commute_consent.withdraw(worker),
                       lambda: WorkerProfile.objects.update(latitude=None, longitude=None),
                       lambda: WorkerProfile.objects.update(transport_preference="transit")):
            change()
            answers[len(answers)] = answer()
        self.assertEqual(set(answers.values()), {answers["never"]})
        self.confirm(worker)
        self.assertEqual(answer(), answers["never"].replace(b'"not_confirmed"', b'"confirmed"'))

    # Order and membership

    def test_the_confirmation_changes_neither_order_nor_membership(self):
        better = self.candidate("better, far", ("27.900000", "85.300000"), experience_years=5)
        same = [self.candidate(f"same {n}", home) for n, home in enumerate(
            (("27.900000", "85.300000"), PLACE, None, ("28.209600", "83.985600")))]
        self.candidate("inactive")
        JobPost.objects.update(required_experience_years=5)
        User.objects.filter(username="inactive").update(is_active=False)
        order = [better.pk, *(worker.pk for worker in same)]
        for confirmed in ([], [same[-1]], [same[-1], same[2], better]):
            for worker in confirmed:
                self.confirm(worker)
            for limit in (1, 3, 50):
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
        for worker in workers:
            self.confirm(worker)
        first, second = self.ask(), self.ask(other)
        for one, two in zip(first, second, strict=True):
            self.assertEqual((one.match.worker.pk, one.non_commute_compatibility, one.reciprocal_preference_score),
                             (two.match.worker.pk, two.non_commute_compatibility, two.reciprocal_preference_score))
        self.assertEqual([c.match.worker.pk for c in first], [worker.pk for worker in reversed(workers)])
        self.assertEqual({c.commute for c in first}, {"confirmed"})
        self.assertEqual({c.commute for c in second}, {"not_confirmed"})

    def test_fields(self):
        self.confirm(self.candidate("near"))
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

    # Who may see it

    def test_only_the_owner_of_the_job(self):
        self.confirm(self.candidate("near"))
        rival = make_user("rival", User.Role.EMPLOYER)
        EmployerProfile.objects.create(user=rival, verification_status="VERIFIED")
        pending = make_user("pending", User.Role.EMPLOYER)
        EmployerProfile.objects.create(user=pending)
        with self.api() as client:
            for user in (rival, pending, self.worker.user):
                client.force_authenticate(user)
                answer = client.get(self.url())
                self.assertEqual(answer.status_code, 403)
                self.assertNotIn(b"confirmed", answer.content.replace(b"unconfirmed", b""))

    def test_a_job_with_a_new_employer_tells_them_nothing(self):
        """Also if the change was made directly, without a signal."""

        self.confirm(self.candidate("near"))
        rival = EmployerProfile.objects.create(
            user=make_user("rival", User.Role.EMPLOYER), verification_status="VERIFIED")
        JobPost.objects.update(employer=rival)
        self.assertEqual(set(self.labels().values()), {"not_confirmed"})

    def test_no_code_for_employers_can_route(self):
        """The old entry point is gone, and nothing that employers use imports routing."""

        self.assertFalse(hasattr(commute_service, "employer_commutes"))
        self.assertEqual(CommuteUse.Context.values, ["worker"])
        for path in ("applications/commute_confirmations.py", "applications/signals.py", "applications/serializers.py",
                     "applications/views.py", "applications/services.py", "recommendations/candidates.py"):
            code = (settings.BASE_DIR / path).read_text()
            code = "".join(line for line in code.splitlines(True) if line.lstrip().startswith(("import ", "from ")))
            for word in ("route_service", "commute_service", "geoapify", "commute_consent", "ranking"):
                self.assertNotIn(word, code)

    # The right to see them is lost after the first checks of the request

    def revocations(self):
        def give_away():
            job = JobPost.objects.get(pk=self.site.pk)
            job.employer = EmployerProfile.objects.create(
                user=make_user("rival", User.Role.EMPLOYER), verification_status="VERIFIED")
            job.save()

        user, company = User.objects.filter(pk=self.boss.pk), EmployerProfile.objects.filter(pk=self.company.pk)
        return {
            "role": lambda: user.update(role=User.Role.WORKER),
            "account": lambda: user.update(is_active=False),
            "verification": lambda: company.update(verification_status="REJECTED"),
            "owner": give_away,
        }

    def assertRevoked(self, during):
        """``during(change)`` makes the change while the request is running."""

        self.confirm(self.candidate("one"))
        self.candidate("two")
        for name, change in self.revocations().items():
            with self.subTest(name), transaction.atomic():
                made = []
                with during(lambda: made.append(change())), self.api() as client:
                    answer = client.get(self.url())
                self.assertEqual(len(made), 1)
                self.assertEqual((answer.status_code, answer.json()["localization"][0]["code"]),
                                 (403, "job_recommendations_owner_only"))
                for word in ("commute", "confirmed", "worker", "score", "one", "two"):
                    self.assertNotIn(f'"{word}"', answer.content.decode())
                transaction.set_rollback(True)
        # Nothing was changed in the end, and the same request is answered again.
        self.assertEqual(sorted(self.labels().values()), ["confirmed", "not_confirmed"])

    def test_the_right_is_lost_while_the_list_is_made(self):
        def during(change):
            real = candidates.rank_candidates

            def rank(job):
                ranked = real(job)
                change()
                return ranked

            return patch.object(candidates, "rank_candidates", rank)

        self.assertRevoked(during)

    def test_the_right_is_lost_after_the_confirmations_were_read(self):
        """Then they are thrown away."""

        def during(change):
            done = []

            def execute(run, sql, *args):
                result = run(sql, *args)
                if "applications_commuteconfirmation" in sql and not done:
                    done.append(True)
                    change()
                return result

            return connection.execute_wrapper(execute)

        self.assertRevoked(during)

    def test_nobody_confirmed_is_no_refusal(self):
        worker = self.candidate("one")
        for expected in ("not_confirmed", "confirmed"):
            with self.api() as client:
                answer = client.get(self.url())
            self.assertEqual((answer.status_code, [row["commute"] for row in answer.json()]), (200, [expected]))
            self.confirm(worker)
        JobPost.objects.update(subcategory=Subcategory.objects.create(category=self.kind["category"], name="Empty"))
        with self.api() as client:
            answer = client.get(self.url())
        self.assertEqual((answer.status_code, answer.json()), (200, []))  # nobody is listed

    def test_the_other_list_never_has_confirmations(self):
        """/api/jobs/<id>/candidates/ does not read them. It refuses whoever has lost the right."""

        self.confirm(self.candidate("one"))
        url = reverse("jobs:candidates", args=[self.site.pk])
        with self.api() as client:
            with CaptureQueriesContext(connection) as queries:
                answer = client.get(url)
            self.assertEqual((answer.status_code, len(answer.json())), (200, 1))
            self.assertNotIn("commute", answer.content.decode())
            self.assertNotIn("commuteconfirmation", str(queries.captured_queries))
        for name in ("role", "verification", "owner"):
            with self.subTest(name), transaction.atomic():
                self.revocations()[name]()
                client = APIClient()
                client.force_authenticate(User.objects.get(pk=self.boss.pk))
                self.assertEqual(client.get(url).status_code, 403)
                transaction.set_rollback(True)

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


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class EmployerApplicationTests(Employers, TestCase):
    """The confirmation in the applications of a job. Every request runs under ``no_routing``."""

    FIELDS = {"id", "job", "job_title", "worker_id", "worker_username", "worker_display_name", "status",
              "worker_note", "employer_note", "created_at", "updated_at", "has_rated", "can_rate",
              "requester_rating_direction", "commute"}

    def setUp(self):
        self.make()
        self.one, self.two = self.candidate("one"), self.candidate("two", home=None, agrees=False)
        self.application, _ = [Application.objects.create(worker=worker, job=self.site) for worker in (self.one, self.two)]

    def rows(self, job=None):
        with self.api() as client:
            response = client.get(reverse("jobs:job_applications", args=[(job or self.site).pk]))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def shown(self, job=None):
        return {row["worker_id"]: row["commute"] for row in self.rows(job)}

    def patch(self, status, **values):
        with self.api() as client:
            return client.patch(
                reverse("applications:status_update", args=[self.application.pk]), {"status": status, **values}, format="json")

    def move(self, latitude):
        job = JobPost.objects.get(pk=self.site.pk)
        job.latitude = Decimal(latitude)
        job.save()

    def test_each_applicant_has_their_own_state(self):
        self.assertEqual(self.shown(), {self.one.pk: "not_confirmed", self.two.pk: "not_confirmed"})
        self.confirm(self.two)
        other = self.job(*PLACE)
        Application.objects.create(worker=self.two, job=other)
        self.assertEqual(self.shown(), {self.one.pk: "not_confirmed", self.two.pk: "confirmed"})
        self.assertEqual(self.shown(other), {self.two.pk: "not_confirmed"})  # the same place, but another job
        self.assertEqual(self.shown(), self.labels())  # as in recommendations

    def test_fields(self):
        self.confirm(self.one)
        rows = [*self.rows(), self.patch("SHORTLISTED").json()]
        for row in rows:
            self.assertEqual(set(row), self.FIELDS)
        text = json.dumps(rows)
        for word in ("latitude", "longitude", "distance", "duration", "transport", "consent", "radius", "withdrawn",
                     "confirmed_at", "workplace", "27.71", "85.31"):
            self.assertNotIn(word, text)

    def test_all_reasons_for_no_look_the_same(self):
        never = self.rows()
        self.confirm(self.one)
        self.assertNotEqual(self.rows(), never)
        commute_confirmations.withdraw(self.one.pk, self.site.pk)
        self.assertEqual(self.rows(), never)
        self.confirm(self.one)
        self.move("27.720000")
        self.assertEqual(self.rows(), never)
        self.move(PLACE[0])  # back again
        self.assertEqual(self.rows(), never)
        commute_consent.withdraw(self.one)
        self.assertEqual(self.rows(), never)

    def test_a_closed_job_keeps_it_and_it_can_still_be_withdrawn(self):
        self.confirm(self.one)
        for status in ("CLOSED", "ACTIVE", "CLOSED"):
            job = JobPost.objects.get(pk=self.site.pk)
            job.status = status
            job.save()
            self.assertEqual(self.shown()[self.one.pk], "confirmed")
        commute_confirmations.withdraw(self.one.pk, self.site.pk)
        self.assertEqual(self.shown()[self.one.pk], "not_confirmed")

    def test_the_answer_to_a_new_status(self):
        for status, expected in (("SHORTLISTED", "not_confirmed"), ("CONTACTED", "confirmed"), ("HIRED", "confirmed"),
                                 ("COMPLETED", "not_confirmed")):
            if status == "CONTACTED":
                self.confirm(self.one)
            if status == "COMPLETED":
                self.move("27.720000")
            response = self.patch(status, employer_note="Note")
            self.assertEqual((response.status_code, response.json()["status"], response.json()["commute"]),
                             (200, status, expected))

    def test_it_decides_nothing(self):
        """The same order, answers and transitions with and without it."""

        def run():
            Application.objects.update(status="APPLIED", employer_note="", updated_at="2026-01-01T00:00Z")
            answers = [self.rows()]
            for status in ("COMPLETED", "SHORTLISTED", "HIRED", "SHORTLISTED", "COMPLETED"):
                response = self.patch(status)
                answers.append((response.status_code, {
                    name: value for name, value in response.json().items() if name not in ("updated_at", "commute")}))
            answers[0] = [{**row, "commute": None} for row in answers[0]]
            return answers

        without = run()
        self.assertEqual([answer[0] for answer in without[1:]], [400, 200, 200, 400, 200])
        self.confirm(self.one)
        self.assertEqual(run(), without)
        self.assertEqual(commute_confirmations.confirmed_workers(self.site, [self.one.pk], self.boss), {self.one.pk})

    def test_other_employers_see_nothing(self):
        self.confirm(self.one)
        rival = make_user("rival", User.Role.EMPLOYER)
        EmployerProfile.objects.create(user=rival, verification_status="VERIFIED")
        client = APIClient()
        listing = reverse("jobs:job_applications", args=[self.site.pk])
        detail = reverse("applications:status_update", args=[self.application.pk])
        for user, status in ((None, 401), (rival, 403), (self.two.user, 403)):
            client.force_authenticate(user)
            with self.no_routing():
                answers = [client.get(listing), client.patch(detail, {"status": "SHORTLISTED"}, format="json")]
            for answer in answers:
                self.assertEqual(answer.status_code, status)
                self.assertNotIn("commute", answer.content.decode())
        self.application.refresh_from_db()
        self.assertEqual(self.application.status, "APPLIED")

    def account(self, **values):
        User.objects.filter(pk=self.boss.pk).update(**values)
        self.boss.refresh_from_db()

    def test_who_may_know(self):
        """Each reason alone, in the service, in recommendations and in both answers about applications."""

        def verification(status):
            return lambda: EmployerProfile.objects.filter(pk=self.company.pk).update(verification_status=status)

        self.confirm(self.one)
        cases = {
            "former employer": (lambda: self.account(role=User.Role.WORKER), 403, 403),
            "inactive": (lambda: self.account(is_active=False), 200, 403),  # past the authentication
            **{status: (verification(status), 200, 403) for status in ("UNVERIFIED", "PENDING", "REJECTED")},
        }
        for name, (change, listed, recommended) in cases.items():
            with self.subTest(name):
                stale = User.objects.get(pk=self.boss.pk)  # as somebody read before the change
                change()
                for viewer in (self.boss, stale):
                    self.assertIsNone(commute_confirmations.confirmed_workers(self.site, [self.one.pk], viewer))
                with self.assertRaises(PermissionDenied):
                    recommend_candidates(JobPost.objects.get(pk=self.site.pk), 10, self.boss)
                with self.api() as client:
                    answers = [client.get(reverse("jobs:job_applications", args=[self.site.pk])), client.get(self.url())]
                self.assertEqual([answer.status_code for answer in answers][0], listed)
                self.assertEqual(answers[1].status_code, recommended)
                self.assertNotIn('"commute"', answers[1].content.decode())
                if listed == 200:
                    self.assertEqual([set(row) for row in answers[0].json()], [self.FIELDS - {"commute"}] * 2)
                answer = self.patch("SHORTLISTED")
                self.assertEqual((answer.status_code, answer.json()["status"], set(answer.json())),
                                 (200, "SHORTLISTED", self.FIELDS - {"commute"}))
                Application.objects.update(status="APPLIED")
                self.account(role=User.Role.EMPLOYER, is_active=True)
                verification("VERIFIED")()
                self.assertEqual(self.shown()[self.one.pk], "confirmed")
        rival = make_user("rival", User.Role.EMPLOYER)
        EmployerProfile.objects.create(user=rival, verification_status="VERIFIED")
        for viewer in (rival, self.one.user, self.two.user, User(role=User.Role.EMPLOYER)):
            self.assertIsNone(commute_confirmations.confirmed_workers(self.site, [self.one.pk], viewer))

    def test_the_old_employer_loses_it_with_the_job(self):
        self.confirm(self.one)
        rival = make_user("rival", User.Role.EMPLOYER)
        stale = JobPost.objects.get(pk=self.site.pk)
        job = JobPost.objects.get(pk=self.site.pk)
        job.employer = EmployerProfile.objects.create(user=rival, verification_status="VERIFIED")
        job.save()
        self.assertIsNone(commute_confirmations.confirmed_workers(stale, [self.one.pk], self.boss))
        self.assertEqual(commute_confirmations.confirmed_workers(stale, [self.one.pk], rival), set())
        self.assertEqual(self.patch("SHORTLISTED").status_code, 403)

    def test_a_former_employer_can_still_end_old_applications(self):
        """The same answers and history with and without a confirmation."""

        def run():
            Application.objects.update(status="APPLIED", employer_note="")
            answers = []
            for status in ("COMPLETED", "SHORTLISTED", "HIRED", "COMPLETED"):
                response = self.patch(status, employer_note=f"Note {status}")
                self.assertNotIn("commute", response.json())
                answers.append((response.status_code, response.json().get("status"), response.json().get("employer_note")))
            return answers

        self.account(role=User.Role.WORKER)
        without = run()
        self.assertEqual([answer[0] for answer in without], [400, 200, 200, 200])
        self.confirm_as_before()
        self.assertEqual(run(), without)

    def confirm_as_before(self):
        self.account(role=User.Role.EMPLOYER)
        self.confirm(self.one)
        self.account(role=User.Role.WORKER)

    def test_workers_get_their_usual_answer(self):
        self.confirm(self.one)
        client = APIClient()
        client.force_authenticate(self.one.user)
        answers = client.get(reverse("applications:list_create")).json()
        answers.append(client.patch(reverse("applications:status_update", args=[self.application.pk]),
                                    {"status": "WITHDRAWN"}, format="json").json())
        for row in answers:
            self.assertEqual(set(row), self.FIELDS - {"commute"})

    def test_many_applicants_need_no_more_queries(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.rows()
            return len(queries)

        few = count()
        for number in range(5):
            worker = self.candidate(f"more{number}")
            Application.objects.create(worker=worker, job=self.site)
            self.confirm(worker)
        self.assertEqual(count(), few)
