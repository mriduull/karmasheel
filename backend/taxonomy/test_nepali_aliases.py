"""Nepali aliases, Nepali search and the loader. The phrases are development examples."""

import json
import tempfile
import unicodedata
from io import StringIO
from pathlib import Path

from django.contrib.admin.models import CHANGE, DELETION, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from .contextual_validation import is_unsupported_specialization
from .models import Category, SkillAlias, SkillTag, Subcategory, UnmatchedSkillTerm
from .nepali_aliases import AliasDataError, load_aliases, read_aliases
from .nlp_services import _deterministic_phrases
from .services import (
    SkillMatcher,
    get_similar_skill_suggestions,
    normalize_skill_phrase,
    preprocess_skill_phrase,
)


def make_skill(name, *, name_ne="", aliases=(), subcategory="Work", active=True):
    category, _ = Category.objects.get_or_create(name="Trades")
    parent, _ = Subcategory.objects.get_or_create(category=category, name=subcategory)
    skill = SkillTag.objects.create(subcategory=parent, name=name, name_ne=name_ne, is_active=active)
    for phrase in aliases:
        SkillAlias.objects.create(skill=skill, phrase=phrase, language="NE" if phrase[0] > "\u0900" else "EN")
    return skill


class UnicodeTests(SimpleTestCase):
    def test_vowel_signs_virama_and_nasal_marks_are_kept(self):
        for text in ("काट्ने", "पुर्याउने", "हिँड्न", "सिँचाइ", "दुःख", "बगैँचा", "ज़मीन"):
            with self.subTest(text):
                self.assertEqual(preprocess_skill_phrase(text), unicodedata.normalize("NFC", text))

    def test_different_marks_stay_different(self):
        for one, other in (("माला", "मालि"), ("काट्ने", "काटने"), ("फल", "फूल"), ("बास", "बाँस")):
            self.assertNotEqual(preprocess_skill_phrase(one), preprocess_skill_phrase(other))

    def test_invisible_joiners_do_not_split_a_word(self):
        self.assertEqual(preprocess_skill_phrase("र्\u200dयाक"), "र्याक")
        self.assertEqual(preprocess_skill_phrase("पुर्\u200cयाउने"), "पुर्याउने")

    def test_composed_and_decomposed_forms_are_equal(self):
        self.assertEqual(preprocess_skill_phrase("\u095c"), preprocess_skill_phrase("\u0921\u093c"))

    def test_punctuation_separates(self):
        self.assertEqual(preprocess_skill_phrase("घर, सफा।गर्ने"), "घर सफा गर्ने")


class MatchingTests(TestCase):
    def match(self, phrase):
        return normalize_skill_phrase(phrase, record_unmatched=False)

    def test_alias_assigns_but_display_name_only_finds(self):
        skill = make_skill("House Cleaning", name_ne="घरको सरसफाइ", aliases=["घर सफा गर्ने"])
        self.assertEqual(self.match("घर सफा गर्ने").method, "exact_alias")
        self.assertEqual(self.match("घर सफा").skill, skill)  # गर्ने only makes a verb
        self.assertIsNone(self.match("घरको सरसफाइ").skill)
        self.assertEqual(SkillMatcher().search("सरसफाइ"), [skill])
        self.assertEqual(SkillMatcher().search("घर सफा"), [skill])

    def test_english_search_does_not_read_display_names(self):
        make_skill("Computer Memory Upgrade", name_ne="मेमोरी (RAM) थप्ने")
        self.assertEqual(SkillMatcher().search("ram"), [])

    def test_a_similar_nepali_word_is_only_suggested(self):
        hair = make_skill("Haircutting", aliases=["कपाल काट्ने"])
        result = self.match("कपडा काट्ने")  # cloth, not hair
        self.assertIsNone(result.skill)
        self.assertEqual([skill for skill, _ in SkillMatcher().suggestions("कपडा काट्ने")], [hair])

    def test_a_label_with_all_the_words_is_suggested_before_a_similar_one(self):
        make_skill("Snack Preparation", aliases=["खाजा पकाउने"])
        home = make_skill("Home Cooking", aliases=["घरको खाना पकाउने"])
        self.assertIsNone(self.match("खाना पकाउने").skill)
        self.assertEqual(SkillMatcher().suggestions("खाना पकाउने")[0][0], home)

    def test_english_typos_still_match(self):
        skill = make_skill("House Wiring", aliases=["घरको वायरिङ"])
        self.assertEqual(self.match("house wirng").skill, skill)

    def test_denied_nepali_phrase_is_not_assigned(self):
        make_skill("House Cleaning", aliases=["घर सफा गर्ने"])
        for phrase in ("घर सफा गर्दिनँ", "घर सफा गर्ने आउँदैन", "घर सफा नगर्ने"):
            self.assertIsNone(self.match(phrase).skill, phrase)

    def test_nepali_aliases_do_not_change_which_duplicate_name_wins(self):
        first = make_skill("Packing", aliases=["packing goods"], subcategory="A")
        second = make_skill("Packing", aliases=["प्याक गर्ने", "प्याकिङ", "सामान प्याक"], subcategory="B")
        self.assertEqual(self.match("packing").skill, first)
        self.assertEqual(self.match("प्याकिङ").skill, second)

    def test_text_in_latin_letters_is_not_compared_with_nepali_labels(self):
        skill = make_skill("House Cleaning")
        before = get_similar_skill_suggestions("ghar saf"), SkillMatcher().suggestions("home clean")
        SkillAlias.objects.create(skill=skill, phrase="घर cleaning home clean", language="NE")
        self.assertEqual((get_similar_skill_suggestions("ghar saf"), SkillMatcher().suggestions("home clean")), before)


class TextTests(TestCase):
    def setUp(self):
        self.wash = make_skill("Clothes Washing", aliases=["लुगा धुने"])

    def found(self, text):
        matcher = SkillMatcher()
        positive, suppressed = _deterministic_phrases(text, matcher)
        in_job = [skill.name for skill, _, _ in matcher.text_matches(preprocess_skill_phrase(text))]
        return [item["name"] for item in positive], [item["status"] for item in suppressed], in_job

    def test_task_in_a_sentence(self):
        self.assertEqual(self.found("मलाई लुगा धुने काम आउँछ।"), (["Clothes Washing"], [], ["Clothes Washing"]))

    def test_denied_task(self):
        positive, suppressed, _ = self.found("मलाई लुगा धुने काम आउँदैन।")
        self.assertEqual((positive, suppressed), ([], ["negated"]))

    def test_denial_of_another_task(self):
        make_skill("Ironing", aliases=["इस्त्री गर्ने"])
        positive, suppressed, _ = self.found("लुगा धुने काम आउँछ तर इस्त्री गर्ने काम आउँदैन।")
        self.assertEqual((positive, suppressed), (["Clothes Washing"], ["negated"]))

    def test_a_machine_for_the_task_is_not_the_task(self):
        repair = make_skill("Washing Machine Repair", aliases=["लुगा धुने मेसिन मर्मत"])
        self.assertEqual(self.found("लुगा धुने मेसिन मर्मत गर्छु")[0], [repair.name])
        self.assertEqual(self.found("लुगा धुने मेसिनको मर्मत"), ([], [], []))
        self.assertEqual(self.found("लुगा धुने मेसिन छ र लुगा धुने काम पनि गर्छु")[0], ["Clothes Washing"])

    def test_part_of_a_longer_word_does_not_count(self):
        make_skill("Pipe Fitting", aliases=["पाइप जडान"])
        self.assertEqual(self.found("पाइप जडानी"), ([], [], []))

    def test_an_unstated_material_is_still_refused(self):
        make_skill("Ironing", aliases=["इस्त्री गर्ने"])
        self.assertEqual(self.found("रेशमको इस्त्री गर्ने")[0], [])


class LoaderTests(TestCase):
    def setUp(self):
        self.skill = make_skill("House Cleaning", name_ne="घरको सरसफाइ", aliases=["home cleaning"])
        self.other = make_skill("Lawn Mowing", aliases=["चौर काट्ने"])

    def file(self, *skills, review=()):
        path = Path(tempfile.mkdtemp(dir=self.enterContext(tempfile.TemporaryDirectory()))) / "aliases.json"
        path.write_text(json.dumps({
            "skills": [
                {"category": "Trades", "subcategory": "Work", "skill": name, "aliases": aliases}
                for name, aliases in skills
            ], "review": list(review),
        }), encoding="utf-8")
        return path

    def rows(self):
        return list(SkillAlias.objects.order_by("pk").values())

    def test_adds_only_once_and_changes_nothing_else(self):
        before, skills = self.rows(), list(SkillTag.objects.order_by("pk").values())
        path = self.file(("House Cleaning", ["घर  सफा गर्ने", "घर सफाइ"]))
        dry = load_aliases(path, dry_run=True)
        self.assertEqual((dry.added, self.rows()), (2, before))
        self.assertEqual(load_aliases(path).added, 2)
        self.assertEqual(self.rows()[:len(before)], before)
        self.assertEqual({(r["phrase"], r["language"]) for r in self.rows()[len(before):]},
                         {("घर सफा गर्ने", "NE"), ("घर सफाइ", "NE")})
        after = self.rows()
        again = load_aliases(path)
        self.assertEqual((again.added, again.unchanged, self.rows()), (0, 2, after))
        self.assertEqual(list(SkillTag.objects.order_by("pk").values()), skills)

    def test_skips_a_phrase_that_leads_to_another_skill(self):
        report = load_aliases(self.file(("House Cleaning", ["चौर काट्ने", "काट्ने चौर", "घर सफाइ"])))
        self.assertEqual((report.added, len(report.skipped)), (1, 2))
        self.assertEqual(normalize_skill_phrase("चौर काट्ने").skill, self.other)

    def test_collision_ignores_joiners_and_inactive_skills_count(self):
        make_skill("Old", aliases=["र्\u200dयाक मिलाउने"], active=False)
        report = load_aliases(self.file(("House Cleaning", ["र्याक मिलाउने"])))
        self.assertEqual((report.added, len(report.skipped)), (0, 1))

    def test_keeps_administrator_decisions(self):
        user = get_user_model().objects.create_superuser(username="boss", password="x")
        def term(text, **values):
            UnmatchedSkillTerm.objects.create(raw_term=text, normalized_term=text, **values)
        term("घर सफाइ", status="REJECTED")
        term("घर पुछ्ने", status="RESOLVED", resolved_skill=self.other)
        term("घर बढार्ने", status="PENDING", best_candidate=self.other)
        def log(model, flag, label, message=""):
            LogEntry.objects.create(user=user, content_type=ContentType.objects.get_for_model(model),
                                    object_id="1", object_repr=label, action_flag=flag, change_message=message)
        log(SkillAlias, DELETION, "घर धुने → House Cleaning")
        log(SkillTag, CHANGE, "House Cleaning", json.dumps(
            [{"deleted": {"name": "skill alias", "object": "घर टल्काउने → House Cleaning"}}]))
        report = load_aliases(self.file(
            ("House Cleaning", ["घर सफाइ", "घर पुछ्ने", "घर बढार्ने", "घर धुने", "घर टल्काउने"])))
        self.assertEqual(report.added, 1)
        self.assertTrue(SkillAlias.objects.filter(phrase="घर बढार्ने", skill=self.skill).exists())
        self.assertEqual(len(report.skipped), 4)

    def test_admin_deletion_is_recognized(self):
        path = self.file(("House Cleaning", ["घर सफाइ", "घर सफा गर्ने"]))
        load_aliases(path)
        get_user_model().objects.create_superuser(username="boss", password="x")
        self.client.login(username="boss", password="x")
        alias = SkillAlias.objects.get(phrase="घर सफाइ")
        response = self.client.post(f"/admin/taxonomy/skillalias/{alias.pk}/delete/", {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual((load_aliases(path).added, SkillAlias.objects.filter(phrase="घर सफाइ").count()), (0, 0))

    def test_skips_inactive_and_reports_unknown_skills(self):
        make_skill("Old", active=False)
        report = load_aliases(self.file(("Old", ["पुरानो काम"]), ("Missing", ["हराएको काम"])))
        self.assertEqual((report.added, len(report.skipped), len(report.unknown)), (0, 1, 1))

    def test_skips_an_alias_that_adds_a_detail(self):
        make_skill("Leak Repair")
        report = load_aliases(self.file(("Leak Repair", ["चुहिएको धारा मर्मत", "चुहावट मर्मत"])))
        self.assertEqual(report.added, 1)
        self.assertIn("tap", report.skipped[0][2])

    def test_refuses_unclear_files_and_saves_nothing(self):
        before = self.rows()
        held = [{"phrase": "घर मिलाउने", "kind": "ambiguous"}]
        for skills, review in (
            ([("House Cleaning", ["घर सफाइ"]), ("Lawn Mowing", ["घर सफाइ"])], ()),
            ([("House Cleaning", ["घर सफा गर्ने"]), ("Lawn Mowing", ["सफा घर"])], ()),
            ([("House Cleaning", ["घर सफाइ", "घर सफाइ"])], ()),
            ([("House Cleaning", ["घर सफाइ"]), ("House Cleaning", ["घर पुछ्ने"])], ()),
            ([("House Cleaning", ["ghar safai"])], ()),
            ([("House Cleaning", ["घर सफा नगर्ने"])], ()),
            ([("House Cleaning", ["घ" * 151])], ()),
            ([("House Cleaning", ["घर मिलाउने"])], held),
            ([("House Cleaning", ["घर सफाइ"])], [{"phrase": "घर", "kind": "maybe"}]),
        ):
            with self.subTest(skills), self.assertRaises(AliasDataError):
                load_aliases(self.file(*skills, review=review))
        with self.assertRaises(CommandError):
            call_command("load_nepali_aliases", file="/nonexistent.json")
        self.assertEqual(self.rows(), before)


class SeededTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_taxonomy", stdout=StringIO())
        call_command("load_taxonomy_translations", stdout=StringIO())
        cls.before = list(SkillAlias.objects.order_by("pk").values())
        cls.report = load_aliases()
        cls.entries, cls.review = read_aliases()

    def test_every_alias_loads_and_leads_to_its_skill(self):
        self.assertEqual((self.report.skipped, self.report.unknown), ([], []))
        self.assertEqual(list(SkillAlias.objects.order_by("pk").values())[:len(self.before)], self.before)
        matcher = SkillMatcher()
        for path, phrases in self.entries.values():
            for phrase in phrases:
                result = normalize_skill_phrase(phrase, matcher=matcher, record_unmatched=False)
                self.assertEqual((result.skill and result.skill.name, result.method), (path[2], "exact_alias"), phrase)

    def test_covers_every_category_and_is_a_draft(self):
        self.assertEqual({key[0] for key in self.entries}, {n.casefold() for n in Category.objects.values_list("name", flat=True)})
        raw = json.loads((Path(__file__).parent / "data" / "skill_aliases_ne.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["status"], "draft")

    def test_phrases_held_for_review_are_never_assigned(self):
        names, matcher = set(SkillTag.objects.values_list("name", flat=True)), SkillMatcher()
        for entry in self.review:
            self.assertLessEqual(set(entry["skills"]), names)
            self.assertIsNone(normalize_skill_phrase(entry["phrase"], matcher=matcher, record_unmatched=False).skill, entry)

    def test_no_display_name_leads_to_another_skill_and_all_can_be_searched(self):
        matcher = SkillMatcher()
        for skill in SkillTag.objects.exclude(name_ne=""):
            found = matcher._exact.get(preprocess_skill_phrase(skill.name_ne), (None,))[0]
            self.assertIn(found, (None, skill))
            self.assertIn(skill, matcher.search(skill.name_ne))

    def test_aliases_that_leave_out_a_stated_detail_are_known(self):
        """These still match when typed alone. In a sentence the detail check holds them back."""
        missing = {
            phrase for path, phrases in self.entries.values() for phrase in phrases
            if is_unsupported_specialization(phrase, phrase, path[2])
        }
        place = {phrase for phrase in missing if any(word.endswith("मा") for word in phrase.split())}
        self.assertEqual(missing - place, {
            "घर रङ लगाउने", "घर पेन्टिङ", "गारो सोझो मिलाउने", "गारोको लेभल मिलाउने", "डन्डी बाँध्ने", "छड बाँध्ने",
            "ढलानको डन्डी बाँध्ने", "डण्डी बाँध्ने", "छत वाटरप्रुफ गर्ने", "छतको वाटरप्रुफिङ", "कीरा मार्ने औषधि छर्ने",
            "किरा मार्ने औषधि छर्ने", "बारबेक्यु बनाउने", "टेक्सी चलाउने", "सिलाइ मेशिन चलाउने", "बाइकको मोबिल फेर्ने",
            "बाइकको क्लच मर्मत",
        })

    def test_search_endpoint_and_profile_keep_the_canonical_skill(self):
        skill = SkillTag.objects.get(name="House Cleaning")
        client = APIClient()
        for text in ("घर सफा", "घरको सरसफाइ", "ghar safai", "home clean"):
            found = client.get("/api/taxonomy/skills/", {"search": text}).json()
            self.assertIn((skill.pk, "House Cleaning"), [(row["id"], row["name"]) for row in found], text)
        response = client.post("/api/taxonomy/infer-job-category/", {
            "title": "", "description": "", "required_skills": ["घर सफा गर्ने", "घाँस काट्ने"], "preferred_skills": [],
        }, format="json").json()
        self.assertEqual([m["skill_id"] for m in response["matched_terms"]], [skill.pk])
        self.assertEqual({s["name"] for s in response["suggested_terms"][0]["suggestions"][:2]},
                         {"Lawn Mowing", "Livestock Fodder Cutting"})
