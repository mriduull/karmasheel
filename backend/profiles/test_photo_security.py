"""Profile photos are untrusted files. All fixtures are built in memory."""

import struct
import tempfile
import zlib
from io import BytesIO
from unittest.mock import patch

from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APITestCase

from .models import WorkerProfile
from .photos import (
    MAX_PHOTO_BYTES,
    InvalidPhoto,
    detect_photo_format,
    is_normalized_photo,
    normalize_photo_upload,
    photo_decoding,
)

TYPES = {
    "JPEG": ("photo.jpg", "image/jpeg"),
    "PNG": ("photo.png", "image/png"),
    "WEBP": ("photo.webp", "image/webp"),
}


def picture(size=(64, 48), mode="RGB"):
    """A picture with varied content, so that truncating it loses pixels."""

    return Image.effect_noise(size, 60).convert(mode)


def encode(image, image_format, **options):
    buffer = BytesIO()
    image.save(buffer, format=image_format, **options)
    return buffer.getvalue()


def png_chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


def png_header(width, height):
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr)


def upload(data, name="photo.png", content_type="image/png"):
    return SimpleUploadedFile(name, data, content_type=content_type)


def jpeg_with_two_pictures():
    return encode(
        picture(), "MPO", save_all=True, append_images=[picture(size=(32, 24))]
    )


class PhotoUploadAPITests(APITestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings_override = override_settings(MEDIA_ROOT=media.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        self.user = get_user_model().objects.create_user(
            username="photo-worker",
            phone_number="9811111111",
            password="WorkerPassword123!",
            role="WORKER",
        )
        self.profile = WorkerProfile.objects.create(user=self.user)
        self.client.force_authenticate(self.user)
        self.url = reverse("profiles:worker_me")

    def send(self, data, name="photo.png", content_type="image/png"):
        return self.client.patch(
            self.url,
            {"profile_photo": upload(data, name, content_type)},
            format="multipart",
        )

    def assert_refused(self, response):
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(list(response.data), ["profile_photo", "localization"])
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.profile_photo)

    def test_valid_photos_are_stored_as_clean_jpegs(self):
        cases = {
            "jpeg": ("JPEG", "RGB", {}),
            "progressive jpeg": ("JPEG", "RGB", {"progressive": True}),
            "grayscale jpeg": ("JPEG", "L", {}),
            "cmyk jpeg": ("JPEG", "CMYK", {}),
            "png": ("PNG", "RGB", {}),
            "transparent png": ("PNG", "RGBA", {}),
            "palette png": ("PNG", "P", {}),
            "webp": ("WEBP", "RGB", {}),
            "lossless transparent webp": ("WEBP", "RGBA", {"lossless": True}),
        }
        for label, (image_format, mode, options) in cases.items():
            with self.subTest(label):
                data = encode(picture(mode=mode), image_format, **options)
                response = self.send(data, *TYPES[image_format])
                self.assertEqual(response.status_code, 200, response.data)
                self.profile.refresh_from_db()
                with self.profile.profile_photo.open("rb") as stored:
                    self.assertTrue(is_normalized_photo(stored.read()))

    def test_photo_at_the_dimension_limit_is_accepted(self):
        for size in ((4096, 3906), (4000, 4000)):
            with self.subTest(size=size):
                data = encode(Image.new("RGB", size, "navy"), "JPEG")
                response = self.send(data, *TYPES["JPEG"])
                self.assertEqual(response.status_code, 200, response.data)

    def test_uppercase_jpeg_extension_is_accepted(self):
        response = self.send(encode(picture(), "JPEG"), "IMG_01.JPG", "image/jpeg")
        self.assertEqual(response.status_code, 200, response.data)

    def test_photo_can_be_replaced_and_cleared(self):
        self.send(encode(picture(), "PNG"))
        response = self.send(encode(picture(), "WEBP"), *TYPES["WEBP"])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertRegex(
            response.data["profile_photo_url"],
            r"/media/worker_profile_photos/[0-9a-f]{32}\.jpg$",
        )

        response = self.client.patch(self.url, {"profile_photo": None}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["profile_photo_url"])

    def test_disguised_files_are_refused(self):
        script = b"<script>alert(1)</script>"
        cases = {
            "html": b"<!doctype html>" + script,
            "svg": b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
            "pdf": b"%PDF-1.7\n%%EOF",
            "eps": b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 9 9\n%%EndComments\n",
            "signature only": b"\x89PNG\r\n\x1a\n",
            "signature then html": b"\x89PNG\r\n\x1a\n" + script,
            "leading junk": b"\n" + encode(picture(), "PNG"),
            "empty": b"",
        }
        for label, data in cases.items():
            with self.subTest(label):
                self.assert_refused(self.send(data))

    def test_real_type_must_match_the_claimed_type_and_extension(self):
        for real in TYPES:
            data = encode(picture(), real)
            for claimed, (name, content_type) in TYPES.items():
                if claimed == real:
                    continue
                with self.subTest(real=real, claimed=claimed):
                    self.assert_refused(self.send(data, name, content_type))
                    self.assert_refused(self.send(data, TYPES[real][0], content_type))
                    self.assert_refused(self.send(data, name, TYPES[real][1]))

    def test_unsupported_formats_never_reach_an_image_decoder(self):
        for image_format in ("GIF", "BMP", "TIFF", "ICO", "PPM", "TGA", "JPEG2000"):
            with self.subTest(image_format):
                data = encode(picture(), image_format)
                with patch("PIL.Image.open", side_effect=AssertionError) as opener:
                    self.assert_refused(self.send(data))
                opener.assert_not_called()

    def test_only_the_detected_format_is_offered_to_pillow(self):
        real_open = Image.open
        for image_format in TYPES:
            with self.subTest(image_format):
                data = encode(picture(), image_format)
                with patch("PIL.Image.open", side_effect=real_open) as opener:
                    self.send(data, *TYPES[image_format])
                self.assertEqual(
                    [call.kwargs["formats"] for call in opener.call_args_list],
                    [(image_format,)],
                )

    def test_truncated_photos_are_refused(self):
        for image_format in TYPES:
            with self.subTest(image_format):
                data = encode(picture(size=(400, 300)), image_format)
                self.assert_refused(
                    self.send(data[: len(data) // 2], *TYPES[image_format])
                )

    def test_png_with_damaged_pixel_data_is_refused(self):
        # Every checksum is correct, so only decoding can find the damage.
        data = png_header(8, 8) + png_chunk(b"IDAT", b"not zlib") + png_chunk(b"IEND", b"")
        self.assert_refused(self.send(data))

    def test_compressed_text_bomb_is_refused(self):
        # A few KB that expand to 8 MB of metadata.
        bomb = b"Comment\x00\x00" + zlib.compress(b"\x00" * 8_000_000, 9)
        valid = encode(picture(), "PNG")
        data = valid[:33] + png_chunk(b"zTXt", bomb) + valid[33:]
        self.assertLess(len(data), 40_000)
        self.assert_refused(self.send(data))

    def test_jpeg_with_excessive_scans_is_refused(self):
        # Repeat the last scan of a progressive photo.
        data = encode(picture(), "JPEG", progressive=True)
        scan = data[data.rindex(b"\xff\xda") : -2]
        self.assertEqual(
            self.send(data[:-2] + scan * 5 + data[-2:], *TYPES["JPEG"]).status_code, 200
        )
        self.profile.refresh_from_db()
        self.profile.profile_photo.delete()
        self.assert_refused(
            self.send(data[:-2] + scan * 60 + data[-2:], *TYPES["JPEG"])
        )

    def test_oversized_dimensions_are_refused_before_decoding(self):
        idat = png_chunk(b"IDAT", zlib.compress(b"\x00")) + png_chunk(b"IEND", b"")
        cases = {
            "too wide": (4097, 1),
            "too tall": (1, 4097),
            "too many pixels": (4096, 3907),
            "decompression bomb": (60_000, 60_000),
            "largest possible": (2**31 - 1, 2**31 - 1),
        }
        for label, size in cases.items():
            with self.subTest(label), patch(
                "PIL.ImageFile.ImageFile.load", side_effect=AssertionError
            ) as load:
                self.assert_refused(self.send(png_header(*size) + idat))
                load.assert_not_called()

    def test_file_size_limit_is_checked_before_the_contents(self):
        padding = b"\x00" * MAX_PHOTO_BYTES
        with patch("PIL.Image.open", side_effect=AssertionError) as opener:
            response = self.send(encode(picture(), "PNG") + padding)
        self.assert_refused(response)
        self.assertIn("2 MB", str(response.data["profile_photo"][0]))
        opener.assert_not_called()

    def test_animated_images_are_refused(self):
        frames = [Image.new("RGB", (16, 16), color) for color in ("red", "blue")]
        for image_format in ("PNG", "WEBP"):
            with self.subTest(image_format):
                data = encode(
                    frames[0], image_format, save_all=True, append_images=frames[1:]
                )
                response = self.send(data, *TYPES[image_format])
                self.assert_refused(response)
                self.assertIn("Animated", str(response.data["profile_photo"][0]))

    def test_phone_jpeg_holding_several_pictures_keeps_the_first(self):
        response = self.send(jpeg_with_two_pictures(), *TYPES["JPEG"])
        self.assertEqual(response.status_code, 200, response.data)
        self.profile.refresh_from_db()
        with self.profile.profile_photo.open("rb") as stored:
            data = stored.read()
        self.assertEqual(Image.open(BytesIO(data)).size, (64, 48))
        self.assertTrue(is_normalized_photo(data))

    def test_webp_has_a_lower_pixel_limit(self):
        for size, accepted in (((2000, 2000), True), ((2001, 2000), False)):
            with self.subTest(size=size):
                data = encode(Image.new("RGB", size, "navy"), "WEBP", method=0)
                response = self.send(data, *TYPES["WEBP"])
                self.assertEqual(response.status_code, 200 if accepted else 400)
        self.assertIn("4 megapixels", str(response.data["profile_photo"][0]))

    def test_busy_decoder_asks_the_client_to_retry(self):
        with (
            patch("profiles.photos.PHOTO_LOCK_TIMEOUT", 0.1),
            photo_decoding(),
        ):
            response = self.send(encode(picture(), "PNG"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "5")
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.profile_photo)


class PhotoValidationTests(SimpleTestCase):
    def test_signature_detection(self):
        self.assertIsNone(detect_photo_format(b""))
        self.assertIsNone(detect_photo_format(b"RIFF\x00\x00\x00\x00WAVE"))
        for image_format in TYPES:
            header = encode(picture(), image_format)[:16]
            self.assertEqual(detect_photo_format(header), image_format)

    def test_claimed_size_is_not_needed_to_find_a_truncated_webp(self):
        data = encode(picture(), "WEBP")
        with self.assertRaises(InvalidPhoto):
            normalize_photo_upload(upload(data[:-8], *TYPES["WEBP"]))


class AdminPhotoTests(APITestCase):
    def setUp(self):
        self.profile = WorkerProfile.objects.create(
            user=get_user_model().objects.create_user(
                username="admin-photo-worker",
                phone_number="9811111112",
                password="WorkerPassword123!",
                role="WORKER",
            )
        )

    def form(self, files=None, data=None):
        model_admin = site._registry[WorkerProfile]
        form_class = model_admin.get_form(None, self.profile, fields=["profile_photo"])
        return form_class(data or {}, files or {}, instance=self.profile)

    def test_staff_uploads_get_the_same_checks(self):
        form = self.form({"profile_photo": upload(encode(picture(), "PNG"))})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(is_normalized_photo(form.cleaned_data["profile_photo"].read()))
        form = self.form({"profile_photo": upload(b"<svg></svg>")})
        self.assertFalse(form.is_valid())
        self.assertIn("profile_photo", form.errors)

    def test_other_edits_do_not_recheck_or_block_a_stored_photo(self):
        self.profile.profile_photo.name = "worker_profile_photos/missing.png"
        self.assertTrue(self.form().is_valid())
        self.assertTrue(self.form(data={"profile_photo-clear": "on"}).is_valid())
