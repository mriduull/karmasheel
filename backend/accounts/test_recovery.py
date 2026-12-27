"""After a backup was restored: what people had decided since then counts (accounts/recovery.py).

``later`` makes the state of the damaged database: it changes something, reads everything and
takes the change back. What is left is the restored backup. Two real databases are used in
scripts/rehearse_recovery.py and, for the command, on PostgreSQL below.
"""

import json
import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from applications import commute_confirmations
from applications.models import CommuteConfirmation
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from recommendations.test_commute_service import Fixture

from . import recovery
from .models import User

KATHMANDU = (Decimal("27.700000"), Decimal("85.300000"))


class Setup(Fixture):
    def setUp(self):
        self.make()
        self.other = self.person("other")
        for worker in (self.worker, self.other):
            # Directly: saving another address would end the consent.
            WorkerProfile.objects.filter(pk=worker.pk).update(address="Patan")
            worker.address = "Patan"
            self.confirm(worker)
        EmployerProfile.objects.filter(pk=self.company.pk).update(
            address="Thimi", latitude=KATHMANDU[0], longitude=KATHMANDU[1])

    def confirm(self, worker, job=None):
        job = JobPost.objects.get(pk=(job or self.near).pk)
        commute_confirmations.confirm(
            worker.pk, job.pk, {name: getattr(job, name) for name in commute_confirmations.WORKPLACE})

    def later(self, *changes):
        with transaction.atomic():
            for change in changes:
                change()
            state = recovery.read_state()
            transaction.set_rollback(True)
        return state

    def log_deletion(self, model, pk):
        LogEntry.objects.create(user=self.boss, action_flag=DELETION, object_id=str(pk), object_repr="x",
                                content_type=ContentType.objects.get_for_model(model))

    def reconcile(self, later, records=None, **options):
        """Plans, writes and plans again: nothing may be left to do. Returns the first plan."""

        restored = recovery.read_state()
        records = recovery.check_records(records or {}, restored)
        plan = recovery.make_plan(restored, later, records, **options)
        recovery.apply(plan)
        return plan

    def assertDone(self, later, **options):
        self.assertFalse(any(recovery.make_plan(recovery.read_state(), later, **options).actions.values()))

    def did(self, plan):
        return {name: list(ids) for name, ids in plan.actions.items() if ids}


class RecoveryTests(Setup, TestCase):
    def test_nothing_changes_if_nothing_happened(self):
        later = self.later()
        plan = self.reconcile(later)
        self.assertEqual((self.did(plan), plan.is_settled, plan.unreadable), ({}, True, []))

    # Withdrawals

    def test_a_withdrawn_consent_is_withdrawn_again_and_others_stay(self):
        later = self.later(lambda: commute_consent.withdraw(self.worker))
        plan = self.reconcile(later)
        mine = CommuteConsent.objects.get(worker=self.worker)
        self.assertEqual(self.did(plan), {"withdraw_consent": [mine.pk]})
        self.assertEqual(mine.withdrawn_at, later.tables["consents"][mine.pk]["withdrawn_at"])
        self.assertTrue(commute_consent.is_valid(commute_consent.latest(self.other)))
        self.assertDone(later)

    def test_a_consent_that_was_given_again_is_asked_for_again(self):
        def again():
            commute_consent.withdraw(self.worker)
            commute_consent.grant(self.worker, commute_consent.POLICY_VERSION)

        self.reconcile(self.later(again))
        self.assertFalse(commute_consent.is_valid(commute_consent.latest(self.worker)))

    def test_a_lost_consent_counts_as_withdrawn(self):
        self.reconcile(self.later(CommuteConsent.objects.all().delete))
        self.assertFalse(CommuteConsent.objects.filter(withdrawn_at=None).exists())

    def test_a_consent_only_in_the_source_is_not_taken_over(self):
        commute_consent.withdraw(self.worker)
        later = self.later(lambda: commute_consent.grant(self.worker, commute_consent.POLICY_VERSION))
        self.assertEqual(self.did(self.reconcile(later)), {})
        self.assertFalse(commute_consent.is_valid(commute_consent.latest(self.worker)))

    def test_withdrawn_confirmations_are_gone_for_the_employer(self):
        later = self.later(lambda: commute_confirmations.withdraw(self.worker.pk, self.near.pk))
        self.reconcile(later)
        self.assertEqual(commute_confirmations.confirmed_workers(
            self.near, [self.worker.pk, self.other.pk], self.boss), {self.other.pk})
        self.assertDone(later)

    def test_a_moved_job_ends_its_confirmations_and_gets_its_later_place(self):
        def move():
            job = JobPost.objects.get(pk=self.near.pk)
            job.address, job.latitude = "Bhaktapur", Decimal("27.600000")
            job.save()

        later = self.later(move)
        plan = self.reconcile(later)
        self.assertEqual(set(self.did(plan)), {"move_job", "end_confirmation"})
        self.assertTrue(plan.is_settled)
        job = JobPost.objects.get(pk=self.near.pk)
        self.assertEqual((job.address, job.latitude), ("Bhaktapur", Decimal("27.600000")))
        self.assertFalse(CommuteConfirmation.objects.filter(invalidated_at=None).exists())
        self.assertDone(later)

    def test_everything_can_be_taken_as_withdrawn(self):
        later = self.later()
        plan = self.reconcile(later, assume_withdrawn=True)
        self.assertEqual({name: len(ids) for name, ids in self.did(plan).items()},
                         {"withdraw_consent": 2, "remove_confirmation": 2})
        self.assertDone(later, assume_withdrawn=True)

    # Accounts

    def test_an_account_deleted_in_the_administration_is_deleted_again(self):
        def delete():
            self.log_deletion(User, self.worker.user_id)
            User.objects.get(pk=self.worker.user_id).delete()

        later = self.later(delete)
        plan = self.reconcile(later)
        self.assertEqual((self.did(plan)["delete_account"], plan.is_settled), ([self.worker.user_id], True))
        self.assertFalse(User.objects.filter(pk=self.worker.user_id).exists())
        self.assertFalse(WorkerProfile.objects.filter(pk=self.worker.pk).exists())
        self.assertDone(later)

    def test_a_missing_account_is_blocked_and_stays_open(self):
        later = self.later(lambda: User.objects.get(pk=self.worker.user_id).delete())
        plan = self.reconcile(later)
        self.assertEqual(plan.open[recovery.ACCOUNTS], [("user", self.worker.user_id, "missing in the source")])
        user = User.objects.get(pk=self.worker.user_id)
        self.assertFalse(user.is_active)
        self.assertFalse(self.client.login(username=user.username, password="x"))
        again = recovery.make_plan(recovery.read_state(), later)
        self.assertEqual((self.did(again), again.is_settled), ({}, False))

    def test_a_record_settles_a_missing_account(self):
        later = self.later(lambda: User.objects.get(pk=self.worker.user_id).delete())
        for said, settled, actions in (
            ({"accounts": {self.worker.user_id: "kept"}}, False, set()),
            ({"accounts": {self.worker.user_id: "kept"}, "locations": {self.worker.user_id: "kept"}}, True, set()),
            ({"accounts": {self.worker.user_id: "kept"}, "locations": {self.worker.user_id: "removed"}}, True,
             {"clear_worker_place"}),
            ({"accounts": {self.worker.user_id: "deleted"}}, True, {"delete_account"}),
        ):
            with self.subTest(said), transaction.atomic():
                plan = self.reconcile(later, said)
                self.assertEqual((plan.is_settled, set(self.did(plan)) - {"withdraw_consent", "remove_confirmation"}),
                                 (settled, actions))
                transaction.set_rollback(True)

    def test_a_record_against_the_history_stays_open(self):
        def delete():
            self.log_deletion(User, self.worker.user_id)
            User.objects.get(pk=self.worker.user_id).delete()

        plan = self.reconcile(self.later(delete), {"accounts": {self.worker.user_id: "kept"}})
        self.assertEqual([item[1] for item in plan.open[recovery.ACCOUNTS]], [self.worker.user_id])
        self.assertFalse(User.objects.get(pk=self.worker.user_id).is_active)

    def test_a_recorded_deletion_counts_although_the_source_has_the_account(self):
        plan = self.reconcile(self.later(), {"accounts": {self.worker.user_id: "deleted"}})
        self.assertEqual(self.did(plan), {"delete_account": [self.worker.user_id]})
        self.assertTrue(plan.is_settled)

    def test_an_id_with_another_account_is_not_the_same_person(self):
        later = self.later()
        later.tables["users"][self.worker.user_id]["date_joined"] = timezone.now()
        plan = self.reconcile(later)
        self.assertEqual(plan.open[recovery.ACCOUNTS],
                         [("user", self.worker.user_id, "another account has this ID in the source")])

    def test_an_account_that_was_blocked_later_is_blocked(self):
        later = self.later(lambda: User.objects.filter(pk=self.worker.user_id).update(is_active=False))
        self.assertEqual(self.did(self.reconcile(later)), {"block_account": [self.worker.user_id]})

    def test_a_deleted_profile(self):
        later = self.later(lambda: WorkerProfile.objects.get(pk=self.worker.pk).delete())
        with transaction.atomic():
            plan = self.reconcile(later)
            self.assertEqual(plan.open[recovery.ACCOUNTS],
                             [("user", self.worker.user_id, "its worker profile is missing in the source")])
            self.assertFalse(User.objects.get(pk=self.worker.user_id).is_active)
            transaction.set_rollback(True)
        for source in (later, self.later()):  # a record counts more than what is still there
            with transaction.atomic():
                plan = self.reconcile(source, {"accounts": {self.worker.user_id: "profile_deleted"}})
                self.assertTrue(plan.is_settled)
                self.assertFalse(WorkerProfile.objects.filter(pk=self.worker.pk).exists())
                self.assertTrue(User.objects.get(pk=self.worker.user_id).is_active)
                transaction.set_rollback(True)

    def replace_profile(self, row, **changes):
        """The profile was deleted and a new one made, with the same values: same account, same place."""

        model = type(row)
        old = model.objects.get(pk=row.pk)
        old.delete()
        model.objects.create(user_id=old.user_id, address=old.address, latitude=old.latitude, longitude=old.longitude,
                             **changes)

    def test_a_replaced_profile_does_not_stand_for_the_restored_one(self):
        spare = EmployerProfile.objects.create(user=User.objects.create_user(
            "spare", password="x", role=User.Role.EMPLOYER, phone_number="9811111111"), address="Thimi")
        for kind, row in (("worker", self.worker), ("employer", spare), ("employer", self.company)):
            model, user = type(row), row.user_id
            unlogged = self.later(lambda: self.replace_profile(row))
            logged = self.later(lambda: self.log_deletion(model, row.pk), lambda: self.replace_profile(row))
            for said in (None, "kept"):
                records = {"accounts": {user: said}} if said else {}
                with self.subTest(kind=kind, user=user, said=said), transaction.atomic():
                    plan = self.reconcile(unlogged, records)
                    self.assertIn(("user", user, f"its {kind} profile was replaced by a new one in the source"),
                                  plan.open[recovery.ACCOUNTS])
                    self.assertIn(("user", user, f"another {kind} profile in the source"), plan.open[recovery.LOCATIONS])
                    self.assertFalse(User.objects.get(pk=user).is_active)
                    self.assertTrue(model.objects.filter(pk=row.pk).exists())
                    transaction.set_rollback(True)
            with self.subTest(kind=kind, user=user, said="kept, against the history"), transaction.atomic():
                plan = self.reconcile(logged, {"accounts": {user: "kept"}})
                self.assertIn(user, [item[1] for item in plan.open[recovery.ACCOUNTS]])
                transaction.set_rollback(True)
            for later, records in ((logged, {}), (unlogged, {"accounts": {user: "profile_deleted"}})):
                with self.subTest(kind=kind, user=user, records=records), transaction.atomic():
                    plan = self.reconcile(later, records)
                    self.assertTrue(plan.is_settled)
                    self.assertFalse(model.objects.filter(user=user).exists())
                    self.assertTrue(User.objects.get(pk=user).is_active)
                    self.assertDone(later)
                    transaction.set_rollback(True)

    def test_the_same_number_is_not_enough_for_the_same_profile(self):
        later = self.later()
        later.tables["workers"][self.worker.pk]["created_at"] = timezone.now()
        self.assertEqual(self.reconcile(later).open[recovery.ACCOUNTS],
                         [("user", self.worker.user_id, "its worker profile was replaced by a new one in the source")])

    def test_a_missing_profile_that_was_recorded_as_kept_against_the_history_stays_open(self):
        later = self.later(lambda: self.log_deletion(WorkerProfile, self.worker.pk),
                           lambda: WorkerProfile.objects.get(pk=self.worker.pk).delete())
        plan = self.reconcile(later, {"accounts": {self.worker.user_id: "kept"}})
        self.assertEqual([item[1] for item in plan.open[recovery.ACCOUNTS]], [self.worker.user_id])

    def test_a_profile_that_is_there_and_deleted_at_once_stays_open(self):
        plan = self.reconcile(self.later(lambda: self.log_deletion(WorkerProfile, self.worker.pk)))
        self.assertEqual([item[1] for item in plan.open[recovery.ACCOUNTS]], [self.worker.user_id])
        self.assertTrue(WorkerProfile.objects.filter(pk=self.worker.pk).exists())

    def test_a_missing_employer_hides_the_jobs(self):
        later = self.later(lambda: User.objects.get(pk=self.boss.pk).delete())
        plan = self.reconcile(later)
        self.assertEqual([item[:2] for item in plan.open[recovery.ACCOUNTS]], [("user", self.boss.pk)])
        self.assertEqual(self.client.get("/api/jobs/browse/").json(), [])

    # Places

    def test_places_are_removed_also_if_the_accounts_cannot_be_read(self):
        later = self.later(lambda: WorkerProfile.objects.filter(pk=self.worker.pk).update(latitude=None, longitude=None))
        later.tables["users"] = None
        plan = self.reconcile(later)
        self.assertEqual(self.did(plan), {"clear_worker_place": [self.worker.pk]})
        self.assertEqual({item[1] for item in plan.open[recovery.ACCOUNTS]}, set(recovery.read_state().tables["users"]))

    def test_removed_and_changed_places_are_removed(self):
        for new in ({"latitude": None, "longitude": None, "address": ""},
                    {"latitude": KATHMANDU[0], "longitude": KATHMANDU[1], "address": "Kirtipur"}):
            for model, row, action in ((WorkerProfile, self.worker, "clear_worker_place"),
                                       (EmployerProfile, self.boss.employer_profile, "clear_employer_place")):
                if model is EmployerProfile and new["latitude"]:
                    new = {**new, "latitude": Decimal("27.650000")}
                with self.subTest(new=new, model=model), transaction.atomic():
                    later = self.later(lambda: model.objects.filter(pk=row.pk).update(**new))
                    plan = self.reconcile(later)
                    self.assertEqual((self.did(plan), plan.is_settled), ({action: [row.pk]}, True))
                    row = model.objects.get(pk=row.pk)
                    self.assertEqual((row.address, row.latitude, row.longitude), ("", None, None))
                    self.assertDone(later)
                    transaction.set_rollback(True)

    def test_only_what_was_changed_is_removed(self):
        self.reconcile(self.later(lambda: WorkerProfile.objects.filter(pk=self.worker.pk).update(address="")))
        worker = WorkerProfile.objects.get(pk=self.worker.pk)
        self.assertEqual((worker.address, worker.latitude), ("", self.worker.latitude))

    def test_a_missing_job_is_closed_and_open_until_it_is_settled(self):
        later = self.later(JobPost.objects.get(pk=self.far.pk).delete)
        with transaction.atomic():
            plan = self.reconcile(later)
            self.assertEqual(plan.open[recovery.LOCATIONS], [("job", self.far.pk, "missing in the source")])
            self.assertEqual(JobPost.objects.get(pk=self.far.pk).status, "CLOSED")
            transaction.set_rollback(True)
        for said, settled, status in (("deleted", True, None), ("closed", True, "CLOSED"), ("active", True, "ACTIVE"),
                                      ("kept", False, "ACTIVE")):  # kept, but perhaps closed later
            with self.subTest(said), transaction.atomic():
                plan = self.reconcile(later, {"jobs": {self.far.pk: said}})
                self.assertEqual(plan.is_settled, settled)
                self.assertEqual(JobPost.objects.filter(pk=self.far.pk).values_list("status", flat=True).first(), status)
                transaction.set_rollback(True)

    # The status of jobs

    def test_a_job_that_was_closed_later_is_closed_again(self):
        def close():
            job = JobPost.objects.get(pk=self.far.pk)
            job.status, job.address = "CLOSED", "Bhaktapur"
            job.save()

        later = self.later(close)
        for said in (None, "kept", "closed"):
            with self.subTest(said), transaction.atomic():
                plan = self.reconcile(later, {"jobs": {self.far.pk: said}} if said else {})
                self.assertEqual((self.did(plan), plan.is_settled),
                                 ({"close_job": [self.far.pk], "move_job": [self.far.pk]}, True))
                self.assertEqual(JobPost.objects.get(pk=self.far.pk).status, "CLOSED")
                self.assertNotIn(self.far.pk, [job["id"] for job in self.client.get("/api/jobs/browse/").json()])
                self.assertEqual(JobPost.objects.get(pk=self.near.pk).status, "ACTIVE")
                self.assertDone(later)
                transaction.set_rollback(True)
        plan = self.reconcile(later, {"jobs": {self.far.pk: "active"}})  # against the source
        self.assertEqual(plan.open[recovery.LOCATIONS], [("job", self.far.pk, "recorded as active, but closed in the source")])
        self.assertEqual(JobPost.objects.get(pk=self.far.pk).status, "CLOSED")

    def test_a_recorded_closure_counts_although_the_source_has_the_job_active(self):
        self.reconcile(self.later(), {"jobs": {self.far.pk: "closed"}})
        self.assertEqual(JobPost.objects.get(pk=self.far.pk).status, "CLOSED")

    def test_a_closed_job_is_never_opened(self):
        JobPost.objects.filter(pk=self.far.pk).update(status="CLOSED")
        later = self.later(lambda: JobPost.objects.filter(pk=self.far.pk).update(status="ACTIVE"))
        for source, records in ((later, {}), (later, {"jobs": {self.far.pk: "active"}}),
                                (None, {"jobs": {self.far.pk: "active"}})):
            with self.subTest(records):
                plan = self.reconcile(source, records)
                self.assertEqual(plan.not_reopened, [self.far.pk] if source else [])
                self.assertEqual(JobPost.objects.get(pk=self.far.pk).status, "CLOSED")

    def test_without_a_source_the_status_must_be_stated(self):
        for said, is_open, status in (("kept", True, "ACTIVE"), ("active", False, "ACTIVE"), ("closed", False, "CLOSED")):
            with self.subTest(said), transaction.atomic():
                plan = self.reconcile(None, {"jobs": {self.far.pk: said}})
                self.assertEqual(any(item[:2] == ("job", self.far.pk) for item in plan.open[recovery.LOCATIONS]), is_open)
                self.assertEqual(JobPost.objects.get(pk=self.far.pk).status, status)
                transaction.set_rollback(True)

    def test_a_job_deleted_in_the_administration_is_deleted_again(self):
        later = self.later(lambda: self.log_deletion(JobPost, self.far.pk), JobPost.objects.get(pk=self.far.pk).delete)
        plan = self.reconcile(later)
        self.assertEqual((self.did(plan), plan.is_settled), ({"delete_job": [self.far.pk]}, True))

    # Missing information

    def test_without_a_source_nobody_is_blocked_but_everything_is_open(self):
        plan = self.reconcile(None)
        self.assertEqual({name: len(ids) for name, ids in self.did(plan).items()},
                         {"withdraw_consent": 2, "remove_confirmation": 2})
        self.assertEqual(len(plan.open[recovery.ACCOUNTS]), User.objects.count())

    def test_a_person_can_state_that_the_record_is_complete(self):
        records = {"accounts": {self.worker.user_id: "deleted"}, "locations": {self.other.user_id: "removed"},
                   "complete": ["accounts", "locations", "jobs"]}
        plan = self.reconcile(None, records)
        self.assertTrue(plan.is_settled)
        self.assertFalse(User.objects.filter(pk=self.worker.user_id).exists())
        self.assertIsNone(WorkerProfile.objects.get(pk=self.other.pk).latitude)
        plan = recovery.make_plan(recovery.read_state(), None, recovery.check_records(
            {"complete": ["accounts"]}, recovery.read_state()))
        self.assertEqual(plan.open[recovery.ACCOUNTS], [])
        self.assertTrue(plan.open[recovery.LOCATIONS])

    def test_a_complete_record_does_not_explain_a_missing_row(self):
        later = self.later(lambda: User.objects.get(pk=self.worker.user_id).delete())
        plan = self.reconcile(later, {"complete": ["accounts", "locations", "jobs"]})
        self.assertFalse(plan.is_settled)

    def test_an_empty_or_unreadable_table_is_no_evidence(self):
        for lost in ({}, None):
            for table, category in (("users", recovery.ACCOUNTS), ("workers", recovery.LOCATIONS),
                                    ("jobs", recovery.LOCATIONS)):
                with self.subTest(table=table, lost=lost), transaction.atomic():
                    later = self.later()
                    later.tables[table] = lost
                    plan = self.reconcile(later)
                    self.assertEqual((plan.unreadable, self.did(plan)), ([table], {}))
                    self.assertTrue(plan.open[category])
                    transaction.set_rollback(True)

    def test_another_installation_is_refused(self):
        later = self.later()
        for row in later.tables["users"].values():
            row["date_joined"] = timezone.now()
        with self.assertRaises(recovery.SourceError):
            recovery.make_plan(recovery.read_state(), later)

    def test_employers_who_lost_their_verification_are_only_named(self):
        later = self.later(lambda: EmployerProfile.objects.filter(pk=self.company.pk).update(verification_status="REJECTED"))
        plan = self.reconcile(later)
        self.assertEqual((plan.unverified_since, self.did(plan)), ([self.company.pk], {}))

    def test_a_failure_changes_nothing(self):
        plan = recovery.make_plan(recovery.read_state(), None)
        plan.actions["move_job"][self.near.pk] = {"address": None}
        with self.assertRaises(Exception), transaction.atomic():
            recovery.apply(plan)
        self.assertEqual(CommuteConsent.objects.filter(withdrawn_at=None).count(), 2)

    def test_wrong_records_are_refused(self):
        restored = recovery.read_state()
        for records in ([], {"account": {}}, {"accounts": []}, {"accounts": {"999999": "deleted"}},
                        {"accounts": {"x": "deleted"}}, {"accounts": {str(self.boss.pk): "delete"}},
                        {"accounts": {str(self.boss.pk): ["deleted"]}}, {"jobs": {str(self.near.pk): "removed"}},
                        {"complete": "accounts"}, {"complete": ["everything"]}):
            with self.subTest(records), self.assertRaises(recovery.RecordError):
                recovery.check_records(records, restored)


class CommandTests(Setup, TestCase):
    def run_command(self, *arguments, code=None):
        output = StringIO()
        if code is None:
            call_command("reconcile_restored_database", *arguments, stdout=output)
        else:
            with self.assertRaises(CommandError) as caught:
                call_command("reconcile_restored_database", *arguments, stdout=output)
            self.assertEqual(caught.exception.returncode, code)
            output.write(str(caught.exception))
        return output.getvalue()

    def record(self, **sections):
        file = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        self.addCleanup(Path(file.name).unlink)
        with file:
            json.dump(sections, file)
        return file.name

    def test_a_report_changes_nothing_and_shows_no_personal_data(self):
        before = recovery.read_state()
        text = self.run_command("--no-source", code=3)
        self.assertEqual(recovery.read_state(), before)
        for part in ("Nothing was changed", "NOT RECONCILED", "THE WHOLE BACKEND", "THE SERVICE STAYS CLOSED"):
            self.assertIn(part, text)
        for private in ("Patan", "85.3", self.boss.username, self.worker.user.phone_number):
            self.assertNotIn(private, text)

    def test_apply_needs_the_name_of_the_database(self):
        self.assertIn("Nothing was changed", self.run_command("--no-source", "--apply", "something", code=1))
        self.assertEqual(CommuteConsent.objects.filter(withdrawn_at=None).count(), 2)

    def test_apply_with_a_complete_record_still_does_not_open_anything(self):
        file = self.record(complete=["accounts", "locations", "jobs"], accounts={
            self.worker.user_id: "deleted", self.other.user_id: "profile_deleted"})
        text = self.run_command("--no-source", "--records", file, "--apply", str(connection.settings_dict["NAME"]))
        self.assertIn("The changes were made", text)
        self.assertIn("names every deletion, removal and closed job of: accounts, jobs, locations", text)
        self.assertIn("THE SERVICE STAYS CLOSED", text)
        self.assertFalse(WorkerProfile.objects.exists())
        self.assertTrue(User.objects.filter(pk=self.other.user_id).exists())

    def test_refusals(self):
        for flags in ({"ROAD_MATCHING_ENABLED": True}, {"GEOAPIFY_ROUTING": {"ENABLED": True}}):
            with self.subTest(flags), override_settings(**flags):
                self.assertIn("False first", self.run_command("--no-source", code=1))
        self.assertIn("not usable", self.run_command("--no-source", "--records", self.record(x={}), code=1))
        self.assertIn("cannot be read", self.run_command("--no-source", "--records", "/nowhere/x", code=1))

    @skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
    def test_the_source_must_be_another_database_that_exists(self):
        same = str(connection.settings_dict["NAME"])
        # Django lets tests connect only to the databases that they name.
        with patch.object(type(self), "databases", {"default", "recovery_source"}):
            self.assertIn("restored database itself", self.run_command("--source-name", same, code=1))
            self.assertIn("cannot be opened", self.run_command("--source-name", "no_such_database_here", code=1))
