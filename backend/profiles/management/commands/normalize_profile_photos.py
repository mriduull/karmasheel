"""Convert photos stored before uploads were re-encoded.

Reports only, unless ``--apply`` is given. Safe to repeat and to interrupt: each
photo is converted on its own, and the original is removed only after its
profile points to the new file. Uploads and stored photos have the same limits, so
a photo that is too large to decode safely is reported and left unchanged.
"""

import posixpath

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from profiles.models import WorkerProfile
from profiles.photo_storage import discard_rolled_back_photos
from profiles.photos import (
    MAX_PHOTO_BYTES,
    InvalidPhoto,
    PhotoProcessingBusy,
    is_generated_photo_name,
    is_normalized_photo,
    make_photo_file,
    normalize_photo,
)


def replace_photo_if_unchanged(pk, old_name, data):
    """Point the profile to a new file unless its photo changed meanwhile."""

    with discard_rolled_back_photos(WorkerProfile), transaction.atomic():
        profile = WorkerProfile.objects.select_for_update().filter(pk=pk).first()
        if profile is None or profile.profile_photo.name != old_name:
            return False
        profile.profile_photo = make_photo_file(data)
        profile.save(update_fields=["profile_photo"])
    return True


class Command(BaseCommand):
    help = (
        "Convert stored profile photos to small JPEGs without private metadata. "
        "Reports only, unless --apply is given."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Convert photos and permanently delete the originals.",
        )

    def handle(self, *args, apply, **options):
        storage = WorkerProfile._meta.get_field("profile_photo").storage
        # Listed before the profiles are read, so that a photo uploaded while
        # this runs is not mistaken for an unused file.
        stored_files = self.stored_files(storage)
        counts = {"clean": 0, "convert": 0, "changed": 0, "unreadable": 0, "missing": 0}

        photos = (
            WorkerProfile.objects.exclude(profile_photo="")
            .exclude(profile_photo=None)
            .order_by("pk")
            .values_list("pk", "profile_photo")
        )
        for pk, name in photos.iterator():
            outcome, detail = self.process(storage, pk, name, apply)
            counts[outcome] += 1
            if detail:
                self.stdout.write(f"Profile {pk}: {detail}")

        used = set(photos.values_list("profile_photo", flat=True))
        unused = [name for name in stored_files if name not in used]
        # Converted originals are gone by now.
        unused = [name for name in unused if storage.exists(name)]
        for name in unused:
            self.stdout.write(f"Unused file: {name}")

        self.stdout.write(
            f"{counts['clean']} already clean, "
            f"{counts['convert']} {'converted' if apply else 'to convert'}, "
            f"{counts['changed']} changed meanwhile, "
            f"{counts['unreadable']} not convertible, "
            f"{counts['missing']} missing files, "
            f"{len(unused)} unused files."
        )
        if not apply:
            self.stdout.write("Nothing was changed. Use --apply to convert photos.")

    def process(self, storage, pk, name, apply):
        try:
            with storage.open(name, "rb") as stored:
                # One byte over the limit is enough to refuse the file.
                data = stored.read(MAX_PHOTO_BYTES + 1)
        except OSError:
            return "missing", "the photo file is missing"

        if is_normalized_photo(data) and is_generated_photo_name(name):
            return "clean", None
        try:
            clean = normalize_photo(data)
        except InvalidPhoto as exc:
            return "unreadable", f"left unchanged. {exc}"
        except PhotoProcessingBusy:
            raise CommandError("Other photos are being processed. Run this again later.")

        if apply and not replace_photo_if_unchanged(pk, name, clean):
            return "changed", None
        return "convert", None

    @staticmethod
    def stored_files(storage):
        folder = WorkerProfile._meta.get_field("profile_photo").upload_to.rstrip("/")
        try:
            _, files = storage.listdir(folder)
        except FileNotFoundError:
            return []
        return [posixpath.join(folder, name) for name in sorted(files)]
