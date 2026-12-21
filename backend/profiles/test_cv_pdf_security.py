"""Real PDF rendering of the worker CV, and what rendering may access."""

import re
import tempfile
import threading
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image, ImageFile

from taxonomy.models import Category, SkillTag, Subcategory

from . import services
from .models import WorkerProfile
from .photos import InvalidPhoto, validate_photo_upload

# Importing WeasyPrint changes a Pillow setting for the whole process. Restore it
# so that importing this module does not affect other tests.
_load_truncated_images = ImageFile.LOAD_TRUNCATED_IMAGES
try:
    import weasyprint
except (ImportError, OSError):
    weasyprint = None
ImageFile.LOAD_TRUNCATED_IMAGES = _load_truncated_images

needs_weasyprint = unittest.skipIf(
    weasyprint is None, "WeasyPrint's native libraries (Pango) are not installed"
)

NEPALI_NAME = "रमेश श्रेष्ठ"
NEPALI_ADDRESS = "काठमाडौं, नेपाल"


def pdf_streams(pdf):
    """Every stream in the PDF, decompressed where it is compressed."""

    streams = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            streams.append(zlib.decompressobj().decompress(match[1]))
        except zlib.error:
            streams.append(match[1])
    return streams


def pdf_characters(pdf):
    """Characters the PDF maps its glyphs to, i.e. text a reader can copy."""

    characters = set()
    for stream in pdf_streams(pdf):
        if b"begincmap" not in stream:
            continue
        for block in re.findall(rb"beginbfchar(.*?)endbfchar", stream, re.DOTALL):
            for target in re.findall(rb"<[0-9A-Fa-f]+>\s*<([0-9A-Fa-f]+)>", block):
                characters |= set(bytes.fromhex(target.decode()).decode("utf-16-be"))
    return characters


class CVTestsBase(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings_override = override_settings(MEDIA_ROOT=media.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        # The renderer remembers a missing library for the process lifetime.
        available = patch.object(
            services, "_weasyprint_available", services._NOT_CHECKED
        )
        available.start()
        self.addCleanup(available.stop)

        self.user = get_user_model().objects.create_user(
            username="cv-worker",
            phone_number="9811111111",
            password="WorkerPassword123!",
            role="WORKER",
            first_name="Ramesh",
            last_name="Shrestha",
        )
        self.profile = WorkerProfile.objects.create(
            user=self.user, address="Kathmandu", experience_years=4
        )
        category = Category.objects.create(name="CV Trades")
        subcategory = Subcategory.objects.create(category=category, name="CV Wiring")
        self.profile.skills.add(
            SkillTag.objects.create(name="Panel Wiring", subcategory=subcategory)
        )

    def store_photo(self, data, name="photo.png"):
        """Store a photo directly, as data that predates today's checks."""

        self.profile.profile_photo.save(name, ContentFile(data))

    def store_valid_photo(self, image_format="PNG", mode="RGB", **options):
        buffer = BytesIO()
        Image.effect_noise((120, 90), 60).convert(mode).save(
            buffer, image_format, **options
        )
        self.store_photo(buffer.getvalue(), f"photo.{image_format.lower()}")

    def assert_valid_pdf(self, pdf):
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"startxref", pdf)
        # WeasyPrint keeps page objects inside compressed streams.
        self.assertRegex(b"\n".join([pdf, *pdf_streams(pdf)]), rb"/Type\s*/Page\b")


class PortableRendererTests(CVTestsBase):
    """ReportLab, the engine used by render.yaml."""

    def test_every_photo_format_is_embedded(self):
        cases = (
            ("PNG", "RGB", {}),
            ("PNG", "RGBA", {}),
            ("PNG", "P", {}),
            ("JPEG", "RGB", {}),
            ("JPEG", "CMYK", {}),
            ("WEBP", "RGB", {}),
            ("WEBP", "RGBA", {}),
        )
        for image_format, mode, options in cases:
            with self.subTest(image_format=image_format, mode=mode):
                self.store_valid_photo(image_format, mode, **options)
                pdf = services.render_worker_cv_pdf(self.profile)
                self.assert_valid_pdf(pdf)
                self.assertIn(b"/Subtype /Image", pdf)
                self.assertIn(b"Panel Wiring", pdf)

    def test_rotated_phone_photo_is_embedded(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        self.store_valid_photo("JPEG", exif=exif)
        self.assertIn(b"/Subtype /Image", services.render_worker_cv_pdf(self.profile))

    def test_unusable_stored_photos_are_left_out(self):
        buffer = BytesIO()
        Image.new("RGB", (8, 8)).save(buffer, "GIF")
        broken_png = b"\x89PNG\r\n\x1a\n" + b"junk" * 20
        for label, data in (("gif", buffer.getvalue()), ("broken", broken_png)):
            with self.subTest(label):
                self.store_photo(data)
                pdf = services.render_worker_cv_pdf(self.profile)
                self.assert_valid_pdf(pdf)
                self.assertNotIn(b"/Subtype /Image", pdf)
                self.assertIn(b"Ramesh Shrestha", pdf)


@needs_weasyprint
@override_settings(CV_PDF_ENGINE="weasyprint")
class WeasyPrintRendererTests(CVTestsBase):
    def setUp(self):
        super().setUp()
        # A silent fallback would let these tests pass without WeasyPrint.
        browser = patch.object(
            services, "_render_pdf_with_browser", side_effect=AssertionError
        )
        browser.start()
        self.addCleanup(browser.stop)

    def render(self):
        pdf = services.render_worker_cv_pdf(self.profile)
        self.assert_valid_pdf(pdf)
        self.assertIn(b"WeasyPrint", b"".join([pdf, *pdf_streams(pdf)]))
        return pdf

    def test_download_endpoint_returns_a_weasyprint_pdf(self):
        self.store_valid_photo()
        token = self.client.post(
            reverse("accounts:login"),
            {"username": "cv-worker", "password": "WorkerPassword123!"},
        ).json()["access"]
        response = self.client.get(
            reverse("profiles:worker_cv_pdf"),
            headers={"authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assert_valid_pdf(response.content)
        self.assertRegex(response.content, rb"/Subtype\s*/Image")
        self.assertLessEqual(
            set("RameshShresthaKathmanduPanelWiring9811111111"),
            pdf_characters(response.content),
        )

    def test_every_photo_format_is_embedded(self):
        for image_format in ("PNG", "JPEG", "WEBP"):
            with self.subTest(image_format):
                self.store_valid_photo(image_format)
                self.assertRegex(self.render(), rb"/Subtype\s*/Image")

    def test_nepali_text_is_kept_as_text(self):
        self.user.first_name, self.user.last_name = NEPALI_NAME.split()
        self.user.save()
        self.profile.address = NEPALI_ADDRESS
        self.profile.save()
        pdf = self.render()
        if not any("DEVANAGARI" in name for name in self.devanagari_names(pdf)):
            self.skipTest("No Devanagari font is installed")
        # Shaping merges some letters into one glyph, so compare base letters.
        self.assertLessEqual(set("रमशकठडनपल"), pdf_characters(pdf))

    @staticmethod
    def devanagari_names(pdf):
        import unicodedata

        return [unicodedata.name(char, "") for char in pdf_characters(pdf)]


class RequestLog(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requested.append(self.path)
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


@needs_weasyprint
@override_settings(CV_PDF_ENGINE="weasyprint")
class WeasyPrintIsolationTests(CVTestsBase):
    """Rendering must not read local files or make requests."""

    def setUp(self):
        super().setUp()
        self.server = HTTPServer(("127.0.0.1", 0), RequestLog)
        self.server.requested = []
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.secret = Path(folder.name) / "secret.txt"
        self.secret.write_text("LOCAL-FILE-SECRET")

    def assert_isolated(self, pdf):
        self.assert_valid_pdf(pdf)
        requested, self.server.requested = self.server.requested, []
        self.assertEqual(requested, [])
        for stream in [pdf, *pdf_streams(pdf)]:
            self.assertNotIn(b"LOCAL-FILE-SECRET", stream)

    def test_markup_cannot_load_external_or_local_resources(self):
        # The template escapes user text, so this markup cannot occur today.
        # It checks the second layer on its own.
        for source in (self.origin + "/x", self.secret.as_uri()):
            with self.subTest(source=source), self.assertLogs("weasyprint", "ERROR"):
                pdf = services._render_pdf_with_weasyprint(
                    f'<link rel="stylesheet" href="{source}?css">'
                    f'<link rel="attachment" href="{source}">'
                    f'<style>@import url("{source}?import");'
                    f'body {{ background: url("{source}?bg") }}'
                    f'@font-face {{ font-family: x; src: url("{source}?font") }}'
                    f'</style><img src="{source}?img"><p style="font-family: x">hi</p>'
                )
                self.assert_isolated(pdf)

    def test_svg_stored_as_a_photo_is_never_rendered(self):
        self.store_photo(
            b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9">'
            b'<image width="9" height="9" href="'
            + self.origin.encode()
            + b'/from-svg"/></svg>'
        )
        self.assert_isolated(services.render_worker_cv_pdf(self.profile))

    def test_profile_text_is_escaped(self):
        self.user.first_name = f'<link rel="attachment" href="{self.secret.as_uri()}">'[:150]
        self.user.save()
        self.profile.address = f'<img src="{self.origin}/address">'
        self.profile.save()
        page = services.render_worker_cv_html(self.profile)
        self.assertNotIn("<link", page)
        self.assertNotIn("<img", page)
        self.assert_isolated(services.render_worker_cv_pdf(self.profile))

    def test_rendering_does_not_relax_photo_validation(self):
        # The state that importing WeasyPrint leaves behind.
        with patch.object(ImageFile, "LOAD_TRUNCATED_IMAGES", True):
            services.render_worker_cv_pdf(self.profile)
            buffer = BytesIO()
            Image.effect_noise((200, 200), 60).save(buffer, "JPEG")
            damaged = buffer.getvalue()[: len(buffer.getvalue()) // 2]
            with self.assertRaises(InvalidPhoto):
                validate_photo_upload(
                    SimpleUploadedFile("photo.jpg", damaged, "image/jpeg")
                )

    def test_one_failed_render_does_not_disable_weasyprint(self):
        with (
            patch("weasyprint.HTML.write_pdf", side_effect=OSError("one bad CV")),
            patch.object(services, "_render_pdf_with_browser", return_value=None),
            self.assertLogs("profiles.services", "ERROR"),
        ):
            pdf = services.render_worker_cv_pdf(self.profile)
        self.assertIn(b"PROFESSIONAL SUMMARY", pdf)

        with patch.object(
            services, "_render_pdf_with_browser", side_effect=AssertionError
        ):
            pdf = services.render_worker_cv_pdf(self.profile)
        self.assertNotIn(b"PROFESSIONAL SUMMARY", pdf)
        self.assert_valid_pdf(pdf)
