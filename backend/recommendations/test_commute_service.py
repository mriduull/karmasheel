"""Commutes of workers with permission. Places are made up and nothing is sent.

``ConcurrentCommuteTests`` needs PostgreSQL (``--settings=config.ci_postgres_settings``).
"""

import json
import multiprocessing
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.db import OperationalError, connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from profiles.test_commute_consent import make_user
from taxonomy.models import Category, SkillTag, Subcategory

from . import commute_service, route_service
from .commute_service import CommuteStatus, employer_commutes, is_current, worker_commutes
from .geoapify_routing import RouteStatus
from .models import CachedRoute, CommuteUse, RouteClaim, RouteRequest, RoutingRevision
from .test_route_service import POLICY, ROUTING, Provider, _child

HOME = Decimal("27.712345"), Decimal("85.324567")


class Fixture:
    def make(self):
        self.provider = Provider()
        self.boss = make_user("boss", User.Role.EMPLOYER)
        self.company = EmployerProfile.objects.create(user=self.boss, verification_status="VERIFIED")
        category = Category.objects.create(name="Synthetic")
        self.kind = {"category": category, "subcategory": Subcategory.objects.create(category=category, name="Work")}
        self.near, self.far = self.job("27.671111", "85.429999"), self.job("27.722222", "85.366666")
        self.worker = self.person("worker")

    def job(self, latitude, longitude, employer=None, **values):
        return JobPost.objects.create(
            employer=employer or self.company, title="Job", description="x", address="x", wage_amount=1,
            latitude=Decimal(latitude), longitude=Decimal(longitude), **self.kind, **values)

    def person(self, name, home=HOME, mode="walk", agrees=True):
        worker = WorkerProfile.objects.create(
            user=make_user(name), latitude=home[0], longitude=home[1], transport_preference=mode)
        if agrees:
            commute_consent.grant(worker, commute_consent.POLICY_VERSION)
        return worker

    def commutes(self, jobs=None, worker=None):
        worker = worker or self.worker
        return worker_commutes(worker.user, [job.pk for job in jobs or [self.near]],
                               transport=self.provider.transport)

    def candidates(self, *workers, job=None, user=None):
        return employer_commutes(user or self.boss, (job or self.near).pk, [worker.pk for worker in workers],
                                 transport=self.provider.transport)


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY)
class CommuteTests(Fixture, TestCase):
    def setUp(self):
        self.time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock = patch.object(route_service, "_now", lambda: self.time)
        clock.start()
        self.addCleanup(clock.stop)
        self.make()

    def statuses(self, commutes):
        return [str(commute.status) for commute in commutes]

    def assertRefused(self, commutes, status):
        for commute in commutes:
            self.assertEqual(
                (commute.status, commute.distance_metres, commute.duration_seconds, commute.snapped_metres,
                 commute.from_cache, commute.basis), (status, None, None, None, False, None))

    def changing(self, name, change, before=True):
        """Make a change once, just before or after one step of the lookup."""

        real, done = getattr(route_service, name), []

        def wrapper(*args, **kwargs):
            if before and not done:
                done.append(change())
            result = real(*args, **kwargs)
            if not before and not done:
                done.append(change())
            return result

        return patch.object(route_service, name, wrapper)

    def withdraw(self):
        with self.captureOnCommitCallbacks(execute=True):
            commute_consent.withdraw(self.worker)

    def sent(self, number=-1):
        return json.loads(self.provider.requests[number].content)

    # Permission

    def test_commutes_of_a_worker(self):
        near, far = self.commutes([self.near, self.far])
        self.assertEqual((near.status, near.worker_id, near.job_id, near.from_cache),
                         (RouteStatus.OK, self.worker.pk, self.near.pk, False))
        self.assertGreater(near.distance_metres, 0)
        self.assertNotEqual(near.distance_metres, far.distance_metres)
        self.assertTrue(all(commute.from_cache for commute in self.commutes([self.far, self.near])))
        self.assertEqual(len(self.provider.requests), 1)
        use = CommuteUse.objects.get(job=self.near)
        self.assertEqual((use.worker, use.context, use.mode, use.consent.worker), (self.worker, "worker", "walk", self.worker))
        self.assertTrue(CachedRoute.objects.filter(key=use.key).exists())

    def test_nothing_happens_without_a_valid_permission(self):
        silent = self.person("silent", agrees=False)
        self.assertRefused(self.commutes(worker=silent) + self.candidates(silent), CommuteStatus.NO_CONSENT)
        self.withdraw()
        self.assertRefused(self.commutes() + self.candidates(self.worker), CommuteStatus.NO_CONSENT)
        self.assertEqual((self.provider.requests, RouteRequest.objects.count()), ([], 0))

    def test_an_older_version_is_no_permission(self):
        self.commutes()
        with patch.object(commute_service, "POLICY_VERSION", 2):
            self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)

    def test_the_cache_does_not_replace_a_permission(self):
        kept = self.commutes()[0]
        self.assertTrue(is_current(kept))
        commute_consent.withdraw(self.worker)  # the measurement is still there
        self.assertTrue(CachedRoute.objects.exists())
        self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)
        self.assertFalse(is_current(kept))
        commute_consent.grant(self.worker, 1)
        self.assertFalse(is_current(kept))  # a new permission is another one
        self.assertTrue(self.commutes()[0].from_cache)

    def test_same_place_does_not_share_the_permission(self):
        neighbour, stranger = self.person("neighbour"), self.person("stranger", agrees=False)
        self.commutes()
        self.assertTrue(self.commutes(worker=neighbour)[0].from_cache)
        self.assertRefused(self.commutes(worker=stranger), CommuteStatus.NO_CONSENT)
        # The neighbour keeps the shared measurement until the last user is gone.
        kept = self.commutes(worker=neighbour)[0]
        self.withdraw()
        self.assertTrue(is_current(kept))
        self.assertTrue(self.commutes(worker=neighbour)[0].from_cache)
        self.assertEqual((len(self.provider.requests), CommuteUse.objects.get().worker), (1, neighbour))
        with self.captureOnCommitCallbacks(execute=True):
            commute_consent.withdraw(neighbour)
        self.assertFalse(CachedRoute.objects.exists() or CommuteUse.objects.exists())

    def test_ownership(self):
        rival = make_user("rival", User.Role.EMPLOYER)
        foreign = self.job("27.7", "85.4", EmployerProfile.objects.create(user=rival, verification_status="VERIFIED"))
        closed = self.job("27.7", "85.4", status="CLOSED")
        self.assertRefused(self.candidates(self.worker, job=foreign), CommuteStatus.NOT_ALLOWED)
        self.assertRefused(self.candidates(self.worker, user=rival), CommuteStatus.NOT_ALLOWED)
        self.assertRefused(self.candidates(self.worker, user=self.worker.user), CommuteStatus.NOT_ALLOWED)
        self.assertRefused(self.candidates(self.worker, job=closed), CommuteStatus.NOT_ALLOWED)
        self.assertRefused(self.commutes([closed]), CommuteStatus.NOT_ALLOWED)
        for user in (self.boss, make_user("no-profile")):
            self.assertRefused(worker_commutes(user, [self.near.pk], transport=self.provider.transport),
                               CommuteStatus.NOT_ALLOWED)
        self.assertRefused(worker_commutes(self.worker.user, [10**9]), CommuteStatus.NOT_ALLOWED)
        EmployerProfile.objects.filter(pk=self.company.pk).update(verification_status="UNVERIFIED")
        self.assertRefused(self.candidates(self.worker), CommuteStatus.NOT_ALLOWED)
        User.objects.filter(pk=self.worker.user_id).update(is_active=False)
        self.assertRefused(self.commutes() + self.candidates(self.worker), CommuteStatus.NOT_ALLOWED)
        self.assertEqual(self.provider.requests, [])

    # Ways of travelling and locations

    def test_ways_of_travelling(self):
        for mode in ("walk", "bicycle", "motorcycle", "drive"):
            with self.subTest(mode):
                worker = self.person(mode, mode=mode)
                self.assertEqual(self.commutes(worker=worker)[0].status, RouteStatus.OK)
                self.assertEqual(self.sent()["mode"], mode)
        count = len(self.provider.requests)
        self.assertRefused(self.commutes(worker=self.person("a", mode="transit")), CommuteStatus.MODE_UNSUPPORTED)
        self.assertRefused(self.commutes(worker=self.person("b", mode="unspecified")), CommuteStatus.MODE_UNSPECIFIED)
        self.assertEqual(len(self.provider.requests), count)

    def test_candidates_with_different_ways_get_one_request_for_each(self):
        workers = [self.worker, self.person("b", mode="drive"), self.person("c"), self.person("d", mode="transit"),
                   self.person("e", (Decimal("27.65"), Decimal("85.31")), agrees=False),
                   self.person("f", (Decimal("27.65"), Decimal("85.31")))]
        result = self.candidates(*workers)
        self.assertEqual([commute.worker_id for commute in result], [worker.pk for worker in workers])
        self.assertEqual(self.statuses(result), ["ok", "ok", "ok", "mode_unsupported", "no_consent", "ok"])
        self.assertEqual(sorted(json.loads(request.content)["mode"] for request in self.provider.requests),
                         ["drive", "walk"])

    def test_missing_location(self):
        self.assertRefused(self.commutes(worker=self.person("nowhere", (None, None))), CommuteStatus.NO_LOCATION)
        self.assertRefused(self.commutes(worker=self.person("half", (HOME[0], None))), CommuteStatus.NO_LOCATION)
        self.assertEqual(self.provider.requests, [])

    # Privacy

    def test_homes_are_rounded_before_anything_is_looked_up(self):
        self.commutes()
        self.assertEqual((self.sent()["sources"], self.sent()["targets"]),
                         ([{"location": [85.325, 27.712]}], [{"location": [85.43, 27.671]}]))
        precise = self.commutes()[0]
        coarse, = self.candidates(self.worker)
        self.assertEqual((self.sent()["sources"], self.sent()["targets"]),
                         ([{"location": [85.32, 27.71]}], [{"location": [85.43, 27.671]}]))
        self.assertFalse(coarse.from_cache)
        self.assertNotEqual(coarse.distance_metres, precise.distance_metres)

    def test_contexts_never_share_a_result(self):
        """Even if both grids give the same point."""

        worker = self.person("on-grid", (Decimal("27.71"), Decimal("85.32")))
        self.commutes(worker=worker)
        self.assertFalse(self.candidates(worker)[0].from_cache)
        self.assertEqual(self.sent(0)["sources"], self.sent(1)["sources"])
        keys = set(CommuteUse.objects.values_list("key", flat=True))
        self.assertEqual((len(keys), CachedRoute.objects.count()), (2, 2))

    def test_no_place_is_stored_or_shown(self):
        with self.assertNoLogs("recommendations", "WARNING"):
            shown = repr(self.commutes()) + repr(self.commutes()[0].basis)
        rows = [str(row) for model in (CachedRoute, CommuteUse, RoutingRevision, RouteRequest, CommuteConsent)
                for row in model.objects.values()]
        for text in (shown, *rows):
            for place in ("27.71", "85.32", "27.67", "85.4"):
                self.assertNotIn(place, text)

    def test_public_apis_show_nothing_new_to_employers(self):
        self.commutes()
        self.candidates(self.worker)
        client = APIClient()
        client.force_authenticate(self.boss)
        self.worker.skills.add(SkillTag.objects.create(subcategory=self.kind["subcategory"], name="Skill"))
        response = client.get(reverse("recommendations:job_worker_recommendations", args=[self.near.pk]))
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertEqual(len(response.data), 1)
        for word in ("transport", "consent", "commute", "duration_seconds", "27.71", "metres"):
            self.assertNotIn(word, text)

    # Revisions

    def revision(self, **subject):
        row = RoutingRevision.objects.filter(**subject).first()
        return row.revision if row else 0

    def test_changes_that_matter_end_stored_commutes(self):
        admin = User.objects.create_superuser(username="root", phone_number="9700000000", password="Synthetic-Pass-1")
        client, staff = APIClient(), self.client
        client.force_authenticate(self.worker.user)
        staff.force_login(admin)
        profile = reverse("profiles:worker_me")

        def admin_edit():
            self.worker.refresh_from_db()
            url = reverse("admin:profiles_workerprofile_change", args=[self.worker.pk])
            response = staff.post(url, {
                "user": self.worker.user_id, "address": "", "latitude": "27.700001", "longitude": "85.300000",
                "experience_years": 0, "is_available": "on", "transport_preference": "bicycle"})
            self.assertEqual(response.status_code, 302)

        def job_edit():
            job = JobPost.objects.get(pk=self.near.pk)
            job.latitude = "27.675"
            job.save()

        for name, change, subject in (
            ("home, API", lambda: client.patch(profile, {"latitude": "27.7", "longitude": "85.3"}, format="json"), "worker"),
            ("less than the grid", lambda: client.patch(profile, {"latitude": "27.700002"}, format="json"), "worker"),
            ("preference", lambda: client.patch(profile, {"transport_preference": "drive"}, format="json"), "worker"),
            ("home, admin", admin_edit, "worker"),
            ("job", job_edit, "job"),
            ("permission", lambda: commute_consent.withdraw(self.worker), "worker"),
        ):
            with self.subTest(name):
                other = self.person("other " + name)
                kept, = self.commutes()
                neighbour, = self.commutes([self.far], other)
                self.assertEqual(kept.status, RouteStatus.OK)
                owner = {"worker": self.worker} if subject == "worker" else {"job": self.near}
                before = self.revision(**owner)
                change()
                self.assertGreater(self.revision(**owner), before)
                self.assertFalse(is_current(kept))
                self.assertFalse(CommuteUse.objects.filter(worker=self.worker).exists())
                self.assertTrue(is_current(neighbour))
                self.assertTrue(CommuteUse.objects.filter(worker=other).exists())

    def test_other_changes_keep_them(self):
        kept, = self.commutes()
        before = self.revision(worker=self.worker)
        self.worker.address, self.worker.expected_wage = "Elsewhere", 5
        self.worker.save()
        self.worker.save(update_fields=["address"])
        self.near.title = "Another"
        self.near.save()
        self.assertEqual((self.revision(worker=self.worker), self.revision(job=self.near)), (before, 0))
        self.assertTrue(is_current(kept))

    def test_a_change_and_its_revision_belong_together(self):
        self.commutes()
        self.worker.latitude = self.near.latitude = Decimal("27.5")
        for save in (self.worker.save, lambda: self.worker.save(update_fields=["latitude"]), self.near.save):
            with patch("recommendations.signals.invalidate", side_effect=OperationalError), \
                    self.assertRaises(OperationalError):
                save()
        self.worker.refresh_from_db()
        self.near.refresh_from_db()
        self.assertEqual((self.worker.latitude, self.near.latitude), (HOME[0], Decimal("27.671111")))

    def test_updates_without_signals_are_noticed(self):
        for change in (
            lambda: WorkerProfile.objects.filter(pk=self.worker.pk).update(latitude=Decimal("27.6")),
            lambda: WorkerProfile.objects.filter(pk=self.worker.pk).update(transport_preference="drive"),
            lambda: JobPost.objects.filter(pk=self.near.pk).update(longitude=Decimal("85.5")),
            lambda: JobPost.objects.filter(pk=self.near.pk).update(status="CLOSED"),
            lambda: CommuteConsent.objects.update(withdrawn_at=self.time),
        ):
            kept, = self.commutes()
            self.assertTrue(is_current(kept))
            change()
            self.assertFalse(is_current(kept))
            JobPost.objects.update(status="ACTIVE")

    def test_deletion(self):
        other = self.person("other", (Decimal("27.65"), Decimal("85.31")))
        self.commutes([self.near, self.far])
        self.commutes([self.near, self.far], other)
        self.worker.latitude = 27  # so that a revision exists
        self.worker.save()
        self.commutes([self.near, self.far])
        kept = self.commutes([self.near])[0]
        with self.captureOnCommitCallbacks(execute=True):
            self.worker.user.delete()
        self.assertFalse(is_current(kept))
        self.assertEqual({use.worker for use in CommuteUse.objects.all()}, {other})
        with self.captureOnCommitCallbacks(execute=True):
            self.near.delete()
        self.assertEqual([use.job for use in CommuteUse.objects.all()], [self.far])
        # What the worker had before the move was dropped only if its transaction ended.
        self.assertTrue(CachedRoute.objects.filter(key=CommuteUse.objects.get().key).exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.boss.delete()
        self.assertFalse(CommuteUse.objects.exists() or RoutingRevision.objects.filter(worker=None).exists())
        connection.check_constraints()

    # Changes during a lookup

    def changes(self):
        yield "permission", self.withdraw, CommuteStatus.NO_CONSENT
        yield "home", lambda: (setattr(self.worker, "latitude", Decimal("27.5")), self.worker.save()), CommuteStatus.CHANGED
        yield "way", lambda: (setattr(self.worker, "transport_preference", "transit"), self.worker.save()), \
            CommuteStatus.MODE_UNSUPPORTED
        yield "job", lambda: (setattr(self.near, "latitude", Decimal("27.5")), self.near.save()), CommuteStatus.CHANGED
        yield "job closed", lambda: JobPost.objects.update(status="CLOSED"), CommuteStatus.NOT_ALLOWED

        def renew():
            self.withdraw()
            commute_consent.grant(self.worker, 1)

        yield "permission given again", renew, CommuteStatus.CHANGED

    def reset(self):
        for model in (CachedRoute, CommuteUse, RouteRequest):
            model.objects.all().delete()
        self.provider.requests.clear()
        JobPost.objects.update(status="ACTIVE")
        self.near.refresh_from_db()
        self.worker = self.person(f"next{WorkerProfile.objects.count()}")

    def test_change_before_sending(self):
        for name, change, status in self.changes():
            with self.subTest(name), self.changing("_authorize", change):
                self.assertRefused(self.commutes(), status)
                self.assertEqual((self.provider.requests, RouteRequest.objects.get().credits), ([], 0))
            self.assertFalse(CachedRoute.objects.exists() or CommuteUse.objects.exists() or RouteClaim.objects.exists())
            self.reset()

    def test_change_while_the_request_is_running(self):
        for name, change, status in self.changes():
            with self.subTest(name), self.changing("find_matrix", change):
                self.assertRefused(self.commutes(), status)
                # It was sent and is paid for, but its result is neither used nor kept.
                self.assertEqual((len(self.provider.requests), RouteRequest.objects.get().credits), (1, 1))
                self.assertFalse(CachedRoute.objects.exists() or CommuteUse.objects.exists())
            self.reset()

    def test_change_after_the_cache_was_read(self):
        for name, change, status in self.changes():
            self.assertEqual(self.commutes()[0].status, RouteStatus.OK)
            with self.subTest(name), self.changing("guarded_matrix", change, before=False):
                self.assertRefused(self.commutes(), status)
                self.assertFalse(CommuteUse.objects.exists())
            self.reset()

    def test_one_withdrawal_does_not_end_the_lookup_of_others_that_was_sent(self):
        other = self.person("other", (Decimal("27.65"), Decimal("85.31")))
        with self.changing("find_matrix", self.withdraw):
            result = self.candidates(self.worker, other)
        self.assertEqual(self.statuses(result), ["no_consent", "ok"])
        self.assertEqual(CachedRoute.objects.get().key, CommuteUse.objects.get().key)
        # Before sending, the whole matrix is stopped, because it holds this home too.
        self.reset()
        with self.changing("_authorize", self.withdraw):
            result = self.candidates(self.worker, other)
        self.assertEqual((self.statuses(result), self.provider.requests), (["no_consent", "reservation_lost"], []))

    # Failures

    def test_failures_give_no_numbers(self):
        self.provider.failure = httpx.Response(503)
        self.assertRefused(self.commutes(), RouteStatus.PROVIDER_ERROR)
        self.assertFalse(CommuteUse.objects.exists())
        for changes, status in (({"ENABLED": False}, RouteStatus.DISABLED), ({"API_KEY": ""}, RouteStatus.NOT_CONFIGURED)):
            with override_settings(GEOAPIFY_ROUTING={**ROUTING, **changes}):
                self.assertRefused(self.commutes(), status)

    def test_no_route_is_an_answer(self):
        self.provider.unreachable = {((27.712, 85.325), (27.671, 85.43))}
        commute, = self.commutes()
        self.assertEqual((commute.status, commute.distance_metres), (RouteStatus.NO_ROUTE, None))
        self.assertTrue(is_current(commute))

    def test_database_failures_give_no_numbers(self):
        real, calls = commute_service._bases, []

        def fails_at(number):
            def bases(*args):
                calls.append(args)
                if len(calls) == number:
                    raise OperationalError("secret detail")
                return real(*args)
            return bases

        # Before the lookup, when sending is allowed, and when the result is accepted.
        for number, requests in ((1, 0), (2, 0), (3, 1)):
            calls.clear()
            self.provider.requests.clear()
            RouteRequest.objects.all().delete()
            with self.subTest(number), patch.object(commute_service, "_bases", fails_at(number)), \
                    self.assertLogs("recommendations", "WARNING") as logs:
                self.assertRefused(self.commutes(), RouteStatus.UNAVAILABLE)
                self.assertNotIn("secret detail", str(logs.output))
            self.assertEqual((len(self.provider.requests), CommuteUse.objects.count()), (requests, 0))

    def test_prune(self):
        self.commutes()
        self.time += timedelta(days=7)
        call_command("prune_routes", verbosity=0, stdout=open("/dev/null", "w"))
        self.assertFalse(CommuteUse.objects.exists() or CachedRoute.objects.exists())


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY)
class ConcurrentCommuteTests(Fixture, TransactionTestCase):
    """Real processes and transactions."""

    def setUp(self):
        self.context = multiprocessing.get_context("fork")
        self.make()

    def run_together(self, count, work):
        connections.close_all()
        barrier, results = self.context.Barrier(count), self.context.Queue()
        children = [self.context.Process(target=_child, args=(work, barrier, results, n)) for n in range(count)]
        for child in children:
            child.start()
        answers = [results.get(timeout=30) for _ in children]
        for child in children:
            child.join(10)
        return [answer for _, answer in sorted(answers, key=lambda item: item[0])]

    def test_simultaneous_permissions_make_one_row(self):
        worker = self.person("new", agrees=False)
        ids = self.run_together(8, lambda n: commute_consent.grant(worker, 1).pk)
        self.assertEqual((len(set(ids)), CommuteConsent.objects.filter(worker=worker).count()), (1, 1))

    def test_withdrawal_during_many_lookups_leaves_nothing_behind(self):
        jobs = [self.job(f"27.{600 + n}", "85.4") for n in range(6)]
        for attempt in range(4):
            worker = self.person(f"worker{attempt}", (Decimal(f"27.7{attempt}"), HOME[1]))
            delay = 0.03 * attempt

            def work(n):
                if n == 0:
                    time.sleep(delay)
                    return commute_consent.withdraw(worker)
                return [str(commute.status) for commute in worker_commutes(
                    worker.user, [jobs[n - 1].pk], transport=self.provider.transport)]

            answers = self.run_together(7, work)
            with self.subTest(delay=delay):
                self.assertIsNone(answers[0])
                for answer in answers[1:]:
                    self.assertIn(answer, (["ok"], ["no_consent"]))
                self.assertFalse(CommuteUse.objects.exists() or CachedRoute.objects.exists())
                self.assertFalse(RouteClaim.objects.exists())

    def test_accepting_waits_for_a_withdrawal_that_is_being_made(self):
        other = connection.copy()
        self.addCleanup(other.close)
        real = route_service.guarded_matrix

        def withdrawing(*args, **kwargs):
            result = real(*args, **kwargs)
            other.set_autocommit(False)
            with other.cursor() as cursor:
                cursor.execute("SELECT 1 FROM profiles_workerprofile WHERE id = %s FOR UPDATE", [self.worker.pk])
            return result

        with patch.object(route_service, "guarded_matrix", withdrawing), \
                patch.object(route_service, "LOCK_TIMEOUT_MILLISECONDS", 300), \
                self.assertLogs("recommendations", "WARNING"):
            commute, = self.commutes()
        other.rollback()
        self.assertEqual((commute.status, commute.distance_metres), (RouteStatus.UNAVAILABLE, None))
        self.assertFalse(CommuteUse.objects.exists())

    def test_moving_during_lookups_leaves_only_the_new_place(self):
        worker = self.person("mover", (Decimal("27.75"), HOME[1]))

        def work(n):
            if n < 2:  # two moves at once, and one of them back again
                mine = WorkerProfile.objects.get(pk=worker.pk)
                for latitude in (("27.76", "27.75"), ("27.77", "27.78"))[n]:
                    mine.latitude = Decimal(latitude)
                    mine.save()
                return "moved"
            return str(self.commutes([self.far if n == 2 else self.near], worker)[0].status)

        answers = self.run_together(4, work)
        self.assertLessEqual(set(answers[2:]), {"ok", "changed", "in_progress", "reservation_lost"})
        self.assertEqual(RoutingRevision.objects.get(worker=worker).revision, 5)  # one is the permission
        user = User.objects.get(pk=worker.user_id)
        current = commute_service._bases("worker", user.pk, [(worker.pk, self.near.pk), (worker.pk, self.far.pk)])
        for use in CommuteUse.objects.all():
            self.assertEqual(use.key, current[use.worker_id, use.job_id].key)

    def test_deletion_during_lookups_never_fails(self):
        for attempt in range(3):
            worker = self.person(f"leaver{attempt}", (Decimal(f"27.7{attempt}"), HOME[1]))

            def work(n):
                if n == 0:
                    time.sleep(0.03 * attempt)
                    return str(User.objects.get(pk=worker.user_id).delete()[0] > 0)
                return str(self.commutes([self.far if n == 1 else self.near], worker)[0].status)

            answers = self.run_together(3, work)
            self.assertEqual(answers[0], "True")
            self.assertLessEqual(set(answers[1:]), {"ok", "not_allowed"})
            self.assertFalse(CommuteUse.objects.exists() or CachedRoute.objects.exists())
