"""Commutes of workers with permission. Places are made up and nothing is sent.

``ConcurrentCommuteTests`` needs PostgreSQL (``--settings=config.ci_postgres_settings``).
"""

import json
import multiprocessing
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.db import OperationalError, connection, connections, transaction
from django.db.models import F
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from applications.models import Application, Rating
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from profiles.test_commute_consent import make_user
from taxonomy.models import Category, SkillTag, Subcategory

from . import commute_service, route_service
from .commute_service import CommuteStatus, is_current, worker_commutes
from .geoapify_routing import Coordinates, RouteStatus, TravelMode
from .models import CachedRoute, CommuteUse, RouteClaim, RouteRequest, RoutingRevision
from .test_route_service import POLICY, ROUTING, Provider, _child

LOCK_NOT_AVAILABLE = "55P03"  # PostgreSQL; a deadlock is 40P01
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

    def assertRefused(self, commutes, status):
        for commute in commutes:
            self.assertEqual(
                (commute.status, commute.distance_metres, commute.duration_seconds, commute.snapped_metres,
                 commute.from_cache, commute.basis), (status, None, None, None, False, None))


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

    def changing(self, name, change, before=True):
        """Make a change once, just before or after one step of the lookup."""

        real, done = getattr(route_service, name), []

        def wrapper(*args, **kwargs):
            # Noted first: the change may itself start a lookup.
            if before and not done:
                done.append(True)
                change()
            result = real(*args, **kwargs)
            if not before and not done:
                done.append(True)
                change()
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
        self.assertRefused(self.commutes(worker=silent), CommuteStatus.NO_CONSENT)
        self.withdraw()
        self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)
        self.assertEqual((self.provider.requests, RouteRequest.objects.count()), ([], 0))

    def test_an_older_version_is_no_permission(self):
        self.commutes()
        with patch.object(commute_service, "POLICY_VERSION", commute_consent.POLICY_VERSION + 1):
            self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)

    def test_a_permission_for_version_3_sends_nothing(self):
        CommuteConsent.objects.filter(worker=self.worker).update(policy_version=3)
        self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)
        self.assertEqual((self.provider.requests, RouteRequest.objects.count()), ([], 0))

    def test_moving_ends_the_permission_and_moving_back_does_not_restore_it(self):
        self.commutes()
        for latitude in (Decimal("27.5"), HOME[0]):  # the measurement for the second one was known
            self.worker.latitude = latitude
            self.worker.save()
            self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)
        self.assertEqual(len(self.provider.requests), 1)
        commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
        self.assertEqual(self.commutes()[0].status, RouteStatus.OK)

    def test_the_cache_does_not_replace_a_permission(self):
        kept = self.commutes()[0]
        self.assertTrue(is_current(kept))
        commute_consent.withdraw(self.worker)  # the measurement is still there
        self.assertTrue(CachedRoute.objects.exists())
        self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)
        self.assertFalse(is_current(kept))
        commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)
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
        closed = self.job("27.7", "85.4", status="CLOSED")
        self.assertRefused(self.commutes([closed]), CommuteStatus.NOT_ALLOWED)
        for user in (self.boss, make_user("no-profile")):  # an employer cannot ask at all
            self.assertRefused(worker_commutes(user, [self.near.pk], transport=self.provider.transport),
                               CommuteStatus.NOT_ALLOWED)
        self.assertRefused(worker_commutes(self.worker.user, [10**9]), CommuteStatus.NOT_ALLOWED)
        pair = self.worker.pk, self.near.pk
        for user in (self.boss, self.person("other").user):  # nor for somebody else, inside the service
            self.assertEqual(commute_service._bases(user.pk, [pair]), {pair: CommuteStatus.NOT_ALLOWED})
        EmployerProfile.objects.filter(pk=self.company.pk).update(verification_status="UNVERIFIED")
        self.assertRefused(self.commutes(), CommuteStatus.NOT_ALLOWED)
        EmployerProfile.objects.filter(pk=self.company.pk).update(verification_status="VERIFIED")
        User.objects.filter(pk=self.worker.user_id).update(is_active=False)
        self.assertRefused(self.commutes(), CommuteStatus.NOT_ALLOWED)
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

    def test_workers_with_different_ways_and_places_are_kept_apart(self):
        elsewhere = Decimal("27.65"), Decimal("85.31")
        workers = [self.worker, self.person("b", mode="drive"), self.person("c"), self.person("d", mode="transit"),
                   self.person("e", elsewhere, agrees=False), self.person("f", elsewhere)]
        result = [self.commutes(worker=worker)[0] for worker in workers]
        self.assertEqual([commute.worker_id for commute in result], [worker.pk for worker in workers])
        self.assertEqual(self.statuses(result), ["ok", "ok", "ok", "mode_unsupported", "no_consent", "ok"])
        self.assertEqual([commute.from_cache for commute in result], [False, False, True, False, False, False])
        self.assertEqual([json.loads(request.content)["mode"] for request in self.provider.requests],
                         ["walk", "drive", "walk"])

    def test_missing_location(self):
        self.assertRefused(self.commutes(worker=self.person("nowhere", (None, None))), CommuteStatus.NO_LOCATION)
        self.assertRefused(self.commutes(worker=self.person("half", (HOME[0], None))), CommuteStatus.NO_LOCATION)
        self.assertEqual(self.provider.requests, [])

    # Privacy

    def test_homes_are_rounded_before_anything_is_looked_up(self):
        self.commutes()
        self.assertEqual((self.sent()["sources"], self.sent()["targets"]),
                         ([{"location": [85.325, 27.712]}], [{"location": [85.43, 27.671]}]))

    def test_results_of_another_scope_are_never_used(self):
        """Such as any that were stored for the retired employer side."""

        route_service.guarded_matrix([Coordinates(27.712, 85.325)], [Coordinates(27.671, 85.43)], TravelMode.WALK,
                                     transport=self.provider.transport, scope="employer")
        self.assertFalse(self.commutes()[0].from_cache)
        self.assertEqual(self.sent(0), self.sent(1))
        self.assertEqual((len(self.provider.requests), CachedRoute.objects.count()), (2, 2))

    def test_a_measurement_left_by_the_employer_side_ends_as_usual(self):
        """recommendations/0008 cannot find one without a link. Nothing uses it or makes it last longer."""

        def old():
            return CachedRoute.objects.filter(key=key).values().first()

        route_service.guarded_matrix([Coordinates(27.712, 85.325)], [Coordinates(27.671, 85.43)], TravelMode.WALK,
                                     transport=self.provider.transport, scope="employer")
        key = CachedRoute.objects.get().key
        before, start = old(), self.time
        self.assertEqual(before["expires_at"] - start, timedelta(days=7))
        for days in (0, 3, 6):
            self.time = start + timedelta(days=days)
            self.assertEqual(self.commutes()[0].from_cache, days > 0)
            call_command("prune_routes", verbosity=0, stdout=StringIO())
            self.assertEqual(old(), before)
            self.assertFalse(CommuteUse.objects.filter(key=key).exists())
        mine, = self.commutes(worker=self.person("later", (Decimal("27.65"), Decimal("85.31"))))
        self.time = before["expires_at"]
        self.assertFalse(self.commutes()[0].from_cache)  # the worker's own has expired as well, and is renewed
        self.assertEqual(old(), before)
        call_command("prune_routes", verbosity=0, stdout=StringIO())
        self.assertIsNone(old())
        self.assertTrue(is_current(mine) and CachedRoute.objects.filter(key=mine.basis.key).exists())
        self.assertEqual(CachedRoute.objects.count(), 2)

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
        client = APIClient()
        client.force_authenticate(self.boss)
        self.worker.skills.add(SkillTag.objects.create(subcategory=self.kind["subcategory"], name="Skill"))
        response = client.get(reverse("recommendations:job_worker_recommendations", args=[self.near.pk]))
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["commute"], "not_confirmed")
        for word in ("transport", "consent", "duration", "distance", "radius", "27.71", "metres"):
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
                commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)  # a move ended it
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
        self.worker.expected_wage = 5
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
        yield "home", lambda: (setattr(self.worker, "latitude", Decimal("27.5")), self.worker.save()), \
            CommuteStatus.NO_CONSENT

        def move_and_agree():
            self.worker.latitude = Decimal("27.5")
            self.worker.save()
            commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)

        yield "home, agreed again", move_and_agree, CommuteStatus.CHANGED
        yield "way", lambda: (setattr(self.worker, "transport_preference", "transit"), self.worker.save()), \
            CommuteStatus.MODE_UNSUPPORTED
        yield "job", lambda: (setattr(self.near, "latitude", Decimal("27.5")), self.near.save()), CommuteStatus.CHANGED
        yield "job closed", lambda: JobPost.objects.update(status="CLOSED"), CommuteStatus.NOT_ALLOWED

        def renew():
            self.withdraw()
            commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)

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

    def test_one_closed_job_does_not_end_the_lookup_of_others_that_was_sent(self):
        def close():
            JobPost.objects.filter(pk=self.near.pk).update(status="CLOSED")

        with self.changing("find_matrix", close):
            result = self.commutes([self.near, self.far])
        self.assertEqual(self.statuses(result), ["not_allowed", "ok"])
        self.assertEqual(CachedRoute.objects.get().key, CommuteUse.objects.get().key)
        # Before sending, the whole matrix is stopped, because it holds this job too.
        self.reset()
        with self.changing("_authorize", close):
            result = self.commutes([self.near, self.far])
        self.assertEqual((self.statuses(result), self.provider.requests), (["not_allowed", "reservation_lost"], []))

    # A place that changes without a new revision, and within its rounded place

    def nudge(self):
        WorkerProfile.objects.filter(pk=self.worker.pk).update(latitude=HOME[0] + Decimal("0.000001"))

    def nudge_job(self):
        # Different each time, as the job stays the same.
        JobPost.objects.filter(pk=self.near.pk).update(longitude=F("longitude") + Decimal("0.000001"))



    def test_small_direct_changes_are_noticed(self):
        for change in (self.nudge, self.nudge_job):
            with self.subTest(change.__name__):
                kept, = self.commutes()
                self.assertTrue(is_current(kept))
                change()
                self.assertFalse(is_current(kept))
                # The rounded place is the same, so its measurement still holds.
                sent = len(self.provider.requests)
                again, = self.commutes()
                self.assertEqual((again.from_cache, is_current(again), is_current(kept)), (True, True, False))
                self.assertEqual(len(self.provider.requests), sent)
            self.reset()

    def test_small_direct_changes_during_a_lookup(self):
        for change in (self.nudge, self.nudge_job):
            for step, before, cached, requests in (
                ("_authorize", True, False, 0), ("find_matrix", True, False, 1), ("guarded_matrix", False, True, 1),
            ):
                with self.subTest(change=change.__name__, step=step):
                    if cached:
                        self.commutes()
                    with self.changing(step, change, before):
                        self.assertRefused(self.commutes(), CommuteStatus.CHANGED)
                    self.assertEqual(len(self.provider.requests), requests)
                    self.assertFalse(CommuteUse.objects.exists())
                self.reset()

    # An old lookup that ends after a newer one

    def test_an_old_lookup_keeps_the_link_of_a_newer_one(self):
        def move():
            mine = WorkerProfile.objects.get(pk=self.worker.pk)
            mine.latitude = Decimal("27.65")
            mine.save()
            commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)

        def renew():
            self.withdraw()
            commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)

        for change in (move, renew, self.nudge, self.nudge_job):
            with self.subTest(change.__name__):
                newer = []

                def change_and_ask_again():
                    change()
                    newer.extend(self.commutes())

                self.commutes()  # so that the newer lookup need not wait for a claim
                with self.changing("guarded_matrix", change_and_ask_again, before=False):
                    self.assertRefused(self.commutes(), CommuteStatus.CHANGED)
                self.assertEqual(newer[0].status, RouteStatus.OK)
                self.assertTrue(is_current(newer[0]))
                use = CommuteUse.objects.get(worker=self.worker)
                self.assertTrue(CachedRoute.objects.filter(key=use.key).exists())
            self.reset()

    def test_an_old_matrix_keeps_newer_links_and_those_of_others(self):
        third, newer = self.job("27.66", "85.33"), []
        jobs = [self.near, self.far, third]
        self.commutes(jobs)

        def change():
            self.nudge_job()
            newer.extend(self.commutes([self.near, self.far]))
            third.status = "CLOSED"
            third.save()

        with self.changing("guarded_matrix", change, before=False):
            result = self.commutes(jobs)
        self.assertEqual(self.statuses(result), ["changed", "ok", "not_allowed"])
        self.assertEqual({use.job for use in CommuteUse.objects.all()}, {self.near, self.far})
        self.assertTrue(all(map(is_current, newer)))

    def test_an_old_lookup_ends_its_own_link(self):
        """After a direct change nothing else would delete it."""

        for change, status in ((self.nudge, CommuteStatus.CHANGED),
                               (lambda: CommuteConsent.objects.update(withdrawn_at=self.time), CommuteStatus.NO_CONSENT)):
            self.commutes()
            with self.changing("guarded_matrix", change, before=False):
                self.assertRefused(self.commutes(), status)
            self.assertFalse(CommuteUse.objects.exists())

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

    def process(self, work):
        """A process that waits for ``go`` and then does ``work``: ``(go, done)``."""

        go, done = self.context.Event(), self.context.Event()
        connections.close_all()

        def run():
            connections.close_all()
            try:
                go.wait(20)
                work()
                done.set()
            finally:
                connections.close_all()
                os._exit(0)

        child = self.context.Process(target=run)
        child.start()
        self.addCleanup(child.join, 10)
        self.addCleanup(go.set)
        return go, done

    def subjects(self):
        """Every change that has to be kept apart from the permission to send."""

        def save(model, pk, **values):
            row = model.objects.get(pk=pk)
            for name, value in values.items():
                setattr(row, name, value)
            row.save()

        worker, job, new = self.worker.pk, self.near.pk, Decimal("27.5")
        boss, company, account = self.boss.pk, self.company.pk, self.worker.user_id
        consent = CommuteConsent.objects.filter(worker=worker)
        return {
            "withdrawal": lambda: commute_consent.withdraw(WorkerProfile.objects.get(pk=worker)),
            "withdrawal, direct": lambda: consent.update(withdrawn_at="2026-01-01T00:00Z"),
            "home": lambda: save(WorkerProfile, worker, latitude=new),
            "way": lambda: save(WorkerProfile, worker, transport_preference="drive"),
            "home, same cell, direct": lambda: WorkerProfile.objects.filter(pk=worker).update(
                latitude=HOME[0] + Decimal("0.000001")),
            "job": lambda: save(JobPost, job, latitude=new),
            "job, same cell, direct": lambda: JobPost.objects.filter(pk=job).update(longitude=Decimal("85.429998")),
            "worker account": lambda: save(User, account, is_active=False),
            "worker account, direct": lambda: User.objects.filter(pk=account).update(is_active=False),
            "worker role": lambda: save(User, account, role=User.Role.EMPLOYER),
            "worker role, direct": lambda: User.objects.filter(pk=account).update(role=User.Role.EMPLOYER),
            "employer account": lambda: save(User, boss, is_active=False),
            "employer account, direct": lambda: User.objects.filter(pk=boss).update(is_active=False),
            "employer verification": lambda: save(EmployerProfile, company, verification_status="UNVERIFIED"),
            "employer verification, direct": lambda: EmployerProfile.objects.filter(pk=company).update(
                verification_status="REJECTED"),
        }

    def for_each_change(self, test):
        """Once for a single job, and once with another job in the matrix, which nothing happens to."""

        for kind in ("single", "matrix"):
            for name in self.subjects():
                User.objects.filter(pk=self.boss.pk).update(is_active=True)
                EmployerProfile.objects.filter(pk=self.company.pk).update(verification_status="VERIFIED")
                self.worker = self.person(f"{kind} {name}")
                self.near = self.job("27.671111", "85.429999")
                jobs = [self.near] if kind == "single" else [self.far, self.near]
                CachedRoute.objects.all().delete()
                self.provider.requests.clear()
                with self.subTest(kind=kind, change=name):
                    test(self.subjects()[name], lambda: self.commutes(jobs))

    def test_no_change_fits_between_the_check_and_the_permission(self):
        def test(change, ask):
            go, done = self.process(change)
            real, calls, finished = commute_service._bases, [], []

            def bases(*args):
                result = real(*args)
                calls.append(args)
                if len(calls) == 2:  # the check of the permission has just succeeded
                    go.set()
                    finished.append(done.wait(0.4))
                return result

            with patch.object(commute_service, "_bases", bases):
                commute = ask()[-1]
            self.assertTrue(done.wait(10))
            self.assertFalse(finished[0] and self.provider.requests, "sent after the change was complete")
            self.assertFalse(is_current(commute))

        self.for_each_change(test)

    def test_the_permission_waits_for_a_change_that_is_being_made(self):
        def test(change, ask):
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
                commute = ask()[-1]
            self.assertTrue(done.wait(10))
            self.assertEqual((permits, self.provider.requests, commute.distance_metres), ([None], [], None))

        self.for_each_change(test)

    def test_nothing_is_locked_while_the_request_is_running(self):
        other = connection.copy()
        self.addCleanup(other.close)
        real, checked = route_service.find_matrix, []

        def find_matrix(*args, **kwargs):
            self.assertFalse(connection.in_atomic_block)
            with other.cursor() as cursor:
                for table in ("profiles_workerprofile", "profiles_commuteconsent", "jobs_jobpost",
                              "profiles_employerprofile", "accounts_user",
                              "recommendations_routegate", "recommendations_routerequest"):
                    cursor.execute(f"SELECT 1 FROM {table} FOR UPDATE NOWAIT")
                    checked.append(cursor.rowcount)
            return real(*args, **kwargs)

        with patch.object(route_service, "find_matrix", find_matrix):
            for jobs in ([self.near], [self.near, self.far]):
                self.assertEqual({commute.status for commute in self.commutes(jobs)}, {RouteStatus.OK})
        self.assertEqual((len(checked), 0 in checked), (14, False))

    def test_matrices_in_any_order_never_wait_for_each_other_in_a_circle(self):
        """Of the same worker, and of several with the same jobs."""

        workers = [self.person(f"worker{n}", (Decimal(f"27.7{n}"), HOME[1])) for n in range(3)]
        jobs = [self.job(f"27.6{n}", "85.4") for n in range(4)]

        def work(n):
            chosen = jobs if n % 2 else jobs[::-1]
            return [{str(commute.status) for commute in self.commutes(chosen, workers[n % 3])} for _ in range(5)]

        for answers in self.run_together(6, work):
            for statuses in answers:
                self.assertLessEqual(statuses, {"ok", "in_progress"})
        for worker in workers:
            self.assertEqual({commute.status for commute in self.commutes(jobs, worker)}, {RouteStatus.OK})

    def demo(self):
        """The demo data with one permission: the worker, a job and its employer."""

        call_command("seed_demo", force=True, stdout=StringIO())
        worker = WorkerProfile.objects.get(user__username="demo_worker_electrician")
        WorkerProfile.objects.filter(pk=worker.pk).update(transport_preference="walk")
        commute_consent.grant(worker, commute_consent.POLICY_VERSION)
        # One that this worker has not applied to; the others are never looked up for them.
        return worker, JobPost.objects.filter(
            status="ACTIVE", employer__verification_status="VERIFIED", employer__user__username__startswith="demo_",
        ).exclude(applications__worker=worker).earliest("pk")

    def demo_rows(self):
        """Everything seeded, without what every run renews."""

        renewed = {"password", "updated_at", "application_deadline"}
        return {
            model.__name__: [
                {name: value for name, value in row.items() if name not in renewed}
                for row in model.objects.order_by("pk").values()
            ]
            for model in (User, WorkerProfile, EmployerProfile, JobPost, CommuteConsent, RoutingRevision,
                          Application, Rating)
        }

    def marketplace(self):
        """The same for the demo marketplace, which has no workers of its own."""

        call_command("seed_demo_jobs", force=True, stdout=StringIO())
        return self.worker, JobPost.objects.filter(
            employer__user__username__startswith="demo_marketplace_employer_").earliest("pk")

    def seed_again(self, saved=None, command="seed_demo", **options):
        """A process that seeds once more: ``(go, done, errors)``. ``saved`` follows each saved account."""

        errors, real = self.context.Queue(), User.save

        def save(user, *args, **kwargs):
            real(user, *args, **kwargs)
            if saved:
                saved(user)

        def work():
            try:
                with patch.object(User, "save", save):
                    call_command(command, force=True, stdout=StringIO(), **options)
                errors.put(None)
            except Exception as error:
                errors.put(repr(error))
            errors.close()
            errors.join_thread()

        return *self.process(work), errors

    @contextmanager
    def noting(self, codes, timeout=60_000):
        """Collects the codes of database errors.

        By default routing waits for the whole command, so that only a deadlock is one.
        """

        def query(execute, *args):
            try:
                return execute(*args)
            except Exception as error:
                codes.append(error.__cause__.sqlstate)
                raise

        with patch.object(route_service, "LOCK_TIMEOUT_MILLISECONDS", timeout), connection.execute_wrapper(query):
            yield

    def ask(self, worker, job):
        return worker_commutes(worker.user, [job.pk], transport=self.provider.transport)[0]

    def check_seeding_again(self, worker, job, account, **command):
        """Routing starts when the command has just saved ``account``, and both must finish."""

        before = self.demo_rows()
        reached, codes = self.context.Event(), []

        def saved(user):
            if user.pk == account:
                reached.set()
                time.sleep(0.5)  # routing gets as far as it can

        go, done, errors = self.seed_again(saved, **command)
        go.set()
        self.assertTrue(reached.wait(20))
        with self.noting(codes):
            status = self.ask(worker, job).status
        self.assertEqual((errors.get(timeout=30), codes, status), (None, [], RouteStatus.OK))
        self.assertTrue(done.wait(10))
        self.assertEqual(self.demo_rows(), before)

    def check_routing_while_seeding_again(self, worker, job, **command):
        before = self.demo_rows()
        go, done, errors = self.seed_again(**command)
        go.set()
        seen, codes = set(), []
        with self.noting(codes):
            while not done.is_set():
                CachedRoute.objects.all().delete()  # so that a permission is needed each time
                seen.add(str(self.ask(worker, job).status))
        self.assertIsNone(errors.get(timeout=30))
        self.assertEqual((seen, codes), ({"ok"}, []))
        self.assertEqual(self.demo_rows(), before)

    # The seed commands write accounts first, and routing locks them last.

    def test_seeding_the_demo_again_and_routing_do_not_block_each_other(self):
        worker, job = self.demo()
        self.check_seeding_again(worker, job, worker.user_id, skip_taxonomy=True)

    def test_seeding_the_marketplace_again_and_routing_do_not_block_each_other(self):
        worker, job = self.marketplace()
        self.check_seeding_again(worker, job, job.employer.user_id, command="seed_demo_jobs")

    def test_routing_all_the_time_while_the_demo_is_seeded_again(self):
        self.check_routing_while_seeding_again(*self.demo(), skip_taxonomy=True)

    def test_routing_all_the_time_while_the_marketplace_is_seeded_again(self):
        self.check_routing_while_seeding_again(*self.marketplace(), command="seed_demo_jobs")

    def test_routing_gives_up_during_a_long_seeding_and_sends_nothing(self):
        """The usual end of a long wait: a lock timeout, which is no deadlock."""

        for command, (worker, job) in (("seed_demo", self.demo()), ("seed_demo_jobs", self.marketplace())):
            with self.subTest(command=command):
                before = self.demo_rows()
                reached, resume = self.context.Event(), self.context.Event()

                def saved(user):
                    reached.set()
                    resume.wait(20)

                go, done, errors = self.seed_again(saved, command)
                go.set()
                self.assertTrue(reached.wait(20))
                codes = []
                with self.noting(codes, timeout=300):
                    commute = self.ask(worker, job)
                resume.set()
                self.assertEqual((commute.status, commute.distance_metres), (RouteStatus.UNAVAILABLE, None))
                self.assertEqual((set(codes), self.provider.requests), ({LOCK_NOT_AVAILABLE}, []))
                self.assertIsNone(errors.get(timeout=30))
                self.assertEqual(self.demo_rows(), before)

    def test_simultaneous_permissions_make_one_row(self):
        worker = self.person("new", agrees=False)
        ids = self.run_together(8, lambda n: commute_consent.grant(worker, commute_consent.POLICY_VERSION).pk)
        self.assertEqual((len(set(ids)), CommuteConsent.objects.filter(worker=worker).count()), (1, 1))

    def reviewed(self):
        return {field: getattr(self.worker, field) for field in commute_consent.REVIEWED} | {"profile_id": self.worker.pk}

    def move(self, *latitudes):
        for latitude in latitudes or (Decimal("27.5"),):
            worker = WorkerProfile.objects.get(pk=self.worker.pk)
            worker.latitude = latitude
            worker.save()

    def test_a_move_waits_for_an_agreement_and_then_ends_it(self):
        commute_consent.withdraw(self.worker)
        go, done = self.process(self.move)
        with transaction.atomic():
            given = commute_consent.agree(self.worker, commute_consent.POLICY_VERSION, self.reviewed())
            go.set()
            self.assertFalse(done.wait(0.7))
        self.assertTrue(done.wait(20))
        given.refresh_from_db()
        self.assertIsNotNone(given.withdrawn_at)
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.latitude, Decimal("27.5"))
        self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)

    def test_an_agreement_waits_for_a_move_and_is_then_refused(self):
        self.check_agreeing_during(Decimal("27.5"))

    def test_an_agreement_waits_for_a_move_and_back_and_is_then_refused(self):
        self.check_agreeing_during(Decimal("27.5"), HOME[0])
        self.worker.refresh_from_db()
        self.assertEqual((self.worker.latitude, self.worker.location_revision), (HOME[0], 2))
        commute_consent.agree(self.worker, commute_consent.POLICY_VERSION, self.reviewed())
        self.assertEqual(self.commutes()[0].status, RouteStatus.OK)

    def test_moves_at_once_are_all_counted(self):
        self.run_together(6, lambda n: self.move(Decimal(f"27.{51 + n}")))
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.location_revision, 6)

    def test_an_agreement_waits_for_a_new_profile_and_is_then_refused(self):
        def replace():
            old = WorkerProfile.objects.get(pk=self.worker.pk)
            old.delete()
            self.worker = WorkerProfile.objects.create(
                user=old.user, address=old.address, latitude=old.latitude, longitude=old.longitude,
                transport_preference=old.transport_preference)

        self.check_agreeing_during(change=replace)
        self.assertEqual(self.worker.location_revision, 0)
        commute_consent.agree(self.worker, commute_consent.POLICY_VERSION, self.reviewed())
        self.assertEqual(self.commutes()[0].status, RouteStatus.OK)

    def check_agreeing_during(self, *latitudes, change=None):
        reviewed = self.reviewed()

        def agree():  # done only if it is refused
            try:
                commute_consent.agree(self.worker, commute_consent.POLICY_VERSION, reviewed)
            except commute_consent.LocationChanged:
                return
            raise AssertionError("agreed to a location that is not saved any more")

        go, done = self.process(agree)
        with transaction.atomic():
            change() if change else self.move(*latitudes)
            go.set()
            self.assertFalse(done.wait(0.7))
        self.assertTrue(done.wait(20))
        self.assertFalse(CommuteConsent.objects.filter(worker=self.worker, withdrawn_at=None).exists())
        self.assertRefused(self.commutes(), CommuteStatus.NO_CONSENT)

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
                    commute_consent.grant(mine, commute_consent.POLICY_VERSION)
                return "moved"
            return str(self.commutes([self.far if n == 2 else self.near], worker)[0].status)

        answers = self.run_together(4, work)
        self.assertLessEqual(set(answers[2:]), {"ok", "changed", "no_consent", "in_progress", "reservation_lost"})
        given = CommuteConsent.objects.filter(worker=worker)
        self.assertEqual(given.filter(withdrawn_at=None).count(), 1)
        # Four moves, and every permission that was given or has ended.
        self.assertEqual(RoutingRevision.objects.get(worker=worker).revision,
                         4 + given.count() + given.exclude(withdrawn_at=None).count())
        user = User.objects.get(pk=worker.user_id)
        current = commute_service._bases(user.pk, [(worker.pk, self.near.pk), (worker.pk, self.far.pk)])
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
