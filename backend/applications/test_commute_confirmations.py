"""A worker confirms to an employer that they can travel to a workplace. Everything is made up."""

import time
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from profiles.test_commute_consent import make_user
from recommendations import test_commute_service as base
from recommendations.candidates import recommend_candidates
from recommendations.models import CachedRoute, CommuteUse, RouteRequest
from recommendations.ranking import recommend_jobs
from recommendations.test_candidates import Roads
from recommendations.test_route_service import POLICY, ROUTING
from taxonomy.models import SkillTag

from . import commute_confirmations as confirmations
from .models import Application, CommuteConfirmation
from .services import create_application


class Setup(base.Fixture):
    def make(self):
        super().make()
        self.site = self.near
        self.skill = SkillTag.objects.create(subcategory=self.kind["subcategory"], name="Synthetic skill")
        CommuteConsent.objects.all().delete()
        self.worker, self.provider = self.member("somebody"), Roads()

    def member(self, name, **values):
        worker = self.person(name, agrees=False)
        worker.skills.add(self.skill)
        WorkerProfile.objects.filter(pk=worker.pk).update(**values)
        return worker

    def place(self, job=None):
        return JobPost.objects.values(*confirmations.WORKPLACE).get(pk=(job or self.site).pk)

    def confirm(self, worker=None, job=None):
        confirmations.confirm((worker or self.worker).pk, (job or self.site).pk, self.place(job))

    def shown(self, job=None):
        """``{worker ID: what the employer sees}``."""

        job = JobPost.objects.select_related("employer__user").get(pk=(job or self.site).pk)
        return {row.match.worker.pk: row.commute for row in recommend_candidates(job, 50, job.employer.user)}

    def rival(self, name="rival", **values):
        return EmployerProfile.objects.create(
            user=make_user(name, User.Role.EMPLOYER), verification_status="VERIFIED", **values)

    def move(self, job=None, **values):
        job = JobPost.objects.get(pk=(job or self.site).pk)
        for name, value in (values or {"latitude": Decimal("27.6")}).items():
            setattr(job, name, value)
        job.save()


class ConfirmationTests(Setup, TestCase):
    def setUp(self):
        self.make()
        self.api = APIClient()
        self.api.force_authenticate(self.worker.user)

    def url(self, job=None):
        return reverse("jobs:commute_confirmation", args=[(job or self.site).pk])

    def post(self, place=None, job=None):
        place = place or self.api.get(self.url(job)).json()["workplace"]
        return self.api.post(self.url(job), {"workplace": place}, format="json")

    def code(self, response):
        return response.json()["localization"][0]["code"]

    # The API of the worker

    def test_confirm_and_withdraw(self):
        self.assertEqual(self.url(), f"/api/jobs/{self.site.pk}/commute-confirmation/")
        before = self.api.get(self.url()).json()
        self.assertEqual(set(before), {
            "job", "job_title", "employer_name", "commute", "confirmed_at", "workplace_changed", "can_confirm", "workplace",
            "message", "message_code", "notice", "notice_code"})
        self.assertEqual((before["commute"], before["can_confirm"], before["workplace_changed"], before["confirmed_at"]),
                         ("not_confirmed", True, False, None))
        self.assertEqual(before["workplace"], {"employer": self.company.pk, "address": "x", "latitude": "27.671111", "longitude": "85.429999"})
        self.assertEqual(before["message_code"]["code"], "commute_confirmation_none")
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})
        self.assertFalse(CommuteConfirmation.objects.exists())  # looking changes nothing

        first = self.post()
        self.assertEqual((first.status_code, first.json()["commute"], first.json()["message_code"]["code"]),
                         (200, "confirmed", "commute_confirmation_active"))
        self.assertEqual(self.post().json(), first.json())  # again changes nothing
        self.assertEqual(self.shown(), {self.worker.pk: "confirmed"})

        for _ in range(2):
            self.assertEqual(self.api.delete(self.url()).status_code, 204)
        self.assertEqual(self.api.get(self.url()).json(), before)
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})
        self.assertFalse(CommuteConfirmation.objects.exists())  # and nothing is kept
        self.assertEqual(self.post().json()["commute"], "confirmed")

    def test_only_the_shown_place_can_be_confirmed(self):
        seen = self.api.get(self.url()).json()["workplace"]
        for change in ({"address": "Elsewhere"}, {"latitude": Decimal("27.671112")}, {"longitude": Decimal("85.43")}):
            with self.subTest(change):
                self.move(**change)
                response = self.post(seen)
                self.assertEqual((response.status_code, self.code(response)), (409, "commute_confirmation_place_changed"))
                self.move(address="x", latitude=Decimal("27.671111"), longitude=Decimal("85.429999"))
        for body in ({}, {"workplace": None}, {"workplace": {}}, {"workplace": {**seen, "latitude": "NaN"}},
                     {"workplace": {"address": "x"}}, {"confirmed": True}, []):
            with self.subTest(body):
                self.assertEqual(self.api.post(self.url(), body, format="json").status_code, 400)
        self.assertFalse(CommuteConfirmation.objects.exists())

    def test_another_employer_must_be_confirmed_anew(self):
        """The same place and coordinates, but somebody else would see it."""

        seen = self.api.get(self.url()).json()
        self.assertEqual((seen["workplace"]["employer"], seen["employer_name"]),
                         (self.company.pk, f"Employer {self.company.pk}"))
        self.move(employer=self.rival(organization_name="Rival Works"))
        for _ in range(2):
            refused = self.post(seen["workplace"])
            self.assertEqual((refused.status_code, self.code(refused)), (409, "commute_confirmation_place_changed"))
        self.assertFalse(CommuteConfirmation.objects.exists())
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})

        fresh = self.api.get(self.url()).json()
        self.assertEqual(fresh["employer_name"], "Rival Works")
        self.assertEqual({**fresh["workplace"], "employer": self.company.pk}, seen["workplace"])
        self.assertEqual(self.post(fresh["workplace"]).json()["commute"], "confirmed")
        self.assertEqual(self.shown(), {self.worker.pk: "confirmed"})

    def test_a_transfer_by_the_admin_and_back(self):
        admin, rival = self.client, self.rival()
        admin.force_login(User.objects.create_superuser(username="root", phone_number="9700000000", password="Synthetic-Pass-1"))

        def give(employer):
            job = JobPost.objects.get(pk=self.site.pk)
            self.assertEqual(admin.post(reverse("admin:jobs_jobpost_change", args=[job.pk]), {
                "employer": employer.pk, "title": job.title, "status": "ACTIVE", "category": job.category_id,
                "subcategory": job.subcategory_id, "description": "x", "address": "x", "latitude": "27.671111",
                "longitude": "85.429999", "required_experience_years": 0, "wage_type": "DAILY", "wage_amount": 1,
                "work_type": "ONE_TIME", "number_of_workers_required": 1}).status_code, 302)

        seen = self.api.get(self.url()).json()["workplace"]
        self.assertEqual(self.post(seen).status_code, 200)
        give(rival)
        self.assertEqual((self.shown(), self.post(seen).status_code), ({self.worker.pk: "not_confirmed"}, 409))
        give(self.company)
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})  # not restored
        self.assertTrue(self.api.get(self.url()).json()["workplace_changed"])
        self.assertEqual(self.post().json()["commute"], "confirmed")  # only by the worker

    def test_the_employer_must_be_named(self):
        place = self.api.get(self.url()).json()["workplace"]
        missing = {name: value for name, value in place.items() if name != "employer"}
        for body in (missing, *({**place, "employer": value} for value in (
                None, "", "x", True, 1.5, -1, 0, [], {}, [self.company.pk], {"id": self.company.pk}))):
            with self.subTest(body):
                response = self.post(body)
                self.assertEqual(response.status_code, 400)
        for unknown in (self.company.pk + 1000, 10**30):
            self.assertEqual(self.post({**place, "employer": unknown}).status_code, 409)
        self.assertFalse(CommuteConfirmation.objects.exists())
        # What only looks like the employer beside it is not used.
        self.move(employer=self.rival())
        body = {"workplace": place, "employer": self.site.employer_id, "employer_id": self.site.employer_id}
        self.assertEqual(self.api.post(self.url(), body, format="json").status_code, 409)

    def test_the_name_is_hidden_with_the_job_unless_it_is_confirmed_to_them(self):
        self.confirm()
        self.move(status="CLOSED")
        self.assertEqual(self.api.get(self.url()).json()["employer_name"], f"Employer {self.company.pk}")
        self.move(employer=self.rival())
        state = self.api.get(self.url()).json()
        self.assertEqual((state["workplace_changed"], state["employer_name"], state["workplace"]), (True, None, None))

    def test_only_the_worker(self):
        place = {"employer": self.company.pk, "address": "x", "latitude": "27.671111", "longitude": "85.429999"}
        body = {"workplace": place, "worker": self.worker.pk, "worker_id": self.worker.pk, "user": self.worker.user_id}
        everything = reverse("applications:commute_confirmations")
        for user, status in ((None, 401), (self.boss, 403), (make_user("nobody"), 404)):
            self.api.force_authenticate(user)
            answers = [self.api.get(self.url()), self.api.post(self.url(), body, format="json"),
                       self.api.delete(self.url()), self.api.get(everything)]
            self.assertEqual([answer.status_code for answer in answers], [status] * 4)
        self.assertFalse(CommuteConfirmation.objects.exists())
        # Another worker only ever reaches their own.
        self.confirm()
        other = self.member("other")
        self.api.force_authenticate(other.user)
        self.assertEqual((self.api.get(self.url()).json()["commute"], self.api.get(everything).json()),
                         ("not_confirmed", []))
        self.assertEqual(self.api.delete(self.url()).status_code, 204)
        self.assertEqual(self.shown(), {self.worker.pk: "confirmed", other.pk: "not_confirmed"})
        self.assertEqual(self.api.post(self.url(), body, format="json").status_code, 200)
        self.assertEqual(set(CommuteConfirmation.objects.values_list("worker_id", flat=True)), {self.worker.pk, other.pk})

    def test_jobs_that_cannot_be_confirmed(self):
        def job(**values):
            return lambda: JobPost.objects.filter(pk=self.site.pk).update(**values)

        past = timezone.now() - timedelta(minutes=1)
        for name, change in {
            "closed": job(status="CLOSED"), "late": job(application_deadline=past),
            "unverified": lambda: EmployerProfile.objects.update(verification_status="PENDING"),
            "inactive": lambda: User.objects.filter(pk=self.boss.pk).update(is_active=False),
        }.items():
            with self.subTest(name):
                place = self.place()
                change()
                with self.assertRaises(ValidationError):
                    confirmations.confirm(self.worker.pk, self.site.pk, place)
                response = self.post({"employer": place.pop("employer_id"), **place})
                self.assertEqual((response.status_code, response.json()["localization"][0]["code"]),
                                 (400, "commute_confirmation_job_closed"))
                state = self.api.get(self.url())
                if name == "late":  # still public
                    self.assertEqual((state.json()["can_confirm"], state.json()["workplace"]), (False, None))
                else:
                    self.assertEqual((state.status_code, self.code(state)), (404, "job_not_found"))
                job(status="ACTIVE", application_deadline=None)()
                EmployerProfile.objects.update(verification_status="VERIFIED")
                User.objects.update(is_active=True)
        missing = self.api.post("/api/jobs/999999/commute-confirmation/", {"workplace": {"employer": 1, **place}}, format="json")
        self.assertEqual((missing.status_code, self.code(missing)), (400, "commute_confirmation_job_closed"))
        User.objects.filter(pk=self.worker.user_id).update(is_active=False)
        with self.assertRaises(ValidationError):
            self.confirm()
        self.assertFalse(CommuteConfirmation.objects.exists())

    def test_it_can_be_found_and_withdrawn_whatever_became_of_the_job(self):
        self.confirm()
        self.move(status="CLOSED")
        listed, = self.api.get(reverse("applications:commute_confirmations")).json()
        self.assertEqual(listed, self.api.get(self.url()).json())
        self.assertEqual((listed["commute"], listed["can_confirm"], listed["workplace"]), ("confirmed", False, None))
        self.assertEqual(self.api.delete(self.url()).status_code, 204)
        self.assertEqual(self.api.get(reverse("applications:commute_confirmations")).json(), [])

    # Applications

    def test_applications_and_confirmations_are_independent(self):
        application = create_application(self.worker.pk, self.site.pk)
        self.assertFalse(CommuteConfirmation.objects.exists())
        JobPost.objects.update(application_deadline=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.post().status_code, 200)  # they have applied in time
        confirmations.withdraw(self.worker.pk, self.site.pk)
        for status in ("REJECTED", "WITHDRAWN"):
            Application.objects.update(status=status)
            self.assertEqual(self.api.get(self.url()).json()["can_confirm"], False)
        self.assertEqual(Application.objects.get(), application)

    # One workplace

    def test_every_change_of_the_workplace_ends_it_for_good(self):
        rival = EmployerProfile.objects.create(user=make_user("rival", User.Role.EMPLOYER), verification_status="VERIFIED")
        old = {"address": "x", "latitude": Decimal("27.671111"), "longitude": Decimal("85.429999"),
               "employer": self.company}
        for change in ({"address": "Elsewhere"}, {"latitude": Decimal("27.671112")}, {"longitude": Decimal("85.43")},
                       {"employer": rival}):
            with self.subTest(change):
                self.confirm()
                self.move(**change)
                self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})
                state = self.api.get(self.url()).json()
                self.assertEqual((state["commute"], state["workplace_changed"], state["can_confirm"],
                                  state["message_code"]["code"]),
                                 ("not_confirmed", True, True, "commute_confirmation_workplace_changed"))
                self.move(**old)
                self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})
                self.assertEqual(self.api.get(self.url()).json()["workplace_changed"], True)
        self.assertEqual(self.post().json()["commute"], "confirmed")  # only the worker can

    def test_changes_by_the_api_and_the_admin(self):
        employer, admin = APIClient(), self.client
        employer.force_authenticate(self.boss)
        admin.force_login(User.objects.create_superuser(username="root", phone_number="9700000000", password="Synthetic-Pass-1"))
        detail = reverse("jobs:detail", args=[self.site.pk])

        def by_admin(latitude):
            job = JobPost.objects.get()
            self.assertEqual(admin.post(reverse("admin:jobs_jobpost_change", args=[job.pk]), {
                "employer": job.employer_id, "title": job.title, "status": "ACTIVE", "category": job.category_id,
                "subcategory": job.subcategory_id, "description": "x", "address": "x", "latitude": latitude,
                "longitude": "85.429999", "required_experience_years": 0, "wage_type": "DAILY", "wage_amount": 1,
                "work_type": "ONE_TIME", "number_of_workers_required": 1}).status_code, 302)

        self.far.delete()
        for move in (lambda latitude: self.assertEqual(
                employer.patch(detail, {"latitude": latitude}, format="json").status_code, 200), by_admin):
            self.confirm()
            move("27.671111")
            self.assertEqual(self.shown(), {self.worker.pk: "confirmed"})  # nothing has changed
            move("27.680000")
            move("27.671111")
            self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})

    def test_other_changes_keep_it(self):
        self.confirm()
        self.move(title="New", wage_amount=5, status="CLOSED")
        self.move(status="ACTIVE", latitude="27.6711110")
        self.assertEqual(self.shown(), {self.worker.pk: "confirmed"})

    def test_a_direct_change_is_never_shown(self):
        """update() sends no signal. The next save ends the confirmation."""

        self.confirm()
        JobPost.objects.filter(pk=self.site.pk).update(address="Elsewhere")
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})
        self.assertTrue(self.api.get(self.url()).json()["workplace_changed"])
        self.move(title="New")
        JobPost.objects.filter(pk=self.site.pk).update(address="x")
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})

    def test_a_move_that_fails_ends_nothing(self):
        self.confirm()
        with self.assertRaises(ZeroDivisionError), transaction.atomic():
            self.move()
            raise ZeroDivisionError
        self.assertEqual(self.shown(), {self.worker.pk: "confirmed"})

    def test_a_job_that_is_created_again_or_copied(self):
        self.confirm()
        copy = self.job("27.671111", "85.429999")
        self.assertEqual(self.shown(copy), {self.worker.pk: "not_confirmed"})
        employer = APIClient()
        employer.force_authenticate(self.boss)
        self.assertEqual(employer.delete(reverse("jobs:detail", args=[self.site.pk])).status_code, 204)
        self.assertFalse(CommuteConfirmation.objects.exists())
        self.assertEqual(self.shown(self.job("27.671111", "85.429999")), {self.worker.pk: "not_confirmed"})
        # The history of an application still protects a job.
        create_application(self.worker.pk, copy.pk)
        self.assertEqual(employer.delete(reverse("jobs:detail", args=[copy.pk])).status_code, 409)

    def test_deletion(self):
        for subject in (lambda: self.worker.user, lambda: self.boss):
            self.confirm()
            subject().delete()
            self.assertFalse(CommuteConfirmation.objects.exists())
            connection.check_constraints()
            User.objects.all().delete()
            for model in (JobPost, SkillTag):
                model.objects.all().delete()
            self.kind["category"].delete()
            self.make()

    def test_one_row_for_each_worker_and_job(self):
        self.confirm()
        row = CommuteConfirmation.objects.values().get()
        row.pop("id")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CommuteConfirmation.objects.create(**row)

    # Routing has nothing to do with it

    @override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
    def test_routing_never_confirms_and_its_permission_is_separate(self):
        commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
        result = recommend_jobs(self.worker, 5, transport=self.provider.transport)
        self.assertEqual(result.verified[0].commute.state, "verified")
        create_application(self.worker.pk, self.site.pk)
        self.assertFalse(CommuteConfirmation.objects.exists())
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})

        self.confirm()
        sent = len(self.provider.requests)
        commute_consent.withdraw(self.worker)
        self.assertEqual(self.shown(), {self.worker.pk: "confirmed"})
        recommend_jobs(self.worker, 5, transport=self.provider.transport)
        self.assertEqual(len(self.provider.requests), sent)  # processing has stopped
        confirmations.withdraw(self.worker.pk, self.site.pk)
        commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})

    def test_it_needs_no_permission_place_or_provider(self):
        WorkerProfile.objects.update(latitude=None, longitude=None, transport_preference="unspecified")
        for enabled in (True, False):
            with self.settings(ROAD_MATCHING_ENABLED=enabled):
                self.assertEqual(self.post().json()["commute"], "confirmed")
                self.assertEqual(self.shown(), {self.worker.pk: "confirmed"})
                confirmations.withdraw(self.worker.pk, self.site.pk)
        self.assertFalse(CommuteConsent.objects.exists() or CommuteUse.objects.exists()
                         or CachedRoute.objects.exists() or RouteRequest.objects.exists())


class MigrationTests(TransactionTestCase):
    def tearDown(self):
        call_command("migrate", verbosity=0)

    def test_old_labels_become_nothing(self):
        """An automatic label is no statement of a worker. Back and forth, everything else stays."""

        def go(*targets):
            executor = MigrationExecutor(connection)
            executor.migrate(list(targets))
            return MigrationExecutor(connection).loader.project_state(list(targets)).apps

        old = go(("applications", "0003_rating"), ("recommendations", "0006_employer_commute_label"))
        setup = Setup()
        base.Fixture.make(setup)
        old.get_model("recommendations", "EmployerCommuteLabel").objects.create(
            employer_id=setup.company.pk, worker_id=setup.worker.pk, latitude=1, longitude=1, workable=True)
        new = go(("applications", "0004_commute_confirmation"), ("recommendations", "0007_delete_employer_commute_label"))
        self.assertFalse(new.get_model("applications", "CommuteConfirmation").objects.exists())
        self.assertEqual((WorkerProfile.objects.count(), JobPost.objects.count(), CommuteConsent.objects.count()), (1, 2, 1))
        self.assertNotIn("recommendations_employercommutelabel", connection.introspection.table_names())
        old = go(("applications", "0003_rating"), ("recommendations", "0006_employer_commute_label"))
        self.assertFalse(old.get_model("recommendations", "EmployerCommuteLabel").objects.exists())

    def test_stored_results_for_employers_are_deleted(self):
        """And nothing of workers."""

        def go(name):
            MigrationExecutor(connection).migrate([("recommendations", name)])

        # Measured before going back, because today's code needs today's columns.
        setup = Setup()
        base.Fixture.make(setup)
        with override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY):
            setup.commutes()
        go("0007_delete_employer_commute_label")
        use, route = CommuteUse.objects.values().get(), CachedRoute.objects.values().get()
        requests = RouteRequest.objects.count()
        name = CachedRoute._meta.pk.name
        extra = {} if name == "key" else {name: None}
        CachedRoute.objects.create(**{**route, **extra, "key": "e" * len(route["key"])})
        CommuteUse.objects.create(**{**use, "id": None, "context": "employer", "key": "e" * len(use["key"])})
        for target in ("0008_retire_employer_commutes", "0007_delete_employer_commute_label",
                       "0008_retire_employer_commutes"):
            go(target)
            self.assertEqual((CommuteUse.objects.values().get(), CachedRoute.objects.values().get()), (use, route))
        self.assertEqual((RouteRequest.objects.count(), CommuteConsent.objects.count()), (requests, 1))

        # Without links, a measurement of either side looks the same. None is deleted then.
        CachedRoute.objects.create(**{**route, "key": "e" * len(route["key"])})
        CommuteUse.objects.all().delete()
        go("0007_delete_employer_commute_label")
        kept = list(CachedRoute.objects.order_by("key").values())
        go("0008_retire_employer_commutes")
        self.assertEqual((len(kept), list(CachedRoute.objects.order_by("key").values())), (2, kept))


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class ConcurrentConfirmationTests(Setup, TransactionTestCase):
    """Real processes and transactions."""

    run_together, process = base.ConcurrentCommuteTests.run_together, base.ConcurrentCommuteTests.process

    def setUp(self):
        self.context = base.multiprocessing.get_context("fork")
        self.make()

    def test_confirming_waits_for_a_move_and_then_refuses(self):
        seen, refused = self.place(), self.context.Event()

        def work():
            try:
                confirmations.confirm(self.worker.pk, self.site.pk, seen)
            except confirmations.WorkplaceChanged:
                refused.set()

        go, done = self.process(work)
        with transaction.atomic():
            self.move()
            go.set()
            self.assertFalse(done.wait(0.7))
        self.assertTrue(done.wait(10) and refused.is_set())
        self.assertFalse(CommuteConfirmation.objects.exists())

    def test_confirming_waits_for_a_transfer_and_then_refuses(self):
        """Only the employer changes."""

        seen, refused, rival = self.place(), self.context.Event(), self.rival()

        def work():
            try:
                confirmations.confirm(self.worker.pk, self.site.pk, seen)
            except confirmations.WorkplaceChanged:
                refused.set()

        go, done = self.process(work)
        with transaction.atomic():
            self.move(employer=rival)
            go.set()
            self.assertFalse(done.wait(0.7))
        self.assertTrue(done.wait(10) and refused.is_set())
        self.assertFalse(CommuteConfirmation.objects.exists())

    def test_a_transfer_waits_for_a_confirmation_and_then_ends_it(self):
        rival = self.rival()
        go, done = self.process(lambda: self.move(employer=rival))
        with transaction.atomic():
            self.confirm()
            go.set()
            self.assertFalse(done.wait(0.7))
        self.assertTrue(done.wait(10))
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})
        self.assertIsNotNone(CommuteConfirmation.objects.get().invalidated_at)

    def test_a_stale_view_is_never_confirmed_to_the_new_employer(self):
        seen, rival = self.place(), self.rival()

        def work(n):
            if n == 0:
                time.sleep(0.03)
                self.move(employer=rival)
                return True
            for _ in range(30):
                try:
                    confirmations.confirm(self.worker.pk, self.site.pk, seen)
                except confirmations.WorkplaceChanged:
                    pass
            return True

        self.run_together(5, work)
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})
        self.assertFalse(CommuteConfirmation.objects.filter(employer=rival).exists())

    def test_a_move_waits_for_a_confirmation_and_then_ends_it(self):
        go, done = self.process(self.move)
        with transaction.atomic():
            self.confirm()
            go.set()
            self.assertFalse(done.wait(0.7))
        self.assertTrue(done.wait(10))
        self.assertIsNotNone(CommuteConfirmation.objects.get().invalidated_at)

    def test_moving_there_and_back_while_confirming(self):
        """Whatever is still valid was confirmed after the last move."""

        def work(n):
            for step in range(40):
                if n == 0:
                    self.move(latitude=(Decimal("27.6"), Decimal("27.671111"))[step % 2])
                elif n == 1:
                    confirmations.withdraw(self.worker.pk, self.site.pk)
                else:
                    try:
                        self.confirm()
                    except confirmations.WorkplaceChanged:
                        pass
            return timezone.now() if n == 0 else True

        self.run_together(5, work)
        self.assertLessEqual(CommuteConfirmation.objects.count(), 1)
        self.confirm()
        self.move()
        self.move(latitude=Decimal("27.671111"))
        self.assertEqual(self.shown(), {self.worker.pk: "not_confirmed"})

    def test_simultaneous_confirmations_make_one_row(self):
        self.assertEqual(self.run_together(6, lambda n: self.confirm() or True), [True] * 6)
        self.assertEqual(CommuteConfirmation.objects.count(), 1)

    def test_nothing_waits_in_a_circle(self):
        """With applications, routing, permissions, and changes of workers and jobs."""

        workers = [self.worker, *(self.member(f"member {n}") for n in range(2))]
        jobs = [self.near, self.far]
        for worker in workers:
            commute_consent.grant(worker, commute_consent.POLICY_VERSION)

        def work(n):
            for step in range(15):
                worker, job = workers[(n + step) % 3], jobs[(n + step) % 2]
                if n < 2:
                    try:
                        self.confirm(worker, job)
                    except confirmations.WorkplaceChanged:
                        pass
                    confirmations.withdraw(workers[step % 3].pk, job.pk)
                elif n == 2:
                    self.move(job, address=f"Street {step}")
                elif n == 3:
                    recommend_jobs(worker, 5, transport=self.provider.transport)
                    self.shown(job)
                elif n == 4:
                    WorkerProfile.objects.get(pk=worker.pk).save()
                    commute_consent.withdraw(worker)
                    commute_consent.grant(worker, commute_consent.POLICY_VERSION)
                else:
                    try:
                        create_application(worker.pk, job.pk)
                    except ValidationError:
                        pass  # already
            return True

        self.assertEqual(self.run_together(6, work), [True] * 6)

    def test_deletion_while_confirming(self):
        for name in ("worker", "job", "employer"):
            with self.subTest(name):
                rival = EmployerProfile.objects.create(
                    user=make_user(f"rival {name}", User.Role.EMPLOYER), verification_status="VERIFIED")
                worker, job = self.member(f"for {name}"), self.job("27.67", "85.42", rival)
                place = self.place(job)

                def work(n):
                    if n == 0:
                        time.sleep(0.02)
                        {"worker": worker.user, "job": job, "employer": rival.user}[name].delete()
                    for _ in range(15 if n else 0):
                        try:
                            confirmations.confirm(worker.pk, job.pk, place)
                            confirmations.withdraw(worker.pk, job.pk)
                            confirmations.confirm(worker.pk, job.pk, place)
                        except ValidationError:
                            pass  # it is gone
                    return True

                self.assertEqual(self.run_together(4, work), [True] * 4)
                self.assertFalse(CommuteConfirmation.objects.exists())
