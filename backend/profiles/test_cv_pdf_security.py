"""Real PDF rendering of the worker CV, and what rendering may access."""

import os
import re
import shutil
import subprocess
import sys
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
from fontTools.ttLib import TTFont
from PIL import Image, ImageFile

from taxonomy.models import Category, SkillTag, Subcategory

from . import pdf_browser, services
from .models import WorkerProfile
from .pdf_browser import print_to_pdf
from .photos import InvalidPhoto, is_normalized_photo, normalize_photo_upload

# Importing WeasyPrint changes a Pillow setting for the whole process. Restore it
# so that importing this module does not affect other tests.
_load_truncated_images = ImageFile.LOAD_TRUNCATED_IMAGES
try:
    import weasyprint
except (ImportError, OSError):
    weasyprint = None
ImageFile.LOAD_TRUNCATED_IMAGES = _load_truncated_images

# CI sets this so that a missing library fails the run instead of skipping tests.
TOOLS_REQUIRED = os.environ.get("CV_PDF_TESTS_REQUIRED") == "1"

needs_weasyprint = unittest.skipIf(
    weasyprint is None and not TOOLS_REQUIRED,
    "WeasyPrint's native libraries (Pango) are not installed",
)
needs_poppler = unittest.skipIf(
    not (shutil.which("pdftotext") and shutil.which("pdftoppm")) and not TOOLS_REQUIRED,
    "Poppler's command-line tools are not installed",
)

NEPALI_NAME = "रमेश श्रेष्ठ"
NEPALI_ADDRESS = "काठमाडौं, नेपाल"


class RequiredToolsTests(unittest.TestCase):
    @unittest.skipUnless(TOOLS_REQUIRED, "Only checked where the tools are required")
    def test_required_tools_are_installed(self):
        self.assertIsNotNone(weasyprint, "WeasyPrint cannot load its libraries")
        self.assertIsNotNone(shutil.which("pdftotext"))
        self.assertIsNotNone(shutil.which("pdftoppm"))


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

    return {
        character
        for glyphs in pdf_fonts(pdf).values()
        for text in glyphs.values()
        for character in text
    }


def pdf_fonts(pdf):
    """Embedded font names, each with its used glyph IDs and their characters."""

    objects = b"\n".join([pdf, *pdf_streams(pdf)])
    fonts = {}
    for name, number in re.findall(
        rb"/BaseFont /([^/\s]+)/ToUnicode (\d+) 0 R", objects
    ):
        # Streams are stored as separate, numbered objects.
        start = re.search(rb"(?m)^" + number + rb" 0 obj", pdf).start()
        character_map = pdf_streams(pdf[start:])[0]
        glyphs = {}
        for block in re.findall(rb"beginbfchar(.*?)endbfchar", character_map, re.DOTALL):
            for glyph, target in re.findall(
                rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block
            ):
                text = bytes.fromhex(target.decode()).decode("utf-16-be")
                glyphs[int(glyph, 16)] = text
        fonts[name.decode()] = glyphs
    return fonts


def drawn_glyphs(pdf):
    """Glyphs that Chrome's drawing commands use: {font name: (glyph IDs, font)}.

    This is what appears on the page, unlike extracted text, which Chrome also
    records for characters that it draws as empty boxes (glyph 0).
    """

    def entry(number):
        return re.search(
            rb"(?m)^" + number + rb" 0 obj\r?\n(.*?)(?=stream\r?\n|endobj)", pdf, re.DOTALL
        )

    def reference(key, dictionary):
        return re.search(rb"/" + key + rb" \[?(\d+) 0 R", dictionary)[1]

    drawn = {}
    pages = re.findall(rb"<</Type /Page\n.*?(?=endobj)", pdf, re.DOTALL)
    for page in pages:
        names = dict(re.findall(rb"/(F\d+) (\d+) 0 R", page))
        content = pdf_streams(pdf[entry(reference(b"Contents", page)).start() :])[0]
        # Text recorded for copying is not drawn.
        content = re.sub(rb"/ActualText\s*<[^>]*>", b"", content)
        font = None
        for selected, codes in re.findall(
            rb"/(F\d+) [\d.]+ Tf|((?:<[0-9A-Fa-f]+>|\[[^\]]*\])\s*T[jJ])", content
        ):
            if selected:
                font = entry(names[selected])[1]
                continue
            name = re.search(rb"/BaseFont /\w+\+([\w-]+)", font)[1].decode()
            if name not in drawn:
                descendant = entry(reference(b"DescendantFonts", font))[1]
                descriptor = entry(reference(b"FontDescriptor", descendant))[1]
                file = entry(reference(b"FontFile2", descriptor))
                data = pdf_streams(pdf[file.start() :])[0]
                drawn[name] = (set(), TTFont(BytesIO(data)))
            for code in re.findall(rb"<([0-9A-Fa-f]+)>", codes):
                text = code.decode()
                drawn[name][0].update(
                    int(text[index : index + 4], 16) for index in range(0, len(text), 4)
                )
    return drawn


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

    def download(self):
        token = self.client.post(
            reverse("accounts:login"),
            {"username": "cv-worker", "password": "WorkerPassword123!"},
        ).json()["access"]
        return self.client.get(
            reverse("profiles:worker_cv_pdf"),
            headers={"authorization": f"Bearer {token}"},
        )

    def assert_valid_pdf(self, pdf):
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"startxref", pdf)
        # WeasyPrint keeps page objects inside compressed streams.
        self.assertRegex(b"\n".join([pdf, *pdf_streams(pdf)]), rb"/Type\s*/Page\b")

    def name_width(self, pdf):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "cv.pdf"
            source.write_bytes(pdf)
            subprocess.run(
                ["pdftoppm", "-r", "100", "-png", "-singlefile", source, source],
                check=True,
            )
            page = Image.open(f"{source}.png").convert("L")
        # The heading band at the top of the page, right of the margin.
        band = page.crop((0, 70, page.width, 160)).point(lambda value: value < 100)
        left, _, right, _ = band.getbbox()
        self.assertGreater(right - left, 20)
        return right - left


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


    def test_nepali_is_refused_instead_of_printed_as_boxes(self):
        for field, value in (("first_name", "रमेश"), ("address", "काठमाडौं")):
            with self.subTest(field):
                if field == "address":
                    self.profile.address = value
                else:
                    self.user.first_name = value
                with self.assertLogs("profiles.services", "ERROR"):
                    with self.assertRaises(services.CVRenderingUnavailable):
                        services.render_worker_cv_pdf(self.profile)
                self.user.first_name, self.profile.address = "Ramesh", "Kathmandu"

    def test_refusal_reaches_the_worker_as_a_clear_message(self):
        self.profile.address = NEPALI_ADDRESS
        self.profile.save()
        with self.assertLogs("profiles.services", "ERROR"):
            response = self.download()
        self.assertEqual(response.status_code, 503)
        self.assertIn("Nepali", response.json()["detail"])
        self.assertNotIn("Content-Disposition", response)

    def test_missing_native_renderer_never_yields_boxes(self):
        self.profile.address = NEPALI_ADDRESS
        with (
            override_settings(CV_PDF_ENGINE="weasyprint"),
            patch.object(services, "_weasyprint_available", False),
            patch.object(services, "_render_pdf_with_browser", return_value=None),
            self.assertLogs("profiles.services", "ERROR"),
            self.assertRaises(services.CVRenderingUnavailable),
        ):
            services.render_worker_cv_pdf(self.profile)

    def test_western_european_text_still_works(self):
        self.user.last_name = "Müller–Šimek"
        self.assert_valid_pdf(services.render_worker_cv_pdf(self.profile))

    def test_older_photos_are_cleaned_before_rendering(self):
        exif = Image.Exif()
        exif[0x010E] = "PRIVATE-MARKER"
        self.store_valid_photo("JPEG", exif=exif)
        with patch.object(
            services, "_build_reportlab_pdf", return_value=b"%PDF"
        ) as renderer:
            services.render_worker_cv_pdf(self.profile)
        photo = renderer.call_args.args[0]["profile_photo_data_uri"]
        data = services._photo_bytes(photo)
        self.assertTrue(is_normalized_photo(data))
        self.assertNotIn(b"PRIVATE-MARKER", data)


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
        response = self.download()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assert_valid_pdf(response.content)
        self.assertRegex(response.content, rb"/Subtype\s*/Image")
        self.assertLessEqual(
            set("RameshShresthaKathmanduPanelWiring9811111111"),
            pdf_characters(response.content),
        )

    def test_download_endpoint_returns_a_nepali_pdf(self):
        self.make_nepali()
        response = self.download()
        self.assertEqual(response.status_code, 200)
        self.assertIn(".pdf", response["Content-Disposition"])
        self.assertTrue(
            any("CV-Devanagari" in name for name in pdf_fonts(response.content))
        )

    def test_every_photo_format_is_embedded(self):
        for image_format in ("PNG", "JPEG", "WEBP"):
            with self.subTest(image_format):
                self.store_valid_photo(image_format)
                self.assertRegex(self.render(), rb"/Subtype\s*/Image")

    def make_nepali(self, address=NEPALI_ADDRESS):
        self.user.first_name, self.user.last_name = NEPALI_NAME.split()
        self.user.save()
        self.profile.address = address
        self.profile.save()

    def test_nepali_uses_the_bundled_font_with_every_character(self):
        self.make_nepali()
        fonts = pdf_fonts(self.render())
        nepali = {name: used for name, used in fonts.items() if "CV-Devanagari" in name}
        # The name is a bold heading and the address is regular text.
        self.assertEqual(len(nepali), 2, fonts)
        mapped = set()
        shaped = False
        for name, used in nepali.items():
            weight = "Bold" if "Bold" in name else "Regular"
            font = TTFont(services.FONT_DIR / f"NotoSansDevanagari-{weight}.ttf")
            mapped |= set("".join(used.values()))
            # Joined letters have glyphs that no single character maps to, so
            # using one shows that the text was shaped and not just printed.
            plain = {font.getGlyphID(glyph) for glyph in font.getBestCmap().values()}
            shaped |= bool(set(used) - plain)
        # Shaping merges some letters into one glyph, so compare base letters.
        self.assertLessEqual(set("रमशकठडनपल"), mapped)
        self.assertTrue(shaped)

        # Glyph 0 is the empty box that stands for a missing character. The text
        # behind it can still be extracted, so extraction alone proves nothing.
        for name, used in fonts.items():
            self.assertNotIn(0, used, name)

    @needs_poppler
    def test_nepali_english_and_mixed_text_can_be_extracted(self):
        """Extraction of simple Nepali is exact.

        It is not for every word. A PDF maps each glyph to one text, but Nepali
        reuses vowel-sign glyphs in different combinations, so some signs come
        out changed or moved although the page shows them correctly.
        """

        self.make_nepali("Ward 5, नेपाल, Nepal")
        text = self.extract(self.render())
        for expected in (NEPALI_NAME, "Ward 5, नेपाल, Nepal", "Panel Wiring"):
            self.assertIn(expected, text)

    @needs_poppler
    def test_nepali_name_is_drawn_joined(self):
        """Compare the drawn name with the same letters forced apart."""

        self.make_nepali()
        joined = self.name_width(self.render())
        # A zero-width non-joiner after each virama keeps the letters separate.
        self.user.first_name = self.user.first_name.replace("्", "्\u200c")
        self.user.last_name = self.user.last_name.replace("्", "्\u200c")
        self.user.save()
        self.assertGreater(self.name_width(self.render()), joined * 1.1)

    def extract(self, pdf):
        return subprocess.run(
            ["pdftotext", "-layout", "-", "-"], input=pdf, capture_output=True, check=True
        ).stdout.decode()

    def test_english_cv_keeps_its_font(self):
        fonts = pdf_fonts(self.render())
        self.assertFalse([name for name in fonts if "Devanagari" in name], fonts)
        for used in fonts.values():
            self.assertNotIn(0, used)


class RequestLog(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requested.append(self.path)
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


class IsolationBase(CVTestsBase):
    """A web server and a local file that rendering must not reach."""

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


@needs_weasyprint
@override_settings(CV_PDF_ENGINE="weasyprint")
class WeasyPrintIsolationTests(IsolationBase):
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
                normalize_photo_upload(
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


class BrowserSettingTests(CVTestsBase):
    @override_settings(CV_PDF_ALLOW_BROWSER=False)
    def test_browser_is_never_started_outside_development(self):
        with (
            patch.object(services, "_find_chromium_browser") as find,
            patch.object(services, "print_to_pdf") as start,
        ):
            self.assertIsNone(services._render_pdf_with_browser("<p>hi</p>"))
        find.assert_not_called()
        start.assert_not_called()

    def test_production_settings_refuse_the_browser_engine(self):
        # A new process, because settings are read once.
        result = subprocess.run(
            [sys.executable, "-c", "import config.settings"],
            cwd=services.settings.BASE_DIR,
            env={
                **os.environ,
                "DJANGO_DEBUG": "False",
                "DJANGO_SECRET_KEY": "test-only-key-for-the-production-settings-check-0123456789",
                "DJANGO_ALLOWED_HOSTS": "api.example.test",
                "CV_PDF_ENGINE": "browser",
            },
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("CV_PDF_ENGINE=browser is for development only", result.stderr)


class BrowserIsolationTests(IsolationBase):
    """What a real browser may load. It has no part in production."""

    def setUp(self):
        super().setUp()
        with patch.object(services, "_browser_executable", services._NOT_CHECKED):
            self.browser = services._find_chromium_browser()
        if self.browser is None:
            self.skipTest("No Chromium browser is installed")

    def print(self, html):
        pdf = print_to_pdf(self.browser, html, timeout=60)
        self.assertIsNotNone(pdf, "The browser did not print the page")
        return pdf

    def hostile_page(self):
        web, file = self.origin, self.secret.as_uri()
        return (
            f'<link rel="stylesheet" href="{web}/css"><link rel="preconnect" href="{web}">'
            f'<style>@import url("{web}/import"); body {{ background: url("{web}/bg") }}'
            f'@font-face {{ font-family: x; src: url("{web}/font") }}</style>'
            f'<img src="{web}/img"><img src="{file}">'
            f'<iframe src="{web}/frame"></iframe><iframe src="{file}"></iframe>'
            f'<object data="{file}"></object><embed src="{file}">'
            f'<script>document.write("SCRIPT-RAN"); fetch("{web}/js")</script>'
            '<p style="font-family: x">END-OF-PAGE</p>'
        )

    def assert_browser_isolated(self, pdf):
        self.assertEqual(self.server.requested, [])
        text = subprocess.run(
            ["pdftotext", "-", "-"], input=pdf, capture_output=True, check=True
        ).stdout.decode()
        self.assertIn("END-OF-PAGE", text)
        self.assertNotIn("LOCAL-FILE-SECRET", text)
        return text

    @needs_poppler
    def test_hostile_markup_is_isolated(self):
        text = self.assert_browser_isolated(self.print(self.hostile_page()))
        self.assertNotIn("SCRIPT-RAN", text)

    @needs_poppler
    def test_isolation_does_not_depend_on_the_content_security_policy(self):
        with patch.object(
            pdf_browser, "CONTENT_SECURITY_POLICY", "default-src * 'unsafe-inline'"
        ):
            text = self.assert_browser_isolated(self.print(self.hostile_page()))
            # Shows that the policy really was off.
            self.assertIn("SCRIPT-RAN", text)
            # Redirecting the whole page must not work either.
            for target in (self.origin + "/refresh", self.secret.as_uri()):
                pdf = print_to_pdf(
                    self.browser,
                    f'<meta http-equiv="refresh" content="0;url={target}">END-OF-PAGE',
                    timeout=60,
                )
                self.assertEqual(self.server.requested, [])
                if pdf is not None:
                    self.assertNotIn(b"LOCAL-FILE-SECRET", b"".join(pdf_streams(pdf)))
                    text = subprocess.run(
                        ["pdftotext", "-", "-"], input=pdf, capture_output=True
                    ).stdout
                    self.assertNotIn(b"LOCAL-FILE-SECRET", text)

    def test_an_error_page_is_not_returned_as_a_cv(self):
        with patch.object(
            pdf_browser._PageHandler, "do_GET", lambda handler: handler.send_error(500)
        ):
            self.assertIsNone(print_to_pdf(self.browser, "<p>hi</p>", timeout=60))


DEJAVU_FOLDER = next(
    (
        folder
        for folder in map(
            Path,
            (
                "/usr/share/fonts/truetype/dejavu",  # Debian and Ubuntu
                "/usr/share/fonts/dejavu-sans-fonts",  # Fedora
                "/usr/share/fonts/TTF",  # Arch
            ),
        )
        if (folder / "DejaVuSans.ttf").is_file()
    ),
    None,
)


@unittest.skipUnless(sys.platform == "linux", "Fonts are controlled with Fontconfig")
@unittest.skipIf(
    DEJAVU_FOLDER is None and not TOOLS_REQUIRED, "The DejaVu fonts are not installed"
)
@override_settings(CV_PDF_ENGINE="browser", CV_PDF_ALLOW_BROWSER=True)
class BrowserFontTests(CVTestsBase):
    """Nepali in a browser that can use no installed font except DejaVu Sans.

    A Nepali font on the computer would hide a bundled font that is not used.
    """

    def setUp(self):
        super().setUp()
        with patch.object(services, "_browser_executable", services._NOT_CHECKED):
            self.browser = services._find_chromium_browser()
        if self.browser is None:
            self.skipTest("No Chromium browser is installed")
        self.assertIsNotNone(DEJAVU_FOLDER, "The DejaVu fonts are not installed")

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        fonts = Path(folder.name) / "fonts"
        fonts.mkdir()
        for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"):
            shutil.copy(DEJAVU_FOLDER / name, fonts)
        config = Path(folder.name) / "fonts.conf"
        config.write_text(
            '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd">'
            f"<fontconfig><dir>{fonts}</dir>"
            f"<cachedir>{folder.name}/cache</cachedir></fontconfig>"
        )
        for replacement in (
            patch.dict(os.environ, {"FONTCONFIG_FILE": str(config)}),
            patch.object(services, "_browser_executable", self.browser),
            # A silent fallback would let these tests pass without the browser.
            patch.object(
                services, "_render_pdf_with_weasyprint", side_effect=AssertionError
            ),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)

    def render(self, name=None, address=None):
        if name:
            self.user.first_name, self.user.last_name = name.split()
        if address:
            self.profile.address = address
        pdf = services.render_worker_cv_pdf(self.profile)
        self.assert_valid_pdf(pdf)
        self.assertIn(b"Skia/PDF", pdf)
        return pdf

    def assert_draws(self, drawn, name, text):
        """The font's own glyph for each character is on the page."""

        folder = services.FONT_DIR if "Devanagari" in name else DEJAVU_FOLDER
        font = TTFont(folder / f"{name}.ttf")
        glyphs = {font.getGlyphID(font.getBestCmap()[ord(letter)]) for letter in text}
        self.assertLessEqual(glyphs, drawn[name][0], name)

    def assert_no_empty_boxes(self, drawn):
        for name, (glyphs, _) in drawn.items():
            self.assertNotIn(0, glyphs, name)

    @needs_poppler
    def test_browser_still_renders_a_nepali_cv(self):
        self.store_valid_photo()
        # Joined letters, signs on every side of a letter, digits and English.
        pdf = self.render(NEPALI_NAME, "वडा नं. ५, क्षेत्रपाटी, काठमाडौं २०८३, Ward 17")
        drawn = drawn_glyphs(pdf)
        self.assert_no_empty_boxes(drawn)
        self.assertEqual(
            set(drawn),
            {
                "NotoSansDevanagari-Bold",
                "NotoSansDevanagari-Regular",
                "DejaVuSans-Bold",
                "DejaVuSans",
            },
        )
        # The name is a bold heading and the address is regular text.
        self.assert_draws(drawn, "NotoSansDevanagari-Bold", "रमश")
        self.assert_draws(drawn, "NotoSansDevanagari-Regular", "वडनपटकठम५२०८३")
        self.assert_draws(drawn, "DejaVuSans", "Ward17PanelWiring9811111111")
        self.assert_draws(drawn, "DejaVuSans-Bold", "SKILLS")

        for weight in ("Bold", "Regular"):
            name = f"NotoSansDevanagari-{weight}"
            glyphs, embedded = drawn[name]
            bundled = TTFont(services.FONT_DIR / f"{name}.ttf")
            characters = {
                bundled.getGlyphID(glyph): character
                for character, glyph in bundled.getBestCmap().items()
            }
            # Joined letters have glyphs that no single character maps to.
            self.assertTrue(glyphs - set(characters), f"{name} was not shaped")
            self.assertFalse(
                [glyph for glyph in glyphs if characters.get(glyph, 0x900) < 0x900],
                f"{name} was used for English",
            )
            for glyph in glyphs:
                self.assertEqual(
                    self.outline(embedded, glyph), self.outline(bundled, glyph)
                )

        text = subprocess.run(
            ["pdftotext", "-", "-"], input=pdf, capture_output=True, check=True
        ).stdout.decode()
        self.assertIn("Panel Wiring", text)
        self.assertRegex(pdf, rb"/Subtype\s*/Image")

    def outline(self, font, glyph):
        coordinates, ends, _ = font["glyf"][font.getGlyphName(glyph)].getCoordinates(
            font["glyf"]
        )
        return list(coordinates), list(ends)

    @needs_poppler
    def test_nepali_name_is_drawn_joined(self):
        joined = self.name_width(self.render(NEPALI_NAME))
        # A zero-width non-joiner after each virama keeps the letters separate.
        apart = self.name_width(self.render(NEPALI_NAME.replace("्", "्\u200c")))
        self.assertGreater(apart, joined * 1.1)

    def test_english_cv_keeps_its_font(self):
        drawn = drawn_glyphs(self.render())
        self.assert_no_empty_boxes(drawn)
        self.assertEqual(set(drawn), {"DejaVuSans", "DejaVuSans-Bold"})
        self.assert_draws(drawn, "DejaVuSans-Bold", "RameshShrestha")

    def test_a_missing_character_is_detected(self):
        """Shows that the checks above can fail, and that no other font is used."""

        drawn = drawn_glyphs(self.render(address="漢字"))
        self.assertEqual(set(drawn), {"DejaVuSans", "DejaVuSans-Bold"})
        self.assertIn(0, drawn["DejaVuSans"][0])
