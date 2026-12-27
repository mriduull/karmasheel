"""The administration in Nepali: what changes, and everything that must not."""

import re
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from unittest import skipUnless
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from applications.models import Application, Rating
from config.admin_language import APPS, translate_message
from config.api_messages import message
from jobs.models import JobPost
from profiles.models import EmployerProfile, WorkerProfile
from taxonomy.models import (
    Category,
    DatasetAlias,
    EscoDatasetRelease,
    EscoSkill,
    LocalSkillEscoMapping,
    SkillAlias,
    SkillTag,
    Subcategory,
    UnmatchedSkillTerm,
)

User = get_user_model()
LOCALE = settings.BASE_DIR / "locale/ne/LC_MESSAGES"
LANGUAGE_URL = "/admin/language/"


class CatalogueTests(SimpleTestCase):
    def test_every_name_of_the_project_has_a_nepali_text(self):
        missing = set()

        def check(text):
            with translation.override(None):
                english = str(text)
            with translation.override("ne"):
                if english and str(text) == english and english not in {"ID", "Gemini"}:
                    missing.add(english)

        for label in APPS:
            check(apps.get_app_config(label).verbose_name)
        for model in admin.site._registry:
            check(model._meta.verbose_name)
            check(model._meta.verbose_name_plural)
            for field in (*model._meta.fields, *model._meta.many_to_many):
                for text in (field.verbose_name, field.help_text):
                    check(text)
                for _, name in field.flatchoices:
                    check(name)
        self.assertEqual(missing, set())

    def test_translations_keep_the_placeholders(self):
        placeholder = re.compile(r"%\(\w+\)[sdr]|%[sd]|\{\w*\}")
        for name in ("django", "djangojs"):
            text = re.sub(r'"\n"', "", (LOCALE / f"{name}.po").read_text())
            found = re.findall(r'^msgid "(.+)"\n(?:msgid_plural .*\n)?((?:msgstr.*\n?)+)', text, re.M)
            self.assertGreater(len(found), 50)
            for english, nepali in found:
                for line in nepali.strip().splitlines():
                    self.assertEqual(
                        set(placeholder.findall(line)), set(placeholder.findall(english)), english
                    )
                    self.assertNotIn('""', line, english)

    @skipUnless(shutil.which("msgfmt"), "Needs GNU gettext")
    def test_compiled_files_are_up_to_date(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("django", "djangojs"):
                compiled = Path(folder) / f"{name}.mo"
                subprocess.run(
                    ["msgfmt", "--check-format", "-o", compiled, LOCALE / f"{name}.po"], check=True
                )
                self.assertEqual(
                    compiled.read_bytes(), (LOCALE / f"{name}.mo").read_bytes(), f"Run msgfmt: {name}"
                )

    def test_photo_errors_are_translated_with_their_values(self):
        error = message("photo_webp_too_large", megapixels="4")
        self.assertEqual(translate_message(error), str(error))
        with translation.override("ne"):
            self.assertRegex(translate_message(error), r"^WebP फोटो 4 मेगापिक्सेल")


class AdminLanguageBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser(
            username="root1", phone_number="9800000100", password="RootPassword123!"
        )
        worker = User.objects.create_user(
            username="w1", phone_number="9800000101", password="x", role="WORKER"
        )
        employer = User.objects.create_user(
            username="e1", phone_number="9800000102", password="x", role="EMPLOYER"
        )
        cls.worker = WorkerProfile.objects.create(user=worker)
        cls.employer = EmployerProfile.objects.create(user=employer)
        category = Category.objects.create(name="C1")
        cls.subcategory = Subcategory.objects.create(category=category, name="S1")
        cls.skill = SkillTag.objects.create(subcategory=cls.subcategory, name="K1")
        cls.job = JobPost.objects.create(
            employer=cls.employer,
            title="J1",
            category=category,
            subcategory=cls.subcategory,
            description="D1",
            address="A1",
            latitude=27,
            longitude=85,
            wage_type="DAILY",
            wage_amount=1000,
            work_type="CONTRACT",
        )
        cls.application = Application.objects.create(worker=cls.worker, job=cls.job)
        cls.rating = Rating.objects.create(
            application=cls.application,
            reviewer=worker,
            reviewed_user=employer,
            direction=Rating.Direction.values[0],
            score=5,
        )
        cls.term = UnmatchedSkillTerm.objects.create(
            raw_term="T1", normalized_term="t1", best_candidate=cls.skill
        )

    def setUp(self):
        self.client.force_login(self.superuser)

    def choose(self, language, **data):
        return self.client.post(LANGUAGE_URL, {"language": language, "next": "/admin/", **data})


class LanguageChoiceTests(AdminLanguageBase):
    def test_english_is_the_default_whatever_the_browser_asks_for(self):
        response = self.client.get("/admin/", headers={"accept-language": "ne"})
        self.assertContains(response, "Workforce Matching Administration")
        self.assertContains(response, '<html lang="en-us"')
        self.assertContains(response, 'value="en" lang="en" aria-pressed="true"')

    def test_the_choice_is_kept_and_can_be_changed_back(self):
        response = self.choose("ne", next="/admin/jobs/jobpost/?status__exact=ACTIVE")
        self.assertRedirects(response, "/admin/jobs/jobpost/?status__exact=ACTIVE")
        for _ in range(2):
            response = self.client.get("/admin/")
            self.assertContains(response, '<html lang="ne"')
            self.assertContains(response, "Workforce Matching व्यवस्थापन")
            self.assertContains(response, 'value="ne" lang="ne" aria-pressed="true"')
            self.assertEqual(response["Content-Language"], "ne")
            self.assertIn("Cookie", response["Vary"])
        self.choose("en")
        self.assertContains(self.client.get("/admin/"), '<html lang="en-us"')

    def test_the_login_page_has_the_choice_too(self):
        self.client.logout()
        self.assertContains(self.client.get("/admin/login/"), 'id="language-form"')
        self.choose("ne")
        response = self.client.post("/admin/login/", {"username": "root1", "password": "wrong"})
        self.assertContains(response, "कर्मचारी खाताको")
        self.assertNotContains(response, "Please enter")

    def test_the_cookie_is_only_sent_to_the_administration(self):
        cookie = self.choose("ne").cookies["admin_language"]
        self.assertEqual(cookie["path"], "/admin/")
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")

    def test_unknown_languages_and_other_websites_are_refused(self):
        for language in ("fr", "xx", "", "ne/../en"):
            self.choose(language)
            self.assertContains(self.client.get("/admin/"), '<html lang="en-us"')
        self.assertEqual(self.choose("ne", next="https://evil.example/").url, "/")
        self.assertEqual(self.client.get(LANGUAGE_URL).status_code, 302)

    def test_the_warning_about_unsaved_changes(self):
        """The script itself is tested in frontend/tests/adminLanguage.test.ts."""

        url = f"/admin/jobs/jobpost/{self.job.pk}/change/"
        for language, warning in (("en", "not saved will be lost"), ("ne", "सेभ नगरेका कुरा हराउँछन्")):
            self.choose(language)
            response = self.client.get(url)
            self.assertContains(response, "/accounts/admin_language.js")
            self.assertRegex(response.content.decode(), f'data-confirm="[^"]*{warning}')

    def test_the_choice_needs_a_csrf_token(self):
        client = self.client_class(enforce_csrf_checks=True)
        self.assertEqual(client.post(LANGUAGE_URL, {"language": "ne"}).status_code, 403)

    def test_the_api_stays_english(self):
        # Even if a proxy or a tool sends the cookie to every address.
        for headers in ({}, {"accept-language": "ne"}):
            self.client.cookies["admin_language"] = "ne"
            response = self.client.post(reverse("accounts:login"), {}, headers=headers)
            self.assertEqual(response.json()["username"], ["This field is required."])
            self.assertNotIn("Content-Language", response)

    def test_nepali_does_not_leak_into_the_next_request(self):
        self.choose("ne")
        self.client.get("/admin/")
        self.assertNotEqual(translation.get_language(), "ne")


class SameInBothLanguagesTests(AdminLanguageBase):
    """Permissions, decisions, provenance and history do not depend on the language."""

    def staff(self, *codenames):
        user = User.objects.create_user(
            username="staff1", phone_number="9800000103", password="x", is_staff=True
        )
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        self.client.force_login(user)

    def test_permissions(self):
        self.staff("view_jobpost", "view_unmatchedskillterm")
        term = f"/admin/taxonomy/unmatchedskillterm/{self.term.pk}/change/"
        job = f"/admin/jobs/jobpost/{self.job.pk}/"
        found = {}
        for language in ("en", "ne"):
            self.choose(language)
            found[language] = [
                self.client.get("/admin/jobs/jobpost/").status_code,
                self.client.get(job + "change/").status_code,
                self.client.post(job + "change/", {"title": "Changed"}).status_code,
                self.client.post(job + "delete/", {"post": "yes"}).status_code,
                self.client.get("/admin/accounts/user/").status_code,
                self.client.post(term, {"status": "RESOLVED"}).status_code,
            ]
            page = self.client.post(
                "/admin/taxonomy/unmatchedskillterm/",
                {"action": "reject_unmatched_terms", "_selected_action": [self.term.pk]},
            )
            found[language].append(page.status_code)
        self.assertEqual(found["en"][:6], [200, 200, 403, 403, 403, 403])
        self.assertEqual(found["ne"], found["en"])

    def test_a_worker_never_gets_in(self):
        self.client.force_login(self.worker.user)
        self.choose("ne")
        self.assertEqual(self.client.get("/admin/jobs/jobpost/").status_code, 302)

    def test_imported_records_stay_read_only(self):
        alias = SkillAlias.objects.create(phrase="p1", skill=self.skill)
        entry = DatasetAlias.objects.create(
            dataset="d1",
            entry_id="1",
            status=DatasetAlias.Status.CREATED,
            phrase="p1",
            skill=self.skill,
            alias=alias,
            load_id=uuid4(),
        )
        self.choose("ne")
        url = f"/admin/taxonomy/datasetalias/{entry.pk}/"
        self.assertEqual(self.client.get("/admin/taxonomy/datasetalias/add/").status_code, 403)
        self.assertEqual(self.client.post(url + "delete/", {"post": "yes"}).status_code, 403)
        self.client.post(url + "change/", {"phrase": "p2", "status": "ROLLED_BACK"})
        entry.refresh_from_db()
        self.assertEqual((entry.phrase, entry.status, entry.alias), ("p1", DatasetAlias.Status.CREATED, alias))

    def run_action(self, model, action, *records):
        response = self.client.post(
            f"/admin/{model}/",
            {"action": action, "_selected_action": [record.pk for record in records]},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        return [str(item) for item in response.context["messages"]]

    def test_rejecting_and_approving_a_term_in_nepali(self):
        self.choose("ne")
        model = "taxonomy/unmatchedskillterm"
        self.assertEqual(
            self.run_action(model, "reject_unmatched_terms", self.term), ["1 वटा शब्द अस्वीकार गरियो।"]
        )
        self.term.refresh_from_db()
        self.assertEqual(self.term.status, "REJECTED")
        self.assertEqual(self.term.resolved_by, self.superuser)
        self.assertIsNotNone(self.term.rejected_at)
        rejected_at = self.term.rejected_at

        # Rejecting it again changes nothing. Only an approval ends the rejection.
        self.assertEqual(
            self.run_action(model, "reject_unmatched_terms", self.term), ["0 वटा शब्द अस्वीकार गरियो।"]
        )
        self.term.refresh_from_db()
        self.assertEqual(self.term.rejected_at, rejected_at)
        self.run_action(model, "resolve_using_best_candidate", self.term)
        self.term.refresh_from_db()
        self.assertEqual((self.term.status, self.term.rejected_at), ("RESOLVED", None))
        self.assertEqual(SkillAlias.objects.get().skill, self.skill)

    def test_a_rejected_mapping_is_not_approved_in_nepali(self):
        release = EscoDatasetRelease.objects.create(version="1", source_name="x")
        esco = EscoSkill.objects.create(
            release=release, concept_uri="http://e/1", preferred_label="E1", status="released"
        )
        mapping = LocalSkillEscoMapping.objects.create(
            local_skill=self.skill, esco_skill=esco, status=LocalSkillEscoMapping.Status.REJECTED, match_method="x"
        )
        self.choose("ne")
        self.assertEqual(
            self.run_action("taxonomy/localskillescomapping", "approve_esco_mappings", mapping),
            ["0 वटा जोडी स्वीकार गरियो।"],
        )
        mapping.refresh_from_db()
        self.assertEqual(mapping.status, LocalSkillEscoMapping.Status.REJECTED)

    def test_employer_decisions_store_the_same_values(self):
        self.choose("ne")
        for action, value in (
            ("mark_verified", "VERIFIED"),
            ("mark_pending", "PENDING"),
            ("mark_rejected", "REJECTED"),
        ):
            self.run_action("profiles/employerprofile", action, self.employer)
            self.employer.refresh_from_db()
            self.assertEqual(self.employer.verification_status, value)

    def test_history_is_stored_in_english_and_shown_in_the_chosen_language(self):
        self.choose("ne")
        url = f"/admin/taxonomy/skilltag/{self.skill.pk}/"
        response = self.client.post(
            url + "change/",
            {
                "name": "K1",
                "name_ne": "सीप एक",
                "is_active": "on",
                "subcategory": self.subcategory.pk,
                "aliases-TOTAL_FORMS": 1,
                "aliases-INITIAL_FORMS": 0,
                "aliases-0-phrase": "p1",
                "aliases-0-language": "EN",
            },
        )
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        stored = LogEntry.objects.get().change_message
        self.assertIn('"fields": ["Nepali name"]', stored)
        self.assertIn('"name": "skill alias"', stored)
        self.assertContains(self.client.get(url + "history/"), "नेपाली नाम बदलियो")
        self.choose("en")
        self.assertContains(self.client.get(url + "history/"), "Changed Nepali name.")

    def test_a_deleted_rating_is_recorded_in_english(self):
        name = str(self.rating)
        self.assertRegex(name, r"^(Worker|Employer) rates (worker|employer): 5/5")
        self.choose("ne")
        self.client.post(f"/admin/applications/rating/{self.rating.pk}/delete/", {"post": "yes"})
        self.assertFalse(Rating.objects.exists())
        self.assertEqual(LogEntry.objects.get(action_flag=DELETION).object_repr, name)


class PageText(HTMLParser):
    """Text and accessible names of a page, without code and stored values."""

    def __init__(self, html):
        super().__init__()
        self.stack, self.found = [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag not in {"input", "img", "link", "meta", "br", "hr", "use", "path"}:
            self.stack.append((tag, attrs.get("lang")))
        names = ["title", "aria-label", "placeholder", "alt"]
        if tag == "input" and attrs.get("type") == "submit":
            names.append("value")
        for name in names:
            self.add(attrs.get(name))

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if not self.stack or self.stack[-1][0] not in {"script", "style"}:
            self.add(data)

    def add(self, text):
        if text and not any(language == "en" for _, language in self.stack):
            self.found.append(" ".join(text.split()))


class CoverageTests(AdminLanguageBase):
    maxDiff = None

    # Product names, formats, and the names of records, which stay as stored.
    SAME_IN_BOTH = re.compile(
        r"Workforce Matching|ESCO|ISCO|PAN/VAT|URI|\bID\b|JSON|Gemini|PDF|\(manifest\)|\(jti\)|"
        r"Latitude|Longitude|“?Control”?|“?Command”?|Mac|UTC|[ap]\.m\.|"
        r"(Worker|Employer) (profile: |rates )(worker|employer)?|application #|root1|"
        r"w1 -> J1 \(APPLIED\)|\w+\*{10,}"
    )

    def english(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return {
            text
            for text in PageText(response.content.decode()).found
            if re.search(r"[A-Za-z]{3}", self.SAME_IN_BOTH.sub("", text))
        }

    def test_no_page_of_the_administration_has_english_text_left(self):
        self.choose("ne")
        urls = ["/admin/", "/admin/password_change/"]
        for model, model_admin in admin.site._registry.items():
            base = f"/admin/{model._meta.app_label}/{model._meta.model_name}/"
            urls.append(base)
            if model_admin.has_add_permission(self.client.get("/admin/").wsgi_request):
                urls.append(base + "add/")
            record = model.objects.first()
            if record:
                urls += [f"{base}{record.pk}/{page}/" for page in ("change", "history")]
                if model_admin.has_delete_permission(self.client.get("/admin/").wsgi_request):
                    urls.append(f"{base}{record.pk}/delete/")
        self.assertGreater(len(urls), 60)

        left = {}
        for url in urls:
            for text in self.english(url):
                # Django stores these names in the database, in English.
                if " | Can " not in text:
                    left.setdefault(text, url)
        self.assertEqual(left, {})

    def test_yes_and_no_icons_and_the_search_box_have_nepali_names(self):
        self.choose("ne")
        response = self.client.get("/admin/accounts/user/")
        for name in ("हो", "होइन", "खोज्नुहोस्"):
            self.assertContains(response, f' alt="{name}">')
        self.assertEqual(int(response["Content-Length"]), len(response.content))
        self.choose("en")
        self.assertContains(self.client.get("/admin/accounts/user/"), ' alt="True">')

    def test_boxes_in_the_employer_list_are_named(self):
        for language, name in (("ne", "प्रमाणीकरणको अवस्था"), ("en", "Verification status")):
            self.choose(language)
            self.assertContains(
                self.client.get("/admin/profiles/employerprofile/"), f'aria-label="{name}"'
            )

    def test_the_login_page(self):
        self.client.logout()
        self.choose("ne")
        self.assertEqual(self.english("/admin/login/"), set())

    def test_form_errors(self):
        self.choose("ne")
        response = self.client.post(
            f"/admin/profiles/employerprofile/{self.employer.pk}/change/",
            {"user": self.employer.user_id, "pan_vat_number": "12", "latitude": "100"},
        )
        self.assertContains(response, "PAN/VAT नम्बर ठ्याक्कै 9 अङ्कको हुनुपर्छ।")
        self.assertContains(response, "यो 90 वा त्योभन्दा कम हुनुपर्छ।")
        self.assertContains(response, "यो भर्नैपर्छ।")

    def test_the_script_texts(self):
        self.choose("ne")
        response = self.client.get("/admin/jsi18n/")
        texts = response.content.decode()
        self.assertIn("\\u091b\\u093e\\u0928\\u093f\\u090f\\u0915\\u093e %s", texts)  # छानिएका %s
        self.assertIn("\\u0906\\u0907\\u0924", texts)  # आइत
