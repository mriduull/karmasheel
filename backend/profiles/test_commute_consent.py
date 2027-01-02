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
PLACE = {"address": "Synthetic address", "latitude": "27.712345", "longitude": "85.324567"}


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
        self.checked = {**PLACE, "profile_id": self.profile.pk, "location_revision": 0}
        self.client.force_authenticate(self.user)

    def give(self, version=VERSION, **location):
        """For the location as it is saved now, except for what is given."""

        profile = self.client.get(reverse("profiles:worker_me")).data
        reviewed = {**PLACE, "profile_id": profile["id"], "location_revision": profile["location_revision"], **location}
        return self.client.post(URL, {"policy_version": version, "reviewed_location": reviewed}, format="json")

    def revision(self):
        return self.client.get(reverse("profiles:worker_me")).data["location_revision"]

    def save(self, **values):
        response = self.client.patch(reverse("profiles:worker_me"), values, format="json")
        self.assertEqual(response.status_code, 200)
        return response.data["location_revision"]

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
                self.assertEqual(self.client.post(URL, {"reviewed_location": self.checked, **body}, format="json").status_code, 400)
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

    def test_a_permission_for_the_notice_before_the_rewrite_is_only_history(self):
        self.assertEqual(VERSION, 4)
        earlier = CommuteConsent.objects.create(worker=self.profile, policy_version=3)
        self.assertFalse(commute_consent.is_valid(earlier))
        data = self.client.get(URL).data
        self.assertEqual((data["granted"], data["granted_policy_version"], data["withdrawn_at"]), (False, 3, None))
        self.assertEqual(self.give(3).status_code, 400)
        self.assertTrue(self.give().data["granted"])
        earlier.refresh_from_db()
        self.assertEqual(earlier.policy_version, 3)  # it stays on record, ended
        self.assertIsNotNone(earlier.withdrawn_at)

    def test_the_checked_location_must_be_the_saved_one(self):
        for body in ({}, {"reviewed_location": None}, {"reviewed_location": True}, {"reviewed_location": {}},
                     {"reviewed_location": {**self.checked, "latitude": None}}):
            with self.subTest(body):
                self.assertEqual(self.client.post(URL, {"policy_version": VERSION, **body}, format="json").status_code, 400)
        for change in ({"latitude": "27.712346"}, {"longitude": "85.324566"}, {"address": "Another address"}):
            with self.subTest(change):
                response = self.give(**change)
                self.assertEqual((response.status_code, response.data["localization"][0]["code"]),
                                 (409, "commute_consent_location_changed"))
        self.assertFalse(CommuteConsent.objects.exists())
        self.profile.refresh_from_db()  # what is sent is compared, never saved
        self.assertEqual((self.profile.latitude, self.profile.address), (Decimal(PLACE["latitude"]), PLACE["address"]))

    def test_a_check_does_not_outlive_a_change_of_the_location(self):
        profile = reverse("profiles:worker_me")
        self.client.patch(profile, {"latitude": "27.7", "longitude": "85.3"}, format="json")
        self.assertEqual(self.give().status_code, 409)
        self.assertTrue(self.give(latitude="27.7", longitude="85.3").data["granted"])
        self.client.delete(URL)
        self.client.patch(profile, {"address": "", "latitude": None, "longitude": None}, format="json")
        self.assertEqual(self.give(latitude="27.7", longitude="85.3").status_code, 409)
        self.assertFalse(self.client.get(URL).data["granted"])

    def test_another_saved_location_ends_it_for_good(self):
        profile = reverse("profiles:worker_me")
        nothing = {"address": "", "latitude": None, "longitude": None}
        for change in ({"latitude": "27.712346"}, {"longitude": "85.324566"}, {"address": "Another address"}, nothing):
            with self.subTest(change):
                self.assertTrue(self.give().data["granted"])
                consent = CommuteConsent.objects.latest("pk")
                self.assertEqual(self.client.patch(profile, change, format="json").status_code, 200)
                self.assertFalse(self.client.get(URL).data["granted"])
                consent.refresh_from_db()  # it stays on record
                self.assertEqual((consent.policy_version, consent.withdrawn_at is None), (VERSION, False))
                self.profile.refresh_from_db()
                for field, value in change.items():
                    self.assertEqual(str(getattr(self.profile, field)), str(value))
                # Going back is no agreement.
                self.client.patch(profile, PLACE, format="json")
                self.assertFalse(self.client.get(URL).data["granted"])
        self.assertEqual(CommuteConsent.objects.count(), 4)

    def test_other_changes_do_not_end_it(self):
        self.give()
        for change in (PLACE, {"latitude": 27.712345, "longitude": 85.324567}, {"transport_preference": "bicycle"},
                       {"expected_wage": 1000, "is_available": False}, {"latitude": "200", "longitude": "85.3"}):
            with self.subTest(change):
                self.client.patch(reverse("profiles:worker_me"), change, format="json")
                self.assertTrue(self.client.get(URL).data["granted"])
        self.profile.refresh_from_db()
        self.profile.save()
        self.profile.latitude = Decimal("1")
        self.profile.save(update_fields=["is_available"])
        self.assertTrue(self.client.get(URL).data["granted"])
        self.assertEqual(CommuteConsent.objects.count(), 1)

    def test_a_check_does_not_count_after_the_location_was_changed_and_changed_back(self):
        nothing = {"address": "", "latitude": None, "longitude": None}
        for change in ({"latitude": "27.5"}, {"address": "Another address"}, nothing):
            with self.subTest(change):
                before = self.revision()
                self.assertEqual((self.save(**change), self.save(**PLACE)), (before + 1, before + 2))
                refused = self.give(location_revision=before)
                self.assertEqual((refused.status_code, refused.data["localization"][0]["code"]),
                                 (409, "commute_consent_location_changed"))
                self.assertFalse(self.client.get(URL).data["granted"])
                self.assertEqual(self.give(location_revision=before + 1).status_code, 409)
                self.assertEqual(self.give(location_revision=before + 3).status_code, 409)
                self.assertTrue(self.give(location_revision=before + 2).data["granted"])
                self.client.delete(URL)

    def test_a_check_does_not_count_for_a_profile_that_replaced_the_checked_one(self):
        url = reverse("profiles:worker_me")
        self.give()
        body = {"policy_version": VERSION, "reviewed_location": self.checked}
        self.assertEqual(self.client.delete(url).status_code, 204)
        gone = self.client.post(URL, body, format="json")
        created = self.client.post(url, PLACE, format="json")
        self.assertEqual((created.status_code, created.data["location_revision"]), (201, 0))
        self.assertNotEqual(created.data["id"], self.profile.pk)
        for refused in (gone, self.client.post(URL, body, format="json")):
            self.assertEqual((refused.status_code, refused.data["localization"][0]["code"]),
                             (409, "commute_consent_location_changed"))
        self.assertFalse(self.client.get(URL).data["granted"] or CommuteConsent.objects.exists())
        self.assertTrue(self.give().data["granted"])
        self.assertEqual(CommuteConsent.objects.get().worker_id, created.data["id"])

    def test_a_check_of_a_profile_deleted_during_the_request_is_refused(self):
        WorkerProfile.objects.get(pk=self.profile.pk).delete()
        with self.assertRaises(commute_consent.LocationChanged):
            commute_consent.agree(self.profile, VERSION, {
                "address": self.profile.address, "latitude": self.profile.latitude, "longitude": self.profile.longitude,
                "profile_id": self.profile.pk, "location_revision": 0})

    def test_a_check_needs_its_profile(self):
        for profile in (None, "", "x", 0, True, 2**63):
            with self.subTest(profile):
                self.assertEqual(self.give(profile_id=profile).status_code, 400)
        self.assertEqual(self.give(profile_id=self.profile.pk + 1).status_code, 409)

    def test_a_check_needs_its_revision(self):
        for revision in (None, "", "x", -1, True, 2**31):
            with self.subTest(revision):
                self.assertEqual(self.give(location_revision=revision).status_code, 400)
        self.assertEqual(
            self.client.post(URL, {"policy_version": VERSION, "reviewed_location": {**PLACE, "profile_id": self.profile.pk}}, format="json").status_code, 400)
        self.assertFalse(CommuteConsent.objects.exists())

    def test_only_another_location_counts_as_a_change(self):
        for change in (PLACE, {"latitude": 27.712345}, {"transport_preference": "walk"}, {"expected_wage": 5},
                       {"location_revision": 9}):
            with self.subTest(change):
                self.assertEqual(self.save(**change), 0)
        old = WorkerProfile.objects.get(pk=self.profile.pk)
        self.assertEqual(self.save(latitude="27.5"), 1)
        self.assertEqual(self.save(latitude="27.6", address="Two fields, one change"), 2)
        # An instance from before writes back its fields, but not its count.
        old.save()
        self.assertEqual((old.location_revision, self.revision()), (3, 3))
        old.location_revision = 0
        old.save(update_fields=["location_revision"])
        self.assertEqual(self.revision(), 3)
        old.expected_wage = 1
        old.save(update_fields=["expected_wage"])
        self.assertEqual(self.revision(), 3)

    def test_the_change_and_the_end_belong_together(self):
        self.give()
        self.profile.latitude = Decimal("27.5")
        with patch.object(commute_consent, "withdraw", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.profile.save()
        self.profile.refresh_from_db()
        self.assertEqual((self.profile.latitude, self.profile.location_revision), (Decimal(PLACE["latitude"]), 0))
        self.assertTrue(self.client.get(URL).data["granted"])

    def test_only_the_worker_can_change_it(self):
        employer = make_user("employer", User.Role.EMPLOYER)
        EmployerProfile.objects.create(user=employer)
        other = make_user("other")
        WorkerProfile.objects.create(user=other, **PLACE)
        for user, status in ((None, 401), (employer, 403), (make_user("no-profile"), 404)):
            self.client.force_authenticate(user)
            for method in ("get", "post", "delete"):
                with self.subTest(user=str(user), method=method):
                    body = {"policy_version": VERSION, "reviewed_location": self.checked, "worker": self.profile.pk}
                    # What was checked is no profile of theirs, so agreeing to it is a conflict.
                    expected = 409 if (method, status) == ("post", 404) else status
                    self.assertEqual(getattr(self.client, method)(URL, body, format="json").status_code, expected)
        self.assertFalse(CommuteConsent.objects.exists())
        # Another worker can only ever change their own.
        self.client.force_authenticate(other)
        body = {"policy_version": VERSION, "worker": self.profile.pk, "user": self.user.pk}
        self.assertEqual(self.client.post(URL, {**body, "reviewed_location": self.checked}, format="json").status_code, 409)
        self.assertFalse(CommuteConsent.objects.exists())
        mine = {**self.checked, "profile_id": other.worker_profile.pk}
        self.client.post(URL, {**body, "reviewed_location": mine}, format="json")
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
