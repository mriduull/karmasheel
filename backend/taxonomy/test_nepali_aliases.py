"""Nepali aliases, Nepali search and the loader. The phrases are development examples."""

import json
import tempfile
import unicodedata
from io import StringIO
from itertools import count
from pathlib import Path
from unittest import mock

from django.contrib.admin.models import CHANGE, DELETION, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from .contextual_validation import is_unsupported_specialization
from .models import Category, DatasetAlias, SkillAlias, SkillTag, Subcategory, UnmatchedSkillTerm
from .nepali_aliases import AliasDataError, load_aliases, read_aliases, rollback_aliases
from .nlp_services import _deterministic_phrases
from .services import (
    SkillMatcher,
    get_similar_skill_suggestions,
    normalize_skill_phrase,
    preprocess_skill_phrase,
    record_skill_for_review,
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

    def test_similar_nepali_spelling_is_review_only_at_every_threshold(self):
        hair = make_skill("Haircutting", aliases=["कपाल काट्ने"])
        make_skill("House Wiring", aliases=["house वायरिङ गर्ने काम"])
        for threshold in (0, 50, 73.9, 74, 75, 80, 84, 85, 100):
            for phrase in ("कपडा काट्ने", "कपाल काट्न", "काट्ने कपडा", "कपाल काट्ने काम", "house वायरिग गर्ने काम"):
                with self.subTest(phrase, threshold=threshold), override_settings(SKILL_MATCH_THRESHOLD=threshold):
                    self.assertIsNone(self.match(phrase).skill)
                    self.assertIsNone(normalize_skill_phrase(phrase, threshold=threshold, record_unmatched=False).skill)
            for phrase in ("कपाल काट्ने", "काट्ने कपाल"):
                self.assertEqual(normalize_skill_phrase(phrase, threshold=threshold).skill, hair)
        # The threshold still works for Latin letters.
        self.assertIsNone(normalize_skill_phrase("house wirin", threshold=99, record_unmatched=False).skill)
        self.assertEqual(normalize_skill_phrase("house wirin", threshold=74).skill.name, "House Wiring")

    def test_a_shared_label_never_assigns_in_any_order(self):
        text = "पुर्याउने काम"
        one, two = ("One", "पुर्\u200dयाउने काम"), ("Two", "पुर्याउने काम")
        for order in ((one, two), (two, one), (one, two, ("Three", "अर्को काम"))):
            SkillTag.objects.all().delete()
            for name, phrase in order:
                make_skill(name, aliases=[phrase])
            matcher = SkillMatcher()
            for phrase in (one[1], text, "काम पुर्याउने"):
                with self.subTest(phrase, order=order):
                    result = self.match(phrase)
                    self.assertEqual((result.skill, result.candidate, result.method), (None, None, "unmatched"))
                    self.assertEqual({s.name for s, _ in matcher.suggestions(phrase)[:2]}, {"One", "Two"})
            self.assertEqual(matcher.shared_labels, {text})
            positive, unclear = _deterministic_phrases(f"म {text} गर्छु", matcher)
            self.assertEqual((positive, {i["status"] for i in unclear}), ([], {"shared_name"}))
            self.assertEqual({i["status"] for i in _deterministic_phrases(f"{text} आउँदैन", matcher)[1]}, {"negated"})
            self.assertEqual(list(matcher.text_matches(preprocess_skill_phrase(text))), [])
            answer = APIClient().post("/api/taxonomy/infer-job-category/", {
                "title": text, "description": "", "required_skills": [text], "preferred_skills": []}, format="json").json()
            self.assertEqual((answer["matched_terms"], answer["subcategory"], len(answer["suggested_terms"])), ([], None, 2))

    def test_a_name_and_another_skills_alias_can_be_shared(self):
        make_skill("Panel Work")
        make_skill("Other", aliases=["panel-work"])
        for phrase in ("panel work", "install panel work", "work panel"):
            self.assertIsNone(self.match(phrase).skill, phrase)
        self.assertEqual(self.match("other").method, "exact_name")

    def test_no_leading_candidate_when_several_skills_are_equally_similar(self):
        def review(phrase):
            UnmatchedSkillTerm.objects.all().delete()
            result = normalize_skill_phrase(phrase)
            term = UnmatchedSkillTerm.objects.get()
            self.assertEqual((result.skill, result.candidate), (None, term.best_candidate))
            self.assertEqual(result.confidence, term.best_candidate_score)
            return term.best_candidate

        for order in (("Foobar", "Foobaz"), ("Foobaz", "Foobar")):
            SkillTag.objects.all().delete()
            for name in order:
                make_skill(name)
            with self.subTest(order):
                self.assertIsNone(review("foobax"))
                self.assertIsNone(review("123"))  # Nothing is similar.
                self.assertEqual({s.name for s, _ in SkillMatcher().suggestions("foobax")}, set(order))
                self.assertEqual(review("foobarrel").name, "Foobar")  # one is closer
        SkillTag.objects.all().delete()
        only = make_skill("Foobar", aliases=["foobaz"])
        make_skill("House Wiring")
        self.assertEqual(review("foobax"), only)

    def test_equal_labels_of_one_skill_are_not_ambiguous(self):
        skill = make_skill("Delivery", aliases=["पुर्\u200dयाउने काम", "पुर्याउने काम"])
        self.assertEqual((self.match("पुर्याउने काम").skill, self.match("पुर्याउने काम").method), (skill, "exact_alias"))
        self.assertEqual(self.match("काम पुर्याउने").skill, skill)

    def test_a_shared_name_does_not_depend_on_the_number_of_aliases(self):
        first = make_skill("Packing", aliases=["packing goods"], subcategory="A")
        second = make_skill("Packing", aliases=["प्याक गर्ने", "प्याकिङ", "सामान प्याक"], subcategory="B")
        self.assertIsNone(self.match("packing").skill)
        self.assertEqual(self.match("packing goods").skill, first)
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


class LoaderFixture:
    def setUp(self):
        self.skill = make_skill("House Cleaning", name_ne="घरको सरसफाइ", aliases=["home cleaning"])
        self.other = make_skill("Lawn Mowing", aliases=["चौर काट्ने"])

    def file(self, *skills, review=()):
        path = Path(tempfile.mkdtemp(dir=self.enterContext(tempfile.TemporaryDirectory()))) / "aliases.json"
        ids = count(1)
        path.write_text(json.dumps({
            "dataset": "test",
            "skills": [
                {"category": "Trades", "subcategory": "Work", "skill": name, "aliases":
                    aliases if isinstance(aliases, dict) else {f"t{next(ids)}": phrase for phrase in aliases}}
                for name, aliases in skills
            ], "review": list(review),
        }), encoding="utf-8")
        return path

    def rows(self):
        return list(SkillAlias.objects.order_by("pk").values())


class LoaderTests(LoaderFixture, TestCase):
    def test_adds_only_once_and_changes_nothing_else(self):
        before, skills = self.rows(), list(SkillTag.objects.order_by("pk").values())
        path = self.file(("House Cleaning", ["घर  सफा गर्ने", "घर सफाइ"]))
        dry = load_aliases(path, dry_run=True)
        self.assertEqual((dry.added, dry.load_id, self.rows(), DatasetAlias.objects.count()), (2, None, before, 0))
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
            ([("House Cleaning", {"a": "घर सफाइ"}), ("Lawn Mowing", {"a": "चौर मिलाउने"})], ()),
            ([("House Cleaning", {"": "घर सफाइ"})], ()),
            ([("House Cleaning", ["घर मिलाउने"])], held),
            ([("House Cleaning", ["घर सफाइ"])], [{"phrase": "घर", "kind": "maybe"}]),
        ):
            with self.subTest(skills), self.assertRaises(AliasDataError):
                load_aliases(self.file(*skills, review=review))
        with self.assertRaises(CommandError):
            call_command("load_nepali_aliases", file="/nonexistent.json")
        self.assertEqual(self.rows(), before)


class ProvenanceTests(LoaderFixture, TestCase):
    """Decisions of administrators last, and a rollback touches only what the loader made."""

    PHRASES = {"a": "घर सफाइ", "b": "घर सफा गर्ने", "c": "घर पुछ्ने", "d": "घर बढार्ने"}

    def setUp(self):
        super().setUp()
        self.boss = get_user_model().objects.create_superuser(username="boss", password="x")
        self.client.force_login(self.boss)
        self.path = self.file(("House Cleaning", self.PHRASES))

    def alias(self, entry_id):
        return DatasetAlias.objects.get(entry_id=entry_id).alias

    def save_in_admin(self, alias, **changes):
        values = {"phrase": alias.phrase, "skill": alias.skill_id, "language": alias.language, **changes}
        response = self.client.post(f"/admin/taxonomy/skillalias/{alias.pk}/change/", values)
        self.assertEqual(response.status_code, 302)

    def state(self):
        return self.rows(), list(DatasetAlias.objects.order_by("pk").values())

    def reload_adds_nothing(self, *, skipped):
        """Neither a dry run nor a load. Nothing is held in memory between the two."""
        before = self.rows()
        for dry_run in (True, False, False):
            report = load_aliases(self.path, dry_run=dry_run)
            self.assertEqual((report.added, len(report.skipped), self.rows()), (0, skipped, before))
        return report

    def test_first_and_repeated_load(self):
        first = load_aliases(self.path)
        self.assertEqual(set(DatasetAlias.objects.values_list("dataset", "status", "load_id")),
                         {("test", "CREATED", first.load_id)})
        before = self.state()
        self.reload_adds_nothing(skipped=0)
        self.assertEqual(self.state(), before)

    def test_dry_runs_send_no_write(self):
        def writes(action):
            with CaptureQueriesContext(connection) as queries:
                action()
            return [q["sql"] for q in queries if q["sql"].split()[0] in ("INSERT", "UPDATE", "DELETE")]
        self.assertEqual(writes(lambda: load_aliases(self.path, dry_run=True)), [])
        load_aliases(self.path)
        self.assertEqual(writes(lambda: rollback_aliases("test", dry_run=True)), [])

    def test_edit_reassignment_and_deletion_last_and_survive_a_rollback(self):
        load_aliases(self.path)
        self.save_in_admin(self.alias("a"), phrase="घरको सफाइ")
        self.save_in_admin(self.alias("b"), skill=self.other.pk)
        self.alias("c").delete()  # not in the admin, so there is no log entry
        report = self.reload_adds_nothing(skipped=3)
        self.assertEqual([reason.split(":")[0] for _, _, reason in report.skipped],
                         ["this alias was edited", "this alias was given to another skill", "this alias was deleted"])
        before = self.rows()
        self.assertEqual(rollback_aliases("test").removed, [self.PHRASES["d"]])
        self.assertEqual(self.rows(), [row for row in before if row["phrase"] != self.PHRASES["d"]])
        self.assertEqual(load_aliases(self.path).added, 1)  # only what the rollback removed
        self.assertEqual({row["phrase"] for row in self.rows()}, {row["phrase"] for row in before})

    def test_a_changed_language_counts_as_an_edit(self):
        load_aliases(self.path)
        self.save_in_admin(self.alias("a"), language="UNSPECIFIED")
        self.assertEqual(len(rollback_aliases("test").kept), 1)

    def test_decisions_last_when_the_file_changes(self):
        load_aliases(self.path)
        self.save_in_admin(self.alias("a"), phrase="घरको सफाइ")
        self.alias("c").delete()
        before = self.rows()
        self.path = self.file(("House Cleaning", {**self.PHRASES, "a": "घर सफासुग्घर", "b": "घर माझ्ने"}))
        self.assertIn("Roll it back", self.reload_adds_nothing(skipped=3).skipped[1][2])
        renumbered = self.file(("House Cleaning", {f"new-{k}": v for k, v in self.PHRASES.items()}))
        self.assertEqual((load_aliases(renumbered).added, self.rows()), (0, before))
        # The renumbered entries found the aliases in place, so they own none of them.
        self.assertFalse(DatasetAlias.objects.filter(entry_id__startswith="new-", status="CREATED").exists())

    def test_rejection_lasts_when_a_user_reopens_the_term(self):
        for text in (self.PHRASES["a"], self.PHRASES["b"]):
            record_skill_for_review(text, user=self.boss)
        # One of them was given to this skill before it was rejected.
        UnmatchedSkillTerm.objects.filter(normalized_term=self.PHRASES["b"]).update(resolved_skill=self.skill)
        self.client.post("/admin/taxonomy/unmatchedskillterm/", {
            "action": "reject_unmatched_terms",
            "_selected_action": list(UnmatchedSkillTerm.objects.values_list("pk", flat=True))})
        self.assertEqual(UnmatchedSkillTerm.objects.filter(status="REJECTED").count(), 2)
        self.assertEqual(load_aliases(self.path, dry_run=True).added, 2)
        self.assertEqual(load_aliases(self.path).added, 2)
        for text in (self.PHRASES["a"], self.PHRASES["b"]):
            record_skill_for_review(text, user=self.boss)
        self.assertEqual(UnmatchedSkillTerm.objects.filter(status="PENDING").count(), 2)
        self.reload_adds_nothing(skipped=2)
        UnmatchedSkillTerm.objects.all().delete()
        self.reload_adds_nothing(skipped=2)

    def test_rejected_and_reopened_before_the_first_load(self):
        UnmatchedSkillTerm.objects.create(raw_term="x", normalized_term=self.PHRASES["a"], resolved_by=self.boss)
        self.assertEqual(load_aliases(self.path).added, 3)

    def test_rejected_after_the_load_does_not_return_after_a_rollback(self):
        load_aliases(self.path)
        UnmatchedSkillTerm.objects.create(raw_term="x", normalized_term=self.PHRASES["a"], status="REJECTED")
        self.reload_adds_nothing(skipped=0)
        self.assertEqual(len(rollback_aliases("test").removed), 4)
        UnmatchedSkillTerm.objects.all().delete()
        self.assertEqual(load_aliases(self.path).added, 3)

    # The next tests use the real admin requests and the function behind a user's review request.

    def ask_for_review(self):
        record_skill_for_review(self.PHRASES["a"])
        return UnmatchedSkillTerm.objects.get()

    def decide(self, status, skill=None):
        """Through the change form, which sends the skill that it showed."""
        term = UnmatchedSkillTerm.objects.get()
        response = self.client.post(f"/admin/taxonomy/unmatchedskillterm/{term.pk}/change/", {
            "status": status, "resolved_skill": skill.pk if skill else "", "resolved_by": self.boss.pk})
        self.assertEqual(response.status_code, 302)

    def use_action(self, name):
        self.client.post("/admin/taxonomy/unmatchedskillterm/", {
            "action": name, "_selected_action": [UnmatchedSkillTerm.objects.get().pk]})

    def resolve_reject_reopen(self, *, by_form):
        self.ask_for_review()
        self.decide("RESOLVED", self.skill)
        if by_form:
            self.decide("REJECTED", self.skill)
        else:
            self.ask_for_review()
            self.use_action("reject_unmatched_terms")
        term = UnmatchedSkillTerm.objects.get()
        self.assertEqual((term.status, term.resolved_skill), ("REJECTED", None))
        self.assertIsNotNone(term.rejected_at)
        reopened = self.ask_for_review()
        self.assertEqual((reopened.status, reopened.resolved_skill, reopened.rejected_at),
                         ("PENDING", None, term.rejected_at))

    def test_resolved_rejected_and_reopened_before_any_load(self):
        for by_form in (False, True):
            with self.subTest(by_form=by_form), transaction.atomic():
                self.resolve_reject_reopen(by_form=by_form)
                self.assertEqual(DatasetAlias.objects.count(), 0)
                self.assertEqual(load_aliases(self.path, dry_run=True).added, 3)
                self.assertEqual(load_aliases(self.path).added, 3)
                self.reload_adds_nothing(skipped=1)
                transaction.set_rollback(True)

    def test_resolved_rejected_and_reopened_before_a_rollback(self):
        load_aliases(self.path)
        self.resolve_reject_reopen(by_form=False)
        self.assertEqual(len(rollback_aliases("test").removed), 4)
        self.assertEqual(DatasetAlias.objects.get(entry_id="a").status, "DECLINED")
        self.assertEqual(load_aliases(self.path).added, 3)
        self.assertFalse(SkillAlias.objects.filter(phrase=self.PHRASES["a"]).exists())

    def test_saving_a_reopened_term_does_not_approve_it(self):
        self.resolve_reject_reopen(by_form=False)
        self.decide("PENDING", self.skill)
        self.decide("RESOLVED")  # to no skill
        self.assertIsNotNone(UnmatchedSkillTerm.objects.get().rejected_at)
        self.assertEqual(load_aliases(self.path).added, 3)

    def test_a_later_approval_ends_a_rejection(self):
        for loaded_between in (False, True):
            with self.subTest(loaded_between=loaded_between), transaction.atomic():
                self.resolve_reject_reopen(by_form=False)
                if loaded_between:
                    self.assertEqual(load_aliases(self.path).added, 3)
                self.decide("RESOLVED", self.skill)
                self.assertIsNone(UnmatchedSkillTerm.objects.get().rejected_at)
                self.ask_for_review()  # Reopening does not end an approval either.
                self.assertEqual(load_aliases(self.path).added, 1 if loaded_between else 4)
                self.assertEqual(DatasetAlias.objects.get(entry_id="a").status, "CREATED")
                transaction.set_rollback(True)

    def test_approval_for_another_skill_does_not_allow_the_entry(self):
        self.resolve_reject_reopen(by_form=False)
        load_aliases(self.path)
        self.decide("RESOLVED", self.other)
        self.reload_adds_nothing(skipped=1)

    def test_approval_action_after_a_rejection(self):
        self.resolve_reject_reopen(by_form=False)
        UnmatchedSkillTerm.objects.update(best_candidate=self.skill)
        self.use_action("resolve_using_best_candidate")
        term = UnmatchedSkillTerm.objects.get()
        self.assertEqual((term.status, term.resolved_skill, term.rejected_at), ("RESOLVED", self.skill, None))
        # The action made the alias, so the loader finds it and does not own it.
        self.assertEqual((load_aliases(self.path).added, DatasetAlias.objects.get(entry_id="a").status), (3, "EXISTING"))
        # An approval from before does not bring back an alias that is deleted later.
        SkillAlias.objects.get(phrase=self.PHRASES["a"]).delete()
        self.reload_adds_nothing(skipped=1)

    def test_an_ordinary_resolution_and_reopening_do_not_change(self):
        self.ask_for_review()
        self.decide("RESOLVED", self.skill)
        term = self.ask_for_review()
        self.assertEqual((term.status, term.resolved_skill, term.resolved_by, term.rejected_at),
                         ("PENDING", self.skill, self.boss, None))
        self.assertEqual(load_aliases(self.path).added, 4)

    def test_an_alias_that_existed_before_is_never_owned(self):
        before = SkillAlias.objects.create(skill=self.skill, phrase="घर\u200d सफाइ", language="NE")
        self.assertEqual(load_aliases(self.path).added, 3)
        record = DatasetAlias.objects.get(entry_id="a")
        self.assertEqual((record.status, record.alias, record.load_id), ("EXISTING", None, None))
        for status in ("EXISTING", "DECLINED", "ROLLED_BACK"):
            with self.subTest(status), self.assertRaises(IntegrityError), transaction.atomic():
                DatasetAlias.objects.filter(pk=record.pk).update(status=status, alias=before)
        rollback_aliases("test")
        self.assertTrue(SkillAlias.objects.filter(pk=before.pk).exists())
        load_aliases(self.path)
        before.delete()
        self.reload_adds_nothing(skipped=1)

    def test_rollback_of_a_mixed_taxonomy(self):
        by_hand = {SkillAlias.objects.create(skill=self.skill, phrase="घर टल्काउने", language="NE").pk}
        load_aliases(self.path)
        by_hand.add(SkillAlias.objects.create(skill=self.skill, phrase="घर चम्काउने", language="NE").pk)
        # Deleted, then added again by hand: the loader does not own the new one.
        self.alias("c").delete()
        by_hand.add(SkillAlias.objects.create(skill=self.skill, phrase=self.PHRASES["c"], language="NE").pk)
        self.save_in_admin(self.alias("a"), phrase="घरको सफाइ")
        kept = by_hand | {self.alias("a").pk} | set(SkillAlias.objects.exclude(language="NE").values_list("pk", flat=True))
        kept.add(SkillAlias.objects.get(phrase="चौर काट्ने").pk)
        before = self.state()
        dry = rollback_aliases("test", dry_run=True)
        self.assertEqual(self.state(), before)
        report = rollback_aliases("test")
        self.assertEqual((report.removed, report.kept), (dry.removed, dry.kept))
        self.assertEqual((len(report.removed), len(report.kept)), (2, 2))
        self.assertEqual(self.rows(), [row for row in before[0] if row["id"] in kept])
        self.assertEqual(rollback_aliases("test").removed, [])

    def test_rollback_of_one_load(self):
        first = load_aliases(self.file(("House Cleaning", {"a": self.PHRASES["a"]})))
        second = load_aliases(self.path)
        out = StringIO()
        call_command("rollback_nepali_aliases", dataset="test", load=str(second.load_id), stdout=out)
        self.assertIn("3 removed, 0 left", out.getvalue())
        self.assertIn("corpus_content_hash=", out.getvalue())
        self.assertEqual(self.alias("a").phrase, self.PHRASES["a"])
        self.assertEqual(len(rollback_aliases("test", load_id=first.load_id).removed), 1)
        for options in ({"dataset": "other"}, {"dataset": "test", "load": "00000000-0000-0000-0000-000000000000"}):
            with self.assertRaises(CommandError):
                call_command("rollback_nepali_aliases", **options)

    def test_a_failure_saves_nothing(self):
        before = self.state()
        with mock.patch.object(DatasetAlias.objects, "bulk_create", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            load_aliases(self.path)
        self.assertEqual(self.state(), before)
        load_aliases(self.path)
        before = self.state()
        with mock.patch.object(DatasetAlias.objects, "bulk_update", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            rollback_aliases("test")
        self.assertEqual(self.state(), before)

    def test_records_are_read_only_in_the_admin(self):
        load_aliases(self.path)
        record = DatasetAlias.objects.get(entry_id="a")
        page = f"/admin/taxonomy/datasetalias/{record.pk}"
        self.assertContains(self.client.get("/admin/taxonomy/datasetalias/"), "घर सफाइ")
        self.assertEqual(self.client.post(f"{page}/delete/", {"post": "yes"}).status_code, 403)
        before = self.state()[1]
        self.client.post(f"{page}/change/", {"status": "EXISTING", "phrase": "x"})
        self.assertEqual([{**r, "updated_at": 0} for r in self.state()[1]], [{**r, "updated_at": 0} for r in before])


class SeededTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_taxonomy", stdout=StringIO())
        call_command("load_taxonomy_translations", stdout=StringIO())
        cls.before = list(SkillAlias.objects.order_by("pk").values())
        cls.report = load_aliases()
        _, cls.entries, cls.review = read_aliases()

    def test_every_alias_loads_and_leads_to_its_skill(self):
        self.assertEqual((self.report.skipped, self.report.unknown), ([], []))
        self.assertEqual(list(SkillAlias.objects.order_by("pk").values())[:len(self.before)], self.before)
        matcher = SkillMatcher()
        for path, phrases in self.entries.values():
            for _, phrase in phrases:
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
            phrase for path, phrases in self.entries.values() for _, phrase in phrases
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
