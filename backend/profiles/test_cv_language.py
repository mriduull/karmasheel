"""The CV in English and Nepali: wording, requests and drawn PDFs."""

import re
import subprocess
from html import escape
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from taxonomy.models import Category, SkillTag, Subcategory

from . import cv_text, services
from .models import EmployerProfile, WorkerProfile
from .test_cv_pdf_security import (
    NEPALI_ADDRESS,
    NEPALI_NAME,
    BrowserFontTests,
    CVTestsBase,
    TTFont,
    drawn_glyphs,
    needs_poppler,
    needs_weasyprint,
    pdf_fonts,
    weasyprint,
)


class LabelTests(SimpleTestCase):
    def test_every_label_exists_in_both_languages(self):
        english, nepali = cv_text.LABELS["en"], cv_text.LABELS["ne"]
        self.assertEqual(set(english), set(nepali))
        for key, text in nepali.items():
            self.assertRegex(text, r"^[\u0900-\u097F ]+$", key)

    def test_values(self):
        for language, expected in {
            "en": ["1 year", "2 years", "4.5/5 from 1 rating", "4.5/5 from 2 ratings",
                   "Not rated yet", "NPR 1200.00", "10 km"],
            "ne": ["1 वर्ष", "2 वर्ष", "5 मध्ये 4.5 (1 वटा रेटिङ)", "5 मध्ये 4.5 (2 वटा रेटिङ)",
                   "अहिलेसम्म रेटिङ आएको छैन", "रु. 1200.00", "10 किमि"],
        }.items():
            self.assertEqual(
                [
                    cv_text.years(1, language),
                    cv_text.years(2, language),
                    cv_text.rating(4.5, 1, language),
                    cv_text.rating(4.5, 2, language),
                    cv_text.rating(None, 0, language),
                    cv_text.wage("1200.00", language),
                    cv_text.distance(10, language),
                ],
                expected,
            )


class CVLanguageBase(CVTestsBase):
    """A worker with one skill that has a Nepali name and one that does not."""

    def setUp(self):
        super().setUp()
        self.wiring = SkillTag.objects.get(name="Panel Wiring")
        self.wiring.name_ne = "बिजुलीको प्यानल जडान"
        self.wiring.save()
        self.subcategory = self.wiring.subcategory
        self.subcategory.name_ne = "बिजुलीको काम"
        self.subcategory.save()
        self.profile.skills.add(
            SkillTag.objects.create(name="Rope Work", subcategory=self.subcategory)
        )

    def get(self, view, query="", username="cv-worker", password="WorkerPassword123!"):
        token = self.client.post(
            reverse("accounts:login"), {"username": username, "password": password}
        ).json()["access"]
        return self.client.get(
            reverse(f"profiles:{view}") + query, headers={"authorization": f"Bearer {token}"}
        )


class NepaliWordingTests(CVLanguageBase):
    def summary(self, **values):
        for name, value in values.items():
            setattr(self.profile, name, value)
        return services.generate_worker_summary(self.profile, "ne")

    def test_summary_states_the_same_facts(self):
        self.assertEqual(
            self.summary(),
            "4 वर्षको अनुभव भएको कामदार। कामको क्षेत्र: बिजुलीको काम। "
            "जानेका काम: बिजुलीको प्यानल जडान, Rope Work। अहिले काम गर्न सक्ने।",
        )

    def test_summary_leaves_out_what_is_missing(self):
        # As in English, the field of work is part of the experience.
        self.assertNotIn("कामको क्षेत्र", self.summary(experience_years=0))
        self.profile.skills.clear()
        self.assertEqual(self.summary(is_available=False), "कामदार। अहिले नयाँ काम गर्न नसक्ने।")

    def test_summary_names_no_more_skills_than_in_english(self):
        for number in range(10):
            self.profile.skills.add(
                SkillTag.objects.create(
                    name=f"A{number}", name_ne=f"सीप {number}", subcategory=self.subcategory
                )
            )
        self.assertEqual(self.summary().count("सीप"), services.MAX_SUMMARY_SKILLS)

    def test_a_field_without_a_nepali_name_is_in_english(self):
        self.subcategory.name_ne = ""
        self.subcategory.save()
        self.assertIn("कामको क्षेत्र: CV Wiring।", self.summary())

    def test_what_the_worker_wrote_is_never_changed(self):
        self.user.first_name, self.user.last_name = "Ram <b>", "Electrical"
        self.profile.address = "Panel Wiring Road, Ward 5 & नेपाल"
        for language in cv_text.CV_LANGUAGES:
            html = services.render_worker_cv_html(self.profile, language)
            self.assertIn(escape("Ram <b> Electrical"), html)
            self.assertIn(escape(self.profile.address), html)

    def test_html_declares_the_language_of_each_part(self):
        html = services.render_worker_cv_html(self.profile, "ne")
        self.assertIn('<html lang="ne">', html)
        self.assertIn('<h1 lang="en">Ramesh Shrestha</h1>', html)
        self.assertIn('<li lang="en">Rope Work</li>', html)
        self.assertIn("<li>बिजुलीको प्यानल जडान</li>", html)

    def test_headings_have_no_letter_spacing(self):
        """English headings have it. In Nepali it breaks the line that joins letters."""

        html = services.render_worker_cv_html(self.profile, "ne")
        rules = html[html.rindex(".section h2 {") :]
        self.assertIn("letter-spacing: normal", rules[: rules.index("}")])

    def test_no_english_wording_is_left(self):
        html = services.render_worker_cv_html(self.profile, "ne")
        for key, text in cv_text.LABELS["en"].items():
            if key != "title":
                self.assertNotIn(f">{text}<", html)
        for text in ("Worker with", "years", " km", "NPR"):
            self.assertNotIn(text, html)

    def test_missing_details_are_worded_in_nepali(self):
        self.profile.address = ""
        self.profile.skills.clear()
        html = services.render_worker_cv_html(self.profile, "ne")
        for key in ("no_address", "no_skills", "not_rated", "unverified"):
            self.assertIn(cv_text.LABELS["ne"][key], html)
        for key in ("wage", "radius"):
            self.assertNotIn(cv_text.LABELS["ne"][key], html)


class SummaryTradeTests(CVTestsBase):
    """The trade in the summary is chosen by name, before it is translated."""

    def setUp(self):
        super().setUp()
        self.profile.skills.clear()
        self.plumbing = self.trade("A", "Plumbing", "धारा र पाइपको काम", "P1", "P2")
        self.first = self.trade("B", "Electrical", "बिजुलीको काम", "E1", "E2")
        self.second = self.trade("C", "Electrical", "बिजुलीको काम", "E3", "E4")

    def trade(self, category, name, name_ne, *skills):
        subcategory = Subcategory.objects.create(
            category=Category.objects.create(name=category), name=name, name_ne=name_ne
        )
        for skill in skills:
            self.profile.skills.add(
                SkillTag.objects.create(name=skill, subcategory=subcategory)
            )
        return subcategory

    def summaries(self, *order):
        """Both summaries, with the skills in this order of trades."""
        skills = list(self.profile.skills.select_related("subcategory"))
        skills.sort(key=lambda skill: (order.index(skill.subcategory), skill.name))
        with patch.object(type(self.profile.skills), "all", lambda _: skills):
            return [services.generate_worker_summary(self.profile, code) for code in ("en", "ne")]

    def test_trades_with_one_name_are_counted_together(self):
        english, nepali = self.summaries(self.plumbing, self.first, self.second)
        self.assertIn("4 years of experience in electrical work", english)
        self.assertIn("कामको क्षेत्र: बिजुलीको काम।", nepali)

    def test_the_first_trade_wins_a_tie(self):
        self.profile.skills.remove(*SkillTag.objects.filter(subcategory=self.second))
        english, nepali = self.summaries(self.plumbing, self.first)
        self.assertIn("in plumbing work", english)
        self.assertIn("धारा र पाइपको काम", nepali)
        english, nepali = self.summaries(self.first, self.plumbing)
        self.assertIn("in electrical work", english)
        self.assertIn("बिजुलीको काम", nepali)

    def test_nepali_name_of_trades_with_one_name(self):
        order = (self.plumbing, self.first, self.second)
        for names, expected in (
            (("", "बिजुलीको काम"), "बिजुलीको काम"),
            (("", ""), "Electrical"),
            # Two meanings: naming either would say more than the English CV.
            (("बिजुलीको काम", "गाडीको बिजुली"), "Electrical"),
        ):
            for trade, name in zip((self.first, self.second), names):
                trade.name_ne = name
                trade.save()
            with self.subTest(names):
                self.assertIn(f"कामको क्षेत्र: {expected}।", self.summaries(*order)[1])


class CVLanguageRequestTests(CVLanguageBase):
    def test_a_request_without_a_language_is_english(self):
        for query in ("", "?language=en"):
            html = self.get("worker_cv_preview", query).content.decode()
            self.assertIn('<html lang="en">', html)
            self.assertIn("Worker with 4 years of experience in cv wiring work", html)
            self.assertNotRegex(html, r"[\u0900-\u097F]")
            pdf = self.get("worker_cv_pdf", query)
            self.assertIn(b"PROFESSIONAL SUMMARY", pdf.content)
            self.assertIn('filename="cv-ramesh-shrestha.pdf"', pdf["Content-Disposition"])

    def test_browser_language_is_not_used(self):
        token = self.client.post(
            reverse("accounts:login"),
            {"username": "cv-worker", "password": "WorkerPassword123!"},
        ).json()["access"]
        response = self.client.get(
            reverse("profiles:worker_cv_preview"),
            headers={"authorization": f"Bearer {token}", "accept-language": "ne"},
        )
        self.assertIn('<html lang="en">', response.content.decode())

    def test_nepali_preview(self):
        response = self.get("worker_cv_preview", "?language=ne")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("छोटो परिचय", response.content.decode())

    def test_nepali_download_headers(self):
        for first_name, filename in (
            ("Ramesh", "cv-ramesh-ne.pdf"),
            ("रमेश", f"cv-{self.user.id}-ne.pdf"),
        ):
            self.user.first_name, self.user.last_name = first_name, ""
            self.user.save()
            with patch("profiles.views.render_worker_cv_pdf", return_value=b"%PDF") as render:
                response = self.get("worker_cv_pdf", "?language=ne")
            self.assertEqual(render.call_args.args[1], "ne")
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertEqual(
                response["Content-Disposition"], f'attachment; filename="{filename}"'
            )

    def test_unsupported_languages_are_refused(self):
        for view in ("worker_cv_preview", "worker_cv_pdf"):
            for value in ("", "hi", "NE", "ne-NP", "नेपाली", "../en"):
                with self.subTest(view=view, value=value):
                    response = self.get(view, f"?language={value}")
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(
                        response.json()["localization"][0]["code"], "cv_language_unsupported"
                    )
                    self.assertNotIn("Content-Disposition", response)

    def test_language_does_not_open_the_cv_to_others(self):
        employer = get_user_model().objects.create_user(
            username="cv-employer",
            phone_number="9822222222",
            password="EmployerPassword123!",
            role="EMPLOYER",
        )
        EmployerProfile.objects.create(user=employer)
        for view in ("worker_cv_preview", "worker_cv_pdf"):
            for query in ("?language=ne", "?language=xx"):
                url = reverse(f"profiles:{view}") + query
                self.assertEqual(self.client.get(url).status_code, 401)
                self.assertEqual(
                    self.get(view, query, "cv-employer", "EmployerPassword123!").status_code, 403
                )

    def test_another_language_needs_no_more_queries(self):
        def queries(language):
            profile = WorkerProfile.objects.select_related("user").prefetch_related(
                "skills__subcategory"
            ).get(pk=self.profile.pk)
            with CaptureQueriesContext(connection) as found:
                services.render_worker_cv_html(profile, language)
            return len(found)

        self.assertEqual(queries("ne"), queries("en"))


@override_settings(CV_PDF_ENGINE="basic")
class NepaliCVWithoutNepaliRendererTests(CVLanguageBase):
    """ReportLab, which the Render deployment uses, can never make a Nepali CV."""

    def refusal(self, query):
        with self.assertLogs("profiles.services", "ERROR"):
            response = self.get("worker_cv_pdf", query)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("Content-Disposition", response)
        return response.json()["localization"][0]["code"]

    def test_refused_even_if_everything_stored_is_english(self):
        self.profile.skills.clear()
        with patch.object(services, "_build_reportlab_pdf", side_effect=AssertionError):
            self.assertEqual(self.refusal("?language=ne"), "cv_pdf_nepali_unavailable")
        self.assertEqual(self.get("worker_cv_pdf").status_code, 200)

    def test_english_is_only_offered_if_it_works(self):
        self.profile.address = NEPALI_ADDRESS
        self.profile.save()
        self.assertEqual(self.refusal("?language=ne"), "cv_pdf_unavailable")
        self.assertEqual(self.refusal(""), "cv_pdf_unavailable")

    def test_english_ignores_a_category_name_it_does_not_show(self):
        other = Subcategory.objects.create(category=self.subcategory.category, name="घर")
        self.profile.skills.add(SkillTag.objects.create(name="Zinc Work", subcategory=other))
        self.assertEqual(self.get("worker_cv_pdf").status_code, 200)

    def test_refused_if_the_other_renderers_fail(self):
        for engine in ("auto", "weasyprint", "browser"):
            with (
                self.subTest(engine),
                override_settings(CV_PDF_ENGINE=engine, CV_PDF_ALLOW_BROWSER=True),
                patch.object(services, "_render_pdf_with_weasyprint", return_value=None),
                patch.object(services, "_render_pdf_with_browser", return_value=None),
                self.assertLogs("profiles.services", "ERROR"),
                self.assertRaises(services.CVRenderingUnavailable),
            ):
                services.render_worker_cv_pdf(self.profile, "ne")


def many_skills(subcategory, count):
    """Long names with joined letters, signs, digits and punctuation."""
    return [
        SkillTag.objects.create(
            name=f"Long {number:03d}",
            name_ne=f"{number:03d} ज्येष्ठ नागरिकको हेरचाह, सर्किट ब्रेकर (क्षेत्र) र निर्माण",
            subcategory=subcategory,
        )
        for number in range(count)
    ]


def pdf_pages(pdf):
    text = subprocess.run(
        ["pdftotext", "-layout", "-", "-"], input=pdf, capture_output=True, check=True
    ).stdout.decode()
    return text.rstrip("\f").split("\f")


def downloaded_html(profile, language):
    """What the download draws. Unlike the preview it brings its own Nepali fonts, so
    the lines do not depend on the fonts of the computer."""

    with (
        patch.object(services, "_render_pdf_with_weasyprint", return_value=b"") as weasy,
        patch.object(services, "_render_pdf_with_browser", return_value=b"") as browser,
    ):
        services.render_worker_cv_pdf(profile, language)
    return (weasy.call_args or browser.call_args).args[0]


def check_last_heading(test, render, skills):
    """Move the end of the page through the last heading, in steps smaller than it.

    With this number of skills, the last section starts near the end of the page.
    """

    test.profile.skills.set(many_skills(test.profile.skills.first().subcategory, skills))
    html = downloaded_html(test.profile, "ne")
    test.assertIn("@font-face", html)
    # Copied Nepali text is not always exact, so the heading is found by a marker.
    heading = "HEADING"
    html = html.replace(f"<h2>{cv_text.LABELS['ne']['work']}</h2>", f"<h2>{heading}</h2>")
    start = html.rindex('<div class="section">')
    pages_with_heading = set()
    for height in range(90, 211, 24):
        spacer = f'<div style="height: {height}px"></div>'
        pages = pdf_pages(render(html[:start] + spacer + html[start:]))
        for number, page in enumerate(pages):
            lines = page.strip().splitlines()
            test.assertNotEqual(lines[-1].strip(), heading, height)
            if heading in page:
                pages_with_heading.add(number)
    test.assertEqual(pages_with_heading, {0, 1})


@needs_weasyprint
@override_settings(CV_PDF_ENGINE="weasyprint")
class WeasyPrintNepaliCVTests(CVLanguageBase):
    def setUp(self):
        super().setUp()
        browser = patch.object(services, "_render_pdf_with_browser", side_effect=AssertionError)
        browser.start()
        self.addCleanup(browser.stop)

    def test_download_draws_every_label(self):
        self.profile.expected_wage, self.profile.preferred_travel_radius_km = "1200.00", 10
        self.profile.save()
        response = self.get("worker_cv_pdf", "?language=ne")
        self.assertEqual(response.status_code, 200)
        self.assert_valid_pdf(response.content)
        fonts = pdf_fonts(response.content)
        self.assertEqual(sum("CV-Devanagari" in name for name in fonts), 2, fonts)
        for name, used in fonts.items():
            # Glyph 0 is the empty box that stands for a missing character.
            self.assertNotIn(0, used, name)

    @needs_poppler
    def test_long_labels_over_several_pages(self):
        self.profile.skills.set(many_skills(self.subcategory, 60))
        pages = pdf_pages(services.render_worker_cv_pdf(self.profile, "ne"))
        self.assertGreater(len(pages), 1)
        for number in range(60):
            # In the list of skills, once. The first few are also in the summary.
            found = sum(len(re.findall(rf"\b{number:03d}\b", page)) for page in pages)
            self.assertEqual(found, 2 if number < services.MAX_SUMMARY_SKILLS else 1, number)

    @needs_poppler
    def test_no_heading_is_left_at_the_end_of_a_page(self):
        check_last_heading(self, lambda html: weasyprint.HTML(string=html).write_pdf(), 24)

    def test_text_without_spaces_stays_on_the_page(self):
        self.user.first_name, self.user.last_name = "क" * 150, "ख" * 150
        self.profile.address = "अ" * 250
        self.store_valid_photo()
        html = services.render_worker_cv_html(self.profile, "ne")
        for page in weasyprint.HTML(string=html).render().pages:
            for box in page._page_box.descendants():
                if hasattr(box, "text"):
                    self.assertLessEqual(box.position_x + box.width, page.width, box.text[:20])


class BrowserNepaliCVTests(BrowserFontTests):
    """The same drawn-glyph checks for a CV whose own words are Nepali."""

    # Only the setup and the helpers of the parent class are wanted here.
    test_browser_still_renders_a_nepali_cv = None
    test_nepali_name_is_drawn_joined = None
    test_english_cv_keeps_its_font = None
    test_a_missing_character_is_detected = None

    def test_every_character_of_every_label_is_drawn(self):
        """Labels of all states: a complete profile, then an empty one."""

        self.user.first_name, self.user.last_name = NEPALI_NAME.split()
        self.user.is_contact_verified = True
        self.profile.address = "वडा नं. ५, काठमाडौं २०८३, Ward 17"
        self.profile.expected_wage, self.profile.preferred_travel_radius_km = "1200.00", 10
        self.profile.skills.set(many_skills(SkillTag.objects.get().subcategory, 45))
        full = drawn_glyphs(services.render_worker_cv_pdf(self.profile, "ne"))
        self.profile.address, self.profile.is_available = "", False
        self.user.is_contact_verified = False
        self.profile.skills.clear()
        empty = drawn_glyphs(services.render_worker_cv_pdf(self.profile, "ne"))

        for drawn in (full, empty):
            self.assert_no_empty_boxes(drawn)
        self.assert_draws(full, "NotoSansDevanagari-Bold", "छटपरचयमकववणस")
        self.assert_draws(full, "NotoSansDevanagari-Regular", "फनजअभवऔसतरट।२०३")
        # The font has Nepali forms of these, used because the CV declares Nepali.
        regular = TTFont(services.FONT_DIR / "NotoSansDevanagari-Regular.ttf")
        for name in ("five-deva.NEP", "eight-deva.NEP"):
            self.assertIn(regular.getGlyphID(name), full["NotoSansDevanagari-Regular"][0])
        self.assert_draws(full, "DejaVuSans", "Ward1719811111111120000():")
        self.assert_draws(empty, "NotoSansDevanagari-Regular", "ठगनरखएकछपणसक")
        for name in ("NotoSansDevanagari-Bold", "NotoSansDevanagari-Regular"):
            font = TTFont(services.FONT_DIR / f"{name}.ttf")
            plain = {font.getGlyphID(glyph) for glyph in font.getBestCmap().values()}
            self.assertTrue(full[name][0] - plain, f"{name} was not shaped")

    @needs_poppler
    def test_no_heading_is_left_at_the_end_of_a_page(self):
        check_last_heading(self, lambda html: services.print_to_pdf(self.browser, html), 24)


class RealTaxonomyTests(CVTestsBase):
    def test_every_stored_nepali_name_can_be_shown(self):
        """The bundled fonts have every character of the shipped Nepali names."""

        call_command("seed_taxonomy", stdout=StringIO())
        call_command("load_taxonomy_translations", stdout=StringIO())
        names = [
            name
            for model in (Category, Subcategory, SkillTag)
            for name in model.objects.exclude(name_ne="").values_list("name_ne", flat=True)
        ]
        self.assertGreater(len(names), 300)
        needed = {ord(letter) for letter in "".join(names) if "\u0900" <= letter <= "\u097f"}
        for weight in ("Regular", "Bold"):
            font = TTFont(services.FONT_DIR / f"NotoSansDevanagari-{weight}.ttf")
            self.assertLessEqual(needed, set(font.getBestCmap()))
