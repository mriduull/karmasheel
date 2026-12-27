"""The worker's permission for commute routing and the way of travelling."""

from decimal import Decimal
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.models import User

from . import commute_consent
from .models import CommuteConsent, EmployerProfile, WorkerProfile

URL = "/api/profiles/worker/me/commute-consent/"


VERSION = commute_consent.POLICY_VERSION


def make_user(name, role=User.Role.WORKER, number=[0]):
    number[0] += 1
    return User.objects.create_user(
        username=name, phone_number=f"98{number[0]:08d}", password="Synthetic-Pass-1", role=role)


class CommuteConsentAPITests(APITestCase):
    def setUp(self):
        self.user = make_user("worker")
        self.profile = WorkerProfile.objects.create(
            user=self.user, latitude=Decimal("27.712345"), longitude=Decimal("85.324567"),
            address="Synthetic address", expected_wage=900, preferred_travel_radius_km=7)
        self.client.force_authenticate(self.user)

    def give(self, version=VERSION):
        return self.client.post(URL, {"policy_version": version}, format="json")

    def test_off_until_the_worker_agrees(self):
        self.assertEqual(reverse("profiles:worker_commute_consent"), URL)
        data = self.client.get(URL).data
        self.assertEqual((data["granted"], data["granted_policy_version"], data["granted_at"], data["withdrawn_at"]),
                         (False, None, None, None))
        self.assertEqual(data["current_policy_version"], VERSION)
        self.assertIn("Geoapify", data["notice"])
        self.assertEqual(data["notice_code"], {"code": "commute_consent_notice", "params": {}})
        # Neither a complete profile nor a new location is a permission.
        self.client.patch(reverse("profiles:worker_me"),
                          {"latitude": "27.7", "longitude": "85.3", "transport_preference": "walk"}, format="json")
        self.assertFalse(self.client.get(URL).data["granted"])
        self.assertFalse(CommuteConsent.objects.exists())

    def test_give_and_withdraw(self):
        response = self.give()
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.data["granted"], response.data["granted_policy_version"]),
                         (True, VERSION))
        self.assertIsNotNone(response.data["granted_at"])
        self.assertEqual(self.give().data["granted_at"], response.data["granted_at"])

        withdrawn = self.client.delete(URL)
        self.assertEqual((withdrawn.status_code, withdrawn.data["granted"]), (200, False))
        self.assertIsNotNone(withdrawn.data["withdrawn_at"])
        self.assertEqual(self.client.delete(URL).data["withdrawn_at"], withdrawn.data["withdrawn_at"])
        self.profile.refresh_from_db()
        self.assertEqual((self.profile.latitude, self.profile.address), (Decimal("27.712345"), "Synthetic address"))

        self.assertTrue(self.give().data["granted"])
        self.assertEqual(CommuteConsent.objects.count(), 2)  # the first one stays on record

    def test_only_the_current_version_can_be_agreed_to(self):
        for body in ({}, {"policy_version": None}, {"policy_version": True}, {"policy_version": "yes"},
                     {"policy_version": 0}, {"policy_version": VERSION + 1}, {"granted": True}):
            with self.subTest(body):
                self.assertEqual(self.client.post(URL, body, format="json").status_code, 400)
        response = self.give(VERSION + 1)
        self.assertEqual(response.data["localization"][0]["code"], "commute_consent_outdated")
        self.assertFalse(CommuteConsent.objects.exists())

    def test_a_new_version_needs_a_new_permission(self):
        self.give()
        with patch.object(commute_consent, "POLICY_VERSION", VERSION + 1):
            data = self.client.get(URL).data
            self.assertEqual((data["granted"], data["granted_policy_version"], data["current_policy_version"]),
                             (False, VERSION, VERSION + 1))
            self.assertEqual(self.give(VERSION).status_code, 400)
            self.assertTrue(self.give(VERSION + 1).data["granted"])
        self.assertEqual(CommuteConsent.objects.filter(withdrawn_at=None).count(), 1)

    def test_only_the_worker_can_change_it(self):
        employer = make_user("employer", User.Role.EMPLOYER)
        EmployerProfile.objects.create(user=employer)
        other = make_user("other")
        WorkerProfile.objects.create(user=other)
        for user, status in ((None, 401), (employer, 403), (make_user("no-profile"), 404)):
            self.client.force_authenticate(user)
            for method in ("get", "post", "delete"):
                with self.subTest(user=str(user), method=method):
                    body = {"policy_version": VERSION, "worker": self.profile.pk}
                    self.assertEqual(getattr(self.client, method)(URL, body, format="json").status_code, status)
        self.assertFalse(CommuteConsent.objects.exists())
        # Another worker can only ever change their own.
        self.client.force_authenticate(other)
        self.client.post(URL, {"policy_version": VERSION, "worker": self.profile.pk, "user": self.user.pk}, format="json")
        self.assertEqual(CommuteConsent.objects.get().worker, other.worker_profile)

    def test_saving_an_old_copy_of_the_profile_does_not_restore_it(self):
        self.give()
        old = WorkerProfile.objects.get()
        self.client.delete(URL)
        old.address = "Elsewhere"
        old.save()
        self.assertFalse(self.client.get(URL).data["granted"])

    def test_one_active_permission(self):
        commute_consent.grant(self.profile, VERSION)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CommuteConsent.objects.create(worker=self.profile, policy_version=VERSION)


class TransportPreferenceTests(APITestCase):
    def setUp(self):
        self.user = make_user("worker")
        self.client.force_authenticate(self.user)
        self.url = reverse("profiles:worker_me")

    def test_every_choice_is_stored_and_nothing_else_changes(self):
        created = self.client.post(self.url, {
            "expected_wage": "900.00", "preferred_travel_radius_km": 7, "is_available": False}, format="json")
        self.assertEqual(created.data["transport_preference"], "unspecified")
        for choice in ("walk", "bicycle", "motorcycle", "drive", "transit", "unspecified"):
            with self.subTest(choice):
                data = self.client.patch(self.url, {"transport_preference": choice}, format="json").data
                self.assertEqual(data["transport_preference"], choice)
                self.assertEqual((data["expected_wage"], data["preferred_travel_radius_km"], data["is_available"]),
                                 ("900.00", 7, False))

    def test_clients_that_do_not_know_it_keep_it(self):
        self.client.post(self.url, {"transport_preference": "bicycle"}, format="json")
        self.assertEqual(self.client.put(self.url, {"address": "x"}, format="json").data["transport_preference"],
                         "bicycle")

    def test_other_values_are_refused_with_a_code(self):
        self.client.post(self.url, {}, format="json")
        for value in ("bus", "WALK", "", None):
            with self.subTest(value):
                response = self.client.patch(self.url, {"transport_preference": value}, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["localization"][0]["path"], ["transport_preference", 0])


class DefaultTests(TestCase):
    def test_a_new_profile_has_no_preference_and_no_permission(self):
        profile = WorkerProfile.objects.create(user=make_user("worker"))
        self.assertEqual(profile.transport_preference, "unspecified")
        self.assertIsNone(commute_consent.latest(profile))
        self.assertFalse(commute_consent.is_valid(None))
