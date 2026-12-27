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
from fontTools import unicodedata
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


class UninspectablePDF(AssertionError):
    """The PDF has a structure that drawn_glyphs() cannot read reliably."""


# Everything that may occur in a page's drawing commands. Comments and nested
# parentheses are left out on purpose: Chrome has not been seen to write them.
# So is "#" in names, see drawn_glyphs().
DRAWING_TOKEN = re.compile(
    rb"\s+|(?P<name>/[^\s<>\[\](){}/%#]*)|<<|>>|<(?P<hex>[0-9A-Fa-f\s]*)>|[\[\]]"
    rb"|(?P<string>\((?:[^\\()]|\\.)*\))"
    rb"|[+-]?(?:\d+\.?\d*|\.\d+)(?![^\s<>\[\]/])|(?P<operator>[A-Za-z][A-Za-z0-9]*\*?|['\"])"
)


def drawn_glyphs(pdf):
    """Glyphs that Chrome's drawing commands use: {font name: (glyph IDs, font)}.

    This is what appears on the page, unlike extracted text, which Chrome also
    records for characters that it draws as empty boxes (glyph 0).

    This is not a general PDF reader. It raises UninspectablePDF for structures that
    it knows it cannot read. That includes every name with "#", which starts an
    escape: /Patt#65rn means /Pattern, and the checks below compare names as written.
    Chrome does not escape the names it uses here. Every soft mask is refused too,
    because it can contain text or make text invisible; /SMask /None is not one.
    """

    def require(condition, problem):
        if not condition:
            raise UninspectablePDF(problem)

    def one(pattern, data, problem):
        found = re.findall(pattern, data, re.DOTALL)
        require(len(found) == 1, f"{problem}: found {len(found)}, expected 1")
        return found[0]

    def entry(number):
        """An object's dictionary, and where its stream starts."""
        found = list(
            re.finditer(
                rb"(?m)^" + number + rb" 0 obj\r?\n(.*?)(stream\r?\n|endobj)", pdf, re.DOTALL
            )
        )
        require(len(found) == 1, f"object {number.decode()} occurs {len(found)} times")
        return found[0][1], found[0].end() if found[0][2] != b"endobj" else None

    def reference(key, dictionary):
        return one(rb"/" + key + rb"\s+(\d+) 0 R", dictionary, key.decode())

    def stream(number):
        dictionary, start = entry(number)
        require(start is not None, f"object {number.decode()} has no stream")
        require(
            re.findall(rb"/Filter\s*(\[|/\w+)", dictionary) == [b"/FlateDecode"]
            and b"/DecodeParms" not in dictionary,
            f"object {number.decode()} is not simply compressed",
        )
        decoder = zlib.decompressobj()
        try:
            data = decoder.decompress(pdf[start:])
        except zlib.error as error:
            raise UninspectablePDF(f"object {number.decode()}: {error}") from error
        require(decoder.eof, f"object {number.decode()} is cut off")
        return data

    def load_font(number):
        dictionary, _ = entry(number)
        require(
            re.search(rb"/Subtype\s*/Type0\b", dictionary)
            and re.search(rb"/Encoding\s*/Identity-H\b", dictionary),
            "a font does not use glyph IDs",
        )
        name = one(rb"/BaseFont\s*/\w+\+([\w-]+)", dictionary, "BaseFont").decode()
        descendant, _ = entry(
            one(rb"/DescendantFonts\s*\[(\d+) 0 R\]", dictionary, "DescendantFonts")
        )
        require(
            re.search(rb"/CIDToGIDMap\s*/Identity\b", descendant),
            f"{name} renumbers its glyphs",
        )
        descriptor, _ = entry(reference(b"FontDescriptor", descendant))
        return name, TTFont(BytesIO(stream(reference(b"FontFile2", descriptor))))

    # Compressed data may contain anything, so names are only searched outside it.
    structure = re.sub(
        rb">>\s*stream\r?\n.*?\nendstream\s+endobj\b", b">> endobj", pdf, flags=re.DOTALL
    )
    escaped = re.search(rb"/[^\s<>\[\](){}/%]*#", structure)
    require(not escaped, f"a name is escaped: {escaped and escaped[0]!r}")
    # Also refuses /SMaskInData, a soft mask inside a picture's own data.
    soft_mask = re.search(rb"/SMask(?!\s*/None(?![^\s<>\[\](){}/%]))", structure)
    require(not soft_mask, "the PDF uses a soft mask")
    require(b"/ObjStm" not in pdf, "objects are compressed")
    require(b"/Encrypt" not in pdf, "the PDF is encrypted")
    pages = re.findall(rb"(?m)^(\d+) 0 obj\r?\n<<\s*/Type\s*/Page\b", pdf)
    count = one(rb"/Type\s*/Pages\s*/Count (\d+)", pdf, "page count")
    require(pages and len(pages) == int(count), f"found {len(pages)} of {int(count)} pages")

    drawn, fonts = {}, {}
    for page in pages:
        dictionary, _ = entry(page)
        require(b"/Pattern" not in dictionary, "the page uses patterns")
        require(b"/Annots" not in dictionary, "the page has annotations")
        resources = dict(re.findall(rb"/(\w+) (\d+) 0 R", dictionary))
        content = stream(reference(b"Contents", dictionary))
        position, operands, font = 0, [], None
        while position < len(content):
            token = DRAWING_TOKEN.match(content, position)
            require(token, f"unknown drawing command: {content[position:][:20]!r}")
            position = token.end()
            operator = token["operator"]
            if operator is None:
                if token[0].strip():
                    operands.append(token)
                continue
            if operator == b"Tf":
                number = resources.get(operands[0][0][1:])
                require(number, "the font is not listed on the page")
                if number not in fonts:
                    fonts[number] = load_font(number)
                font = fonts[number]
                known = drawn.setdefault(font[0], (set(), font[1]))
                require(known[1] is font[1], f"{font[0]} is embedded twice")
            elif operator in (b"Tj", b"TJ"):
                require(font, "text is drawn before a font is chosen")
                # Text in parentheses is only read as a note for copying, never here.
                require(
                    not any(operand["string"] for operand in operands),
                    "text is drawn without glyph IDs",
                )
                shown = [operand for operand in operands if operand["hex"] is not None]
                require(shown, "a text command has no text")
                for operand in shown:
                    codes = b"".join(operand["hex"].split())
                    require(len(codes) % 4 == 0, "a glyph ID is incomplete")
                    glyphs = {
                        int(codes[index : index + 4], 16)
                        for index in range(0, len(codes), 4)
                    }
                    require(
                        all(glyph < font[1]["maxp"].numGlyphs for glyph in glyphs),
                        f"{font[0]} does not contain a drawn glyph",
                    )
                    drawn[font[0]][0].update(glyphs)
            elif operator == b"Do":
                number = resources.get(operands[0][0][1:])
                require(number, "a drawn object is not listed on the page")
                require(
                    re.search(rb"/Subtype\s*/Image\b", entry(number)[0]),
                    "the page draws an object that may contain text",
                )
            elif operator == b"Tr":
                require(operands[-1][0] == b"0", "text may be invisible")
            else:
                require(operator not in (b"'", b'"', b"BI"), f"unread command {operator!r}")
            operands = []
    drawn = {name: found for name, found in drawn.items() if found[0]}
    require(drawn, "no text is drawn")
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


class DrawnGlyphsTests(unittest.TestCase):
    """The glyph check must fail, not pass, when it cannot read a PDF."""

    CONTENT = (
        b"q\n.1 0 0 -.1 0 8 cm\n/G3 gs\n/P <</MCID 0 >>BDC\nBT\n/F4 22 Tf\n1 0 0 -1 8 47 Tm\n"
        b"/Span<</ActualText <FEFF0930> >> BDC\n<0005> Tj\nEMC\n[<00060007> -20 <0008>] TJ\n"
        b"/Span<</ActualText (fi) >> BDC\n<0008> Tj\nEMC\nET\nEMC\n/X9 Do\nQ\n"
    )
    FONT = (services.FONT_DIR / "NotoSansDevanagari-Regular.ttf").read_bytes()

    def pdf(self, content=CONTENT, replace=(), add=b""):
        """A PDF with the structure that Chrome writes, after the replacements."""

        def stream(data, extra=b""):
            data = zlib.compress(data)
            return b"<<%s/Filter /FlateDecode\n/Length %d>> stream\n%s\nendstream" % (
                extra, len(data), data,
            )

        objects = {
            2: b"<</Type /Page\n/Resources <</ExtGState <</G3 3 0 R>>\n/XObject <</X9 9 0 R>>\n"
            b"/Font <</F4 4 0 R>>>>\n/Contents 5 0 R\n/Parent 1 0 R>>",
            1: b"<</Type /Pages\n/Count 1\n/Kids [2 0 R]>>",
            4: b"<</Type /Font\n/Subtype /Type0\n/BaseFont /AAAAAA+Sample-Regular\n"
            b"/Encoding /Identity-H\n/DescendantFonts [6 0 R]>>",
            5: stream(content),
            6: b"<</Type /Font\n/FontDescriptor 7 0 R\n/Subtype /CIDFontType2\n"
            b"/CIDToGIDMap /Identity>>",
            7: b"<</Type /FontDescriptor\n/FontFile2 8 0 R>>",
            8: stream(self.FONT, b"/Length1 1\n"),
            9: b"<</Type /XObject\n/Subtype /Image\n/Length 0>> stream\n\nendstream",
        }
        pdf = b"%PDF-1.4\n" + b"".join(
            b"%d 0 obj\n%s\nendobj\n" % item for item in objects.items()
        )
        for old, new in replace:
            self.assertEqual(pdf.count(old), 1, old)
            pdf = pdf.replace(old, new)
        return pdf + add

    def test_every_glyph_of_a_known_structure_is_found(self):
        ((name, (glyphs, _)),) = drawn_glyphs(self.pdf()).items()
        self.assertEqual((name, glyphs), ("Sample-Regular", {5, 6, 7, 8}))
        # An empty box is found wherever it is drawn.
        for box in (b"<0000> Tj", b"[<0005> 3 <00060000>] TJ"):
            content = self.CONTENT.replace(b"<0005> Tj", box)
            self.assertIn(0, drawn_glyphs(self.pdf(content))["Sample-Regular"][0])

    def test_unknown_drawing_commands_are_an_error(self):
        for replacement in (
            b"(text) Tj",
            b"[(text)] TJ",
            b"<0005> '",
            b'1 1 <0005> "',
            b"<000501> Tj",
            b"<FFFE> Tj",
            b"3 Tr <0005> Tj",
            b"/F8 9 Tf <0005> Tj",
            b"BI /W 1 ID x EI",
            b"/X8 Do",
            b"% <0005> Tj",
        ):
            with self.subTest(replacement), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(self.CONTENT.replace(b"<0005> Tj", replacement)))
        for content in (b"", b"q\nQ\n", b"BT <0005> Tj ET"):
            with self.subTest(content), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(content))

    def test_unknown_structures_are_an_error(self):
        second = zlib.compress(b"BT /F4 9 Tf <0000> Tj ET")
        for name, old, new in (
            ("text in a reusable form", b"/Subtype /Image", b"/Subtype /Form"),
            ("several content streams", b"/Contents 5 0 R", b"/Contents [5 0 R 9 0 R]"),
            ("a missing page", b"/Count 1", b"/Count 2"),
            ("no page", b"/Type /Page\n", b"/Type /Other\n"),
            ("patterns", b"/XObject <<", b"/Pattern <</P1 9 0 R>>\n/XObject <<"),
            ("annotations", b"/Parent 1 0 R", b"/Annots [9 0 R]\n/Parent 1 0 R"),
            ("a font drawn by commands", b"/Subtype /Type0", b"/Subtype /Type3"),
            ("another encoding", b"/Identity-H", b"/WinAnsiEncoding"),
            ("renumbered glyphs", b"/CIDToGIDMap /Identity", b"/CIDToGIDMap 9 0 R"),
            ("another font format", b"/FontFile2", b"/FontFile3"),
            ("another compression", b"/Length1 1\n/Filter /FlateDecode", b"/Filter /LZWDecode"),
            ("an uncompressed font", b"/Length1 1\n/Filter /FlateDecode", b"/Length1 1"),
        ):
            with self.subTest(name), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(replace=[(old, new)]))
        for name, add in (
            ("a replaced object", b"5 0 obj\n<</Filter /FlateDecode>> stream\n" + second),
            ("compressed objects", b"10 0 obj\n<</Type /ObjStm>>\nendobj\n"),
            ("encryption", b"trailer\n<</Encrypt 10 0 R>>"),
        ):
            with self.subTest(name), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(add=add))
        with self.assertRaises(UninspectablePDF):
            drawn_glyphs(self.pdf()[:600])

    def with_hidden_box(self, key):
        """An empty box in a repeated pattern that the page lists under this key."""
        box = zlib.compress(b"BT /F4 9 Tf <0000> Tj ET")
        return self.pdf(
            self.CONTENT + b"/Pattern cs /P1 scn 0 0 100 100 re f\n",
            [(b"/XObject <<", key + b" <</P1 10 0 R>>\n/XObject <<")],
            b"10 0 obj\n<</PatternType 1\n/Filter /FlateDecode\n/Length %d>> stream\n"
            b"%s\nendstream\nendobj\n" % (len(box), box),
        )

    def test_a_pattern_is_an_error_however_its_name_is_written(self):
        for key in (
            b"/Pattern",
            b"/Patt#65rn",
            b"/#50attern",
            b"/Patter#6E",
            b"/Patter#6e",
            b"/P#61#74t#65rn",
            b"/#50#61#74#74#65#72#6E",
        ):
            with self.subTest(key), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.with_hidden_box(key))

    def test_malformed_name_escapes_are_an_error(self):
        for key in (b"/Pattern#", b"/Patt#6", b"/Patt#6grn", b"/Patt#zzrn", b"/Patt##65rn", b"/#"):
            with self.subTest(key), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(replace=[(b"/XObject <<", key + b" 1\n/XObject <<")]))

    def test_other_escaped_names_are_an_error(self):
        for name, old, new in (
            ("annotations", b"/Parent 1 0 R", b"/Ann#6fts [9 0 R]\n/Parent 1 0 R"),
            ("a form", b"/Subtype /Image", b"/Subtype /F#6Frm\n/Old <</Subtype /Image>>"),
            ("a decoding option", b"/Length1 1\n", b"/Decode#50arms <<>>\n"),
            ("a font on the page", b"/F4 4 0 R", b"/F#34 9 0 R\n/F4 4 0 R"),
            ("a drawn object", b"/X9 9 0 R", b"/X#39 9 0 R\n/X9 9 0 R"),
            ("the content", b"/Contents 5 0 R", b"/Content#73 9 0 R\n/Contents 5 0 R"),
        ):
            with self.subTest(name), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(replace=[(old, new)]))
        for name, add in (
            ("another page", b"10 0 obj\n<</Type /P#61ge\n/Contents 5 0 R>>\nendobj\n"),
            ("compressed objects", b"10 0 obj\n<</Type /Obj#53tm>>\nendobj\n"),
            ("encryption", b"trailer\n<</Encr#79pt 10 0 R>>"),
        ):
            with self.subTest(name), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(add=add))
        for old, new in ((b"/F4 22", b"/F#34 22"), (b"/X9 Do", b"/X#39 Do"), (b"/P <<", b"/#50 <<")):
            with self.subTest(new), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.pdf(self.CONTENT.replace(old, new)))

    def with_graphics_state(self, entry):
        """The page uses this graphics state, and a form with an empty box exists."""
        box = zlib.compress(b"BT /F4 9 Tf <0000> Tj ET")
        return self.pdf(
            add=b"3 0 obj\n<</ca 1\n%s\n/BM /Normal>>\nendobj\n"
            b"10 0 obj\n<</Type /XObject\n/Subtype /Form\n/Filter /FlateDecode\n"
            b"/Length %d>> stream\n%s\nendstream\nendobj\n" % (entry, len(box), box)
        )

    def test_soft_masks_are_an_error(self):
        for entry in (
            b"/SMask <</Type /Mask\n/S /Luminosity\n/G 10 0 R>>",
            b"/SMask<</S/Alpha/G 10 0 R>>",
            b"/SMask 11 0 R",
            # Only the name None turns a soft mask off.
            b"/SMask /NoneSuch",
            b"/SMask /None-1",
            b"/SMask null",
            # Escaped names are refused before they are compared.
            b"/SM#61sk <</S /Luminosity\n/G 10 0 R>>",
            b"/#53Mask 11 0 R",
            b"/SMask /N#6fne",
        ):
            with self.subTest(entry), self.assertRaises(UninspectablePDF):
                drawn_glyphs(self.with_graphics_state(entry))
        for entry in (b"/SMask 10 0 R", b"/SMaskInData 1", b"/SM#61sk 10 0 R"):
            with self.subTest(image=entry), self.assertRaises(UninspectablePDF):
                drawn_glyphs(
                    self.pdf(replace=[(b"/Subtype /Image", b"/Subtype /Image\n" + entry)])
                )

    def test_a_soft_mask_that_is_turned_off_is_accepted(self):
        for entry in (b"/SMask /None", b"/SMask/None", b"/SMask\n/None"):
            with self.subTest(entry):
                drawn = drawn_glyphs(self.with_graphics_state(entry))
                self.assertEqual(drawn["Sample-Regular"][0], {5, 6, 7, 8})

    def test_a_number_sign_outside_a_name_is_not_an_escape(self):
        title = b"10 0 obj\n<</Title (C# worker - CV)>>\nendobj\n"
        # Compressed data can contain anything, also what looks like an escaped name.
        data = b"11 0 obj\n<</Length 9>> stream\n/Patt#65n\nendstream\nendobj\n"
        self.assertEqual(
            drawn_glyphs(self.pdf(add=title + data))["Sample-Regular"][0], {5, 6, 7, 8}
        )


class BundledFontRangeTests(unittest.TestCase):
    """The ranges in the template against the characters that the font has."""

    def setUp(self):
        template = Path(services.__file__).parent / "templates/profiles/worker_cv.html"
        self.ranges = [
            {
                character
                for first, last in re.findall(
                    r"U\+([0-9A-F]+)(?:-([0-9A-F]+))?", declaration
                )
                for character in range(int(first, 16), int(last or first, 16) + 1)
            }
            for declaration in re.findall(r"unicode-range:([^;]+);", template.read_text())
        ]
        self.fonts = [
            set(TTFont(services.FONT_DIR / f"NotoSansDevanagari-{weight}.ttf").getBestCmap())
            for weight in ("Regular", "Bold")
        ]

    def test_both_weights_have_the_same_ranges(self):
        self.assertEqual(len(self.ranges), 2)
        self.assertEqual(*self.ranges)
        self.assertEqual(*self.fonts)

    def test_no_devanagari_character_of_the_font_is_left_out(self):
        devanagari = {
            character
            for character in self.fonts[0]
            if "Deva" in unicodedata.script_extension(chr(character))
        }
        self.assertIn(0x20F0, devanagari)
        # The modifier apostrophe is also used in Latin text, and DejaVu Sans has it.
        self.assertEqual(devanagari - self.ranges[0], {0x02BC})
        # Both joining controls, and the circle that carries a sign without a letter.
        self.assertLessEqual({0x200C, 0x200D, 0x25CC}, self.ranges[0])

    def test_text_of_other_scripts_is_left_to_other_fonts(self):
        others = {
            character
            for character in self.ranges[0]
            if "Deva" not in unicodedata.script_extension(chr(character))
        }
        # Accents in the Devanagari block and Vedic signs that Unicode shares between
        # scripts are fine; Latin letters, digits and the space are not.
        self.assertLessEqual(
            others - {0x0953, 0x0954} - set(range(0x1CD0, 0x1CFA)) - set(range(0xA8E0, 0xA900)),
            {0x200C, 0x200D, 0x25CC},
        )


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
        # Joined letters, signs on every side of a letter, digits, English, and the
        # one mark (U+20F0) that is encoded outside the blocks for Devanagari.
        address = "वडा नं. ५, क्षेत्रपाटी, काठमाडौं २०८३, ग\u20f0, Ward 17"
        pdf = self.render(NEPALI_NAME, address)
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
        self.assert_draws(drawn, "NotoSansDevanagari-Regular", "वडनपटकठम५२०८३\u20f0")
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
