"""Stored photo files must stay in step with the database."""

import contextlib
import tempfile
import threading
from io import BytesIO, StringIO
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import (
    DatabaseError,
    IntegrityError,
    InterfaceError,
    OperationalError,
    connection,
    connections,
    models,
    transaction,
)
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient

from .management.commands.normalize_profile_photos import replace_photo_if_unchanged
from .models import WorkerProfile
from .photo_storage import delete_unused_photo, discard_rolled_back_photos
from .photos import MAX_PHOTO_BYTES, is_normalized_photo, make_photo_file, normalize_photo

FOLDER = "worker_profile_photos"


def png(color="blue", size=(20, 10)):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def after_saving(action):
    """Do something after each profile save, still inside the caller's transaction."""

    original = WorkerProfile.save

    def save(self, *args, **kwargs):
        original(self, *args, **kwargs)
        action()

    return patch.object(WorkerProfile, "save", save)


def fail():
    raise DatabaseError


def roll_back():
    """Roll back without an exception."""

    transaction.set_rollback(True)


class PhotoStorageTestsBase(TransactionTestCase):
    """Real commits and rollbacks, because file cleanup depends on them."""

    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings_override = override_settings(MEDIA_ROOT=media.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.folder = Path(media.name) / FOLDER
        self.profile = self.make_profile("storage-worker", "9811111111")

    def make_profile(self, username, phone):
        user = get_user_model().objects.create_user(
            username=username, phone_number=phone, password="x", role="WORKER"
        )
        return WorkerProfile.objects.create(user=user)

    def files(self):
        if not self.folder.exists():
            return set()
        return {f"{FOLDER}/{path.name}" for path in self.folder.iterdir()}

    def stored_name(self, profile=None):
        pk = (profile or self.profile).pk
        return WorkerProfile.objects.values_list("profile_photo", flat=True).get(pk=pk)

    def give_photo(self, profile=None, color="blue"):
        profile = profile or self.profile
        profile.profile_photo = make_photo_file(normalize_photo(png(color)))
        profile.save()
        return profile.profile_photo.name

    def assert_only_file(self, name):
        self.assertEqual(self.files(), {name})
        self.assertEqual(self.stored_name(), name)


class ApiPhotoStorageTests(PhotoStorageTestsBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.profile.user)
        self.url = reverse("profiles:worker_me")

    def send(self, color="blue"):
        return self.client.patch(
            self.url,
            {
                "profile_photo": SimpleUploadedFile(
                    "Ramesh home.png", png(color), "image/png"
                )
            },
            format="multipart",
        )

    def test_replacing_clearing_and_deleting_leave_no_files(self):
        self.assertEqual(self.send("blue").status_code, 200)
        first = self.stored_name()
        self.assert_only_file(first)
        self.assertNotIn("Ramesh", first)

        self.assertEqual(self.send("red").status_code, 200)
        second = self.stored_name()
        self.assertNotEqual(first, second)
        self.assert_only_file(second)

        response = self.client.patch(self.url, {"address": "Pokhara"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assert_only_file(second)

        response = self.client.patch(self.url, {"profile_photo": None}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.files(), set())

        self.send()
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertEqual(self.files(), set())

    def test_refused_photo_keeps_the_current_one(self):
        self.send()
        name = self.stored_name()
        response = self.client.patch(
            self.url,
            {"profile_photo": SimpleUploadedFile("a.png", b"junk", "image/png")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assert_only_file(name)


    def test_failed_upload_leaves_no_file(self):
        """The first photo, a replacement, and the photo of a new profile."""

        for method in ("_do_update", "_do_insert"):
            if method == "_do_insert":
                self.profile.delete()
            for old in ("", "blue") if method == "_do_update" else ("",):
                with self.subTest(method=method, old=old):
                    name = self.give_photo(color=old) if old else ""
                    send = self.client.post if method == "_do_insert" else self.client.patch
                    photo = SimpleUploadedFile("a.png", png("red"), "image/png")
                    with (
                        patch.object(models.Model, method, side_effect=DatabaseError),
                        self.assertRaises(DatabaseError),
                    ):
                        send(self.url, {"profile_photo": photo}, format="multipart")
                    self.assertEqual(self.files(), {name} - {""})
                    if method == "_do_insert":
                        self.assertFalse(WorkerProfile.objects.exists())
                    else:
                        self.assertEqual(self.stored_name() or "", name)

    def test_failure_after_the_photo_is_saved_restores_the_old_photo(self):
        """Profile and skills are saved in one transaction, so all of it rolls back."""

        old = self.give_photo()
        with after_saving(fail), self.assertRaises(DatabaseError):
            self.send("red")
        self.assert_only_file(old)

    def test_failed_skill_update_discards_the_new_photo(self):
        old = self.give_photo()
        with (
            patch("profiles.serializers.record_skill_for_review", side_effect=DatabaseError),
            self.assertRaises(DatabaseError),
        ):
            self.client.patch(
                self.url,
                {
                    "profile_photo": SimpleUploadedFile("a.png", png("red"), "image/png"),
                    "skill_review_input": ["tile work"],
                },
                format="multipart",
            )
        self.assert_only_file(old)

    def test_a_request_inside_another_transaction_is_refused(self):
        """Such as with ATOMIC_REQUESTS, where a later rollback could not be cleaned up."""

        old = self.give_photo()
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.send("red")
        self.assert_only_file(old)


class RollbackTests(PhotoStorageTestsBase):
    """Transactions inside ``discard_rolled_back_photos``."""

    def test_committed_replacements_keep_only_the_last_photo(self):
        self.give_photo()
        with discard_rolled_back_photos(WorkerProfile), transaction.atomic():
            self.give_photo(color="red")
            new = self.give_photo(color="green")
            self.assertEqual(len(self.files()), 3)
        self.assert_only_file(new)

    def test_outer_rollback_removes_every_new_file(self):
        old = self.give_photo()
        with (
            self.assertRaises(ZeroDivisionError),
            discard_rolled_back_photos(WorkerProfile),
            transaction.atomic(),
        ):
            with transaction.atomic():
                self.give_photo(color="red")
            self.give_photo(color="green")
            self.assertEqual(len(self.files()), 3)
            1 / 0
        self.assert_only_file(old)

    def test_explicit_rollback_removes_the_new_file(self):
        old = self.give_photo()
        with discard_rolled_back_photos(WorkerProfile), transaction.atomic():
            self.give_photo(color="red")
            roll_back()
        self.assert_only_file(old)

    def test_rolled_back_creation_leaves_nothing(self):
        user = get_user_model().objects.create_user(
            username="new-worker", phone_number="9811111113", password="x", role="WORKER"
        )
        photo = make_photo_file(normalize_photo(png()))
        with discard_rolled_back_photos(WorkerProfile), transaction.atomic():
            WorkerProfile.objects.create(user=user, profile_photo=photo)
            self.assertEqual(len(self.files()), 1)
            roll_back()
        self.assertFalse(WorkerProfile.objects.filter(user=user).exists())
        self.assertEqual(self.files(), set())

    def test_rolled_back_savepoint_in_a_committed_transaction(self):
        self.give_photo()
        with discard_rolled_back_photos(WorkerProfile), transaction.atomic():
            kept = self.give_photo(color="red")
            for undo in (roll_back, fail):
                with contextlib.suppress(DatabaseError), transaction.atomic():
                    self.give_photo(color="green")
                    undo()
        self.assert_only_file(kept)

    def test_a_new_file_that_another_profile_uses_is_kept(self):
        old = self.give_photo()
        other = self.make_profile("other-worker", "9811111112")
        with discard_rolled_back_photos(WorkerProfile):
            with transaction.atomic():
                shared = self.give_photo(color="red")
                roll_back()
            WorkerProfile.objects.filter(pk=other.pk).update(profile_photo=shared)
        self.assertEqual(self.stored_name(), old)
        self.assertEqual(self.stored_name(other), shared)
        self.assertEqual(self.files(), {old, shared})

    def test_must_be_outside_every_transaction(self):
        old = self.give_photo()
        with self.assertRaises(RuntimeError), transaction.atomic():
            with discard_rolled_back_photos(WorkerProfile):
                self.give_photo(color="red")
        self.assert_only_file(old)

    def lose_the_answer(self, becomes_visible):
        """Simulates a connection that is lost during a commit.

        The commit succeeds at once, or becomes visible only later, after any
        cleanup. ``connection.commit`` is replaced; no real connection is lost.
        """

        commit = connection.commit

        def replacement():
            if becomes_visible == "at once":
                commit()
            raise OperationalError("connection lost")

        return patch.object(connection, "commit", replacement)

    def test_uncertain_commit_keeps_both_photos(self):
        """A single save, and one inside the block, as in the admin and the command."""

        for block in (contextlib.nullcontext, lambda: discard_rolled_back_photos(WorkerProfile)):
            for becomes_visible in ("at once", "later"):
                with self.subTest(block=block, becomes_visible=becomes_visible):
                    old = self.give_photo()
                    before = self.files()
                    with (
                        self.lose_the_answer(becomes_visible),
                        self.assertLogs("profiles.photo_storage", "ERROR"),
                        self.assertRaises(OperationalError),
                        block(),
                    ):
                        self.give_photo(color="red")
                    (new,) = self.files() - before
                    if becomes_visible == "later":
                        self.assertEqual(self.stored_name(), old)
                        WorkerProfile.objects.filter(pk=self.profile.pk).update(profile_photo=new)
                    self.assertEqual(self.stored_name(), new)
                    self.assertIn(old, self.files())
                    self.profile.refresh_from_db()

    def test_uncertain_commit_in_the_command_keeps_both_photos(self):
        old = self.give_photo()
        with self.lose_the_answer("later"), self.assertRaises(OperationalError):
            replace_photo_if_unchanged(self.profile.pk, old, normalize_photo(png("red")))
        self.assertEqual(len(self.files()), 2)
        self.assertIn(old, self.files())

    @skipUnless(connection.vendor == "postgresql", "Ends a PostgreSQL session")
    def test_connection_really_lost_before_the_commit_keeps_both_photos(self):
        """Not simulated: the server ends the session, so the commit gets no answer.

        The change was in fact rolled back, which the application cannot know. The
        new file is then unused, which is the accepted cost.
        """

        old = self.give_photo()
        commit = connection.commit
        other = connection.copy()

        def end_session_and_commit():
            pid = connection.connection.info.backend_pid
            with other.cursor() as cursor:
                cursor.execute("SELECT pg_terminate_backend(%s, 5000)", [pid])
            commit()

        try:
            with (
                patch.object(connection, "commit", end_session_and_commit),
                self.assertLogs("profiles.photo_storage", "ERROR"),
                self.assertRaises(OperationalError),
            ):
                self.give_photo(color="red")
        finally:
            other.close()
        self.assertEqual(self.stored_name(), old)
        self.assertEqual(len(self.files()), 2)

    def test_interrupted_commit_keeps_the_new_photo(self):
        """The process is told to stop just after the commit."""

        self.give_photo()
        commit = connection.commit

        def commit_and_stop():
            commit()
            raise KeyboardInterrupt

        with (
            patch.object(connection, "commit", commit_and_stop),
            self.assertLogs("profiles.photo_storage", "ERROR"),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.give_photo(color="red")
        self.assert_only_file(self.stored_name())

    def test_commit_that_the_database_refuses_is_a_rollback(self):
        old = self.give_photo()
        for block in (contextlib.nullcontext, lambda: discard_rolled_back_photos(WorkerProfile)):
            with (
                self.subTest(block=block),
                patch.object(connection, "commit", side_effect=IntegrityError),
                self.assertRaises(IntegrityError),
                block(),
            ):
                self.give_photo(color="red")
            self.assert_only_file(old)

    def test_lost_connection_before_the_commit_is_a_rollback(self):
        old = self.give_photo()
        with self.assertRaises(OperationalError), discard_rolled_back_photos(WorkerProfile):
            self.give_photo(color="red")
            raise OperationalError
        self.assert_only_file(old)

    def test_failed_check_keeps_the_file_and_the_original_error(self):
        old = self.give_photo()
        for error in (DatabaseError, InterfaceError):
            with (
                self.subTest(error),
                patch.object(WorkerProfile._base_manager, "using", side_effect=error),
                self.assertLogs("profiles.photo_storage", "ERROR"),
            ):
                delete_unused_photo(WorkerProfile, old, "default")
            self.assert_only_file(old)

    def test_without_the_block_the_command_lists_the_unused_file(self):
        """The known limit of saving a photo in any other transaction."""

        old = self.give_photo()
        with transaction.atomic():
            new = self.give_photo(color="red")
            roll_back()
        self.assertEqual(self.stored_name(), old)
        self.assertEqual(self.files(), {old, new})
        output = StringIO()
        call_command("normalize_profile_photos", stdout=output)
        self.assertIn(f"Unused file: {new}", output.getvalue())
        self.assertNotIn(f"Unused file: {old}", output.getvalue())


class ModelPhotoStorageTests(PhotoStorageTestsBase):
    def test_failed_save_removes_the_new_file_and_keeps_the_old(self):
        old = self.give_photo()
        self.profile.profile_photo = make_photo_file(normalize_photo(png("red")))
        files_during_save = []

        def fail(*args, **kwargs):
            files_during_save.append(self.files())
            raise DatabaseError

        # The new file is written before the row is updated.
        with (
            patch.object(models.Model, "_do_update", side_effect=fail),
            self.assertRaises(DatabaseError),
        ):
            self.profile.save()
        self.assertEqual(len(files_during_save[0]), 2)
        self.assert_only_file(old)

        # The same instance must not write the name of the removed file later.
        self.profile.address = "Pokhara"
        self.profile.save()
        self.assert_only_file(old)

    def test_rolled_back_replacement_keeps_the_old_file(self):
        old = self.give_photo()
        with self.assertRaises(ZeroDivisionError), transaction.atomic():
            self.give_photo(color="red")
            1 / 0
        self.assertEqual(self.stored_name(), old)
        self.assertIn(old, self.files())

    def test_old_file_stays_until_the_change_commits(self):
        old = self.give_photo()
        with transaction.atomic():
            new = self.give_photo(color="red")
            self.assertEqual(self.files(), {old, new})
        self.assert_only_file(new)

    def test_stale_instance_does_not_bring_back_a_replaced_photo(self):
        self.give_photo()
        stale = WorkerProfile.objects.get(pk=self.profile.pk)
        new = self.give_photo(color="red")
        stale.address = "Pokhara"
        stale.save()
        self.assertEqual(stale.profile_photo.name, new)
        self.assert_only_file(new)

    def test_stale_instance_can_still_replace_clear_or_delete(self):
        self.give_photo()
        stale = WorkerProfile.objects.get(pk=self.profile.pk)
        self.give_photo(color="red")
        self.assert_only_file(self.give_photo(stale, "green"))

        stale = WorkerProfile.objects.get(pk=self.profile.pk)
        self.give_photo(color="red")
        stale.profile_photo = None
        stale.save()
        self.assertEqual(self.files(), set())

        self.give_photo()
        stale = WorkerProfile.objects.get(pk=self.profile.pk)
        self.give_photo(color="red")
        stale.delete()
        self.assertEqual(self.files(), set())

    def test_file_shared_with_another_profile_is_kept(self):
        shared = self.give_photo()
        other = self.make_profile("other-worker", "9811111112")
        WorkerProfile.objects.filter(pk=other.pk).update(profile_photo=shared)
        self.give_photo(color="red")
        self.assertIn(shared, self.files())
        other.delete()
        self.assertEqual(self.files(), {self.stored_name()})

    def test_deferred_and_partial_saves_leave_the_photo_alone(self):
        name = self.give_photo()
        partial = WorkerProfile.objects.only("address").get(pk=self.profile.pk)
        partial.address = "Pokhara"
        partial.save()
        self.profile.save(update_fields=["address"])
        self.assert_only_file(name)

    def test_deleting_the_account_removes_the_photo(self):
        self.give_photo()
        self.profile.user.delete()
        self.assertEqual(self.files(), set())

    def test_storage_failure_during_cleanup_does_not_fail_the_request(self):
        self.give_photo()
        with (
            patch.object(FileSystemStorage, "delete", side_effect=OSError),
            self.assertLogs("profiles.photo_storage", "ERROR"),
        ):
            new = self.give_photo(color="red")
        self.assertEqual(self.stored_name(), new)

    @skipUnlessDBFeature("has_select_for_update")
    def test_concurrent_replacements_leave_one_file(self):
        self.replace_concurrently(lambda color: None)

    @skipUnlessDBFeature("has_select_for_update")
    def test_concurrent_replacements_and_rollbacks_leave_one_file(self):
        def finish(color):
            if color == "red":
                roll_back()
            if color == "green":
                fail()

        self.replace_concurrently(finish)

    @skipUnlessDBFeature("has_select_for_update")
    def test_waiting_stale_save_does_not_reuse_the_replaced_name(self):
        """The only way an application flow could write a name that is being deleted."""

        self.give_photo()
        stale = WorkerProfile.objects.get(pk=self.profile.pk)
        done = threading.Event()
        errors = []

        def save_stale():
            try:
                stale.address = "Pokhara"
                stale.save()
            except Exception as exc:
                errors.append(exc)
            finally:
                done.set()
                connections.close_all()

        thread = threading.Thread(target=save_stale)
        with discard_rolled_back_photos(WorkerProfile), transaction.atomic():
            new = self.give_photo(color="red")
            thread.start()
            self.assertFalse(done.wait(1))  # it waits for the row lock
        thread.join(30)
        self.assertEqual(errors, [])
        self.assert_only_file(new)
        self.assertEqual(WorkerProfile.objects.get(pk=self.profile.pk).address, "Pokhara")

    def replace_concurrently(self, finish):
        self.give_photo()
        barrier = threading.Barrier(4)
        errors = []

        def replace(color):
            try:
                profile = WorkerProfile.objects.get(pk=self.profile.pk)
                photo = make_photo_file(normalize_photo(png(color)))
                barrier.wait(30)
                with (
                    contextlib.suppress(DatabaseError),
                    discard_rolled_back_photos(WorkerProfile),
                    transaction.atomic(),
                ):
                    profile.profile_photo = photo
                    profile.save()
                    finish(color)
            except Exception as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=replace, args=(color,))
            for color in ("red", "green", "black", "white")
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(errors, [])
        self.assert_only_file(self.stored_name())


class AdminPhotoStorageTests(PhotoStorageTestsBase):
    def setUp(self):
        super().setUp()
        admin = get_user_model().objects.create_superuser(
            username="photo-admin", phone_number="9811111119", password="x"
        )
        self.client.force_login(admin)
        self.url = reverse("admin:profiles_workerprofile_change", args=[self.profile.pk])

    def post(self, **extra):
        return self.client.post(
            self.url,
            {
                "user": self.profile.user_id,
                "address": "Pokhara",
                "experience_years": 1,
                "transport_preference": "unspecified",
                **extra,
            },
        )

    def upload(self):
        return SimpleUploadedFile("staff photo.png", png("red"), "image/png")

    def test_staff_uploads_are_normalized_and_replace_the_old_file(self):
        old = self.give_photo()
        self.assertEqual(self.post(profile_photo=self.upload()).status_code, 302)
        name = self.stored_name()
        self.assertNotEqual(name, old)
        self.assert_only_file(name)
        self.assertTrue(is_normalized_photo((self.folder.parent / name).read_bytes()))

        self.assertEqual(self.post().status_code, 302)
        self.assert_only_file(name)
        self.post(**{"profile_photo-clear": "on"})
        self.assertEqual(self.files(), set())

    def test_failure_after_the_save_removes_the_new_file(self):
        old = self.give_photo()
        with (
            patch(
                "profiles.admin.WorkerProfileAdmin.log_change",
                side_effect=DatabaseError,
            ),
            self.assertRaises(DatabaseError),
        ):
            self.post(profile_photo=self.upload())
        self.assert_only_file(old)


    def test_rollback_without_an_exception_removes_the_new_file(self):
        old = self.give_photo()
        with patch(
            "profiles.admin.WorkerProfileAdmin.log_change",
            side_effect=lambda *args: roll_back(),
        ):
            self.post(profile_photo=self.upload())
        self.assert_only_file(old)


class NormalizeCommandTests(PhotoStorageTestsBase):
    def store_original(self, name="Ramesh home.png", data=None, profile=None):
        """A photo as it was stored before uploads were re-encoded."""

        profile = profile or self.profile
        stored = WorkerProfile._meta.get_field("profile_photo").storage.save(
            f"{FOLDER}/{name}", ContentFile(data or png())
        )
        WorkerProfile.objects.filter(pk=profile.pk).update(profile_photo=stored)
        return stored

    def run_command(self, *args):
        output = StringIO()
        call_command("normalize_profile_photos", *args, stdout=output)
        return output.getvalue()

    def test_reports_without_changing_anything_by_default(self):
        name = self.store_original()
        before = (self.folder.parent / name).read_bytes()
        output = self.run_command()
        self.assertIn("1 to convert", output)
        self.assertIn("Nothing was changed", output)
        self.assert_only_file(name)
        self.assertEqual((self.folder.parent / name).read_bytes(), before)

    def test_apply_converts_once(self):
        self.store_original()
        updated_at = WorkerProfile.objects.get(pk=self.profile.pk).updated_at
        self.assertIn("1 converted", self.run_command("--apply"))
        name = self.stored_name()
        self.assert_only_file(name)
        data = (self.folder.parent / name).read_bytes()
        self.assertTrue(is_normalized_photo(data))
        self.assertEqual(
            WorkerProfile.objects.get(pk=self.profile.pk).updated_at, updated_at
        )

        output = self.run_command("--apply")
        self.assertIn("1 already clean, 0 converted", output)
        self.assert_only_file(name)
        self.assertEqual((self.folder.parent / name).read_bytes(), data)

    def test_clean_photo_with_a_personal_name_is_renamed(self):
        self.store_original("ramesh.jpg", normalize_photo(png()))
        self.run_command("--apply")
        self.assertNotIn("ramesh", self.stored_name())

    def test_problems_are_reported_and_left_alone(self):
        broken = self.store_original("broken.png", b"not a photo")
        other = self.make_profile("missing-worker", "9811111112")
        WorkerProfile.objects.filter(pk=other.pk).update(
            profile_photo=f"{FOLDER}/gone.png"
        )
        (self.folder / "unused.png").write_bytes(png())
        output = self.run_command("--apply")
        self.assertIn(f"Profile {self.profile.pk}: left unchanged.", output)
        self.assertIn(f"Profile {other.pk}: the photo file is missing", output)
        self.assertIn(f"Unused file: {FOLDER}/unused.png", output)
        self.assertEqual(self.files(), {broken, f"{FOLDER}/unused.png"})

    def test_stored_photos_have_the_same_limits_as_uploads(self):
        def encode(image, image_format, **options):
            buffer = BytesIO()
            image.save(buffer, image_format, **options)
            return buffer.getvalue()

        cmyk = Image.new("CMYK", (3000, 2300))
        cases = {
            "large.webp": encode(Image.new("RGB", (2100, 2000)), "WEBP", method=0),
            "444.jpg": encode(
                Image.new("RGB", (3100, 3000)), "JPEG", progressive=True, subsampling=0
            ),
            "cmyk.jpg": encode(cmyk, "JPEG", progressive=True),
            "bytes.png": png() + b"\x00" * MAX_PHOTO_BYTES,
        }
        for name, data in cases.items():
            with (
                self.subTest(name),
                patch("PIL.ImageFile.ImageFile.load", side_effect=AssertionError) as load,
            ):
                stored = self.store_original(name, data)
                output = self.run_command("--apply")
                self.assertIn("1 not convertible", output)
                self.assertIn(f"Profile {self.profile.pk}: left unchanged.", output)
                self.assertEqual(self.stored_name(), stored)
                self.assertEqual((self.folder.parent / stored).read_bytes(), data)
                load.assert_not_called()

    def test_photo_replaced_meanwhile_is_not_overwritten(self):
        old = self.store_original()
        self.profile.refresh_from_db()
        new = self.give_photo(color="red")
        self.assertFalse(
            replace_photo_if_unchanged(self.profile.pk, old, normalize_photo(png()))
        )
        self.assert_only_file(new)

    def test_rolled_back_conversion_leaves_only_the_original(self):
        old = self.store_original()
        with after_saving(fail), self.assertRaises(DatabaseError):
            self.run_command("--apply")
        self.assert_only_file(old)
        with after_saving(roll_back):
            self.run_command("--apply")
        self.assert_only_file(old)
