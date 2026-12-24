"""Offline checks that stated detail survives extraction.

Provider answers are written by hand, including the faults seen in live answers.
They show what the pipeline repairs or rejects, not how a provider behaves.
"""

import json
from pathlib import Path
from unittest.mock import Mock

from django.test import SimpleTestCase, TestCase

from taxonomy.contextual_validation import classify_occupation, classify_skill, restore_qualifiers
from taxonomy.models import Category, SkillAlias, SkillTag, Subcategory
from taxonomy.nlp_schemas import ExtractedOccupation, ExtractedSkill, MultilingualExtraction
from taxonomy.nlp_services import analyze_occupational_text
from taxonomy.occupational_lexicon import names_activity, resolve_language

DATA = Path(__file__).parent / "data"
FIDELITY, *EXISTING = (
    json.loads((DATA / f"nlp_{name}_v1.json").read_text(encoding="utf-8"))
    for name in ("fidelity", "evaluation", "smoke", "disambiguation")
)


def skill(phrase, english, requirement="claimed", negated=False):
    return ExtractedSkill(phrase=phrase, normalized_english=english, requirement=requirement,
                          evidence="explicit", negated=negated)


def job(phrase, english=None, explicit=True):
    return ExtractedOccupation(phrase=phrase, normalized_english=english or phrase, explicit=explicit)


def analyze(text, *, context="worker", language="en", **fields):
    provider = Mock(spec=["extract", "disambiguate_batch"])
    provider.extract.return_value = MultilingualExtraction(language=language, **fields)
    provider.disambiguate_batch.return_value = Mock(selections=[])
    return analyze_occupational_text(text, context=context, provider=provider)


class QualifierTests(SimpleTestCase):
    def restore(self, text, item, others=(), claimed="en"):
        return restore_qualifiers(text, item, others, language=resolve_language(text, claimed))

    def test_dropped_qualifiers_are_restored(self):
        for text, phrase, english, whole, expected in (
            # Left out of the phrase and the English name
            ("Malai Nepali khana pakauna aauxa.", "khana pakauna", "food cooking", "Nepali khana pakauna", "Nepali food cooking"),
            ("म चिनियाँ खाना पकाउँछु।", "खाना पकाउँछु", "cooking food", "चिनियाँ खाना पकाउँछु", "Chinese cooking food"),
            ("Kath ko furniture banauchu", "furniture banauchu", "furniture making", "Kath ko furniture banauchu", "wooden furniture making"),
            ("I cook Indian food.", "cook", "cooking", "cook Indian food", "Indian cooking"),
            ("I polish the marble floors daily", "polish", "polishing", "polish the marble floors", "marble floor polishing"),
            ("ghar wiring garchu", "wiring", "wiring", "ghar wiring", "house wiring"),
            # In the phrase but not in the English name
            ("I repair leaking taps.", "repair leaking taps", "tap repair", "repair leaking taps", "leaking tap repair"),
            ("म काठको ढोका बनाउँछु", "काठको ढोका बनाउँछु", "making doors", "काठको ढोका बनाउँछु", "wooden making doors"),
            ("JCB chalauchu", "JCB chalauchu", "machine operation", "JCB chalauchu", "excavator machine operation"),
            ("Silai machine marmat garchu", "Silai machine marmat", "machine repair", "Silai machine marmat", "sewing machine repair"),
        ):
            with self.subTest(text=text):
                item, restored = self.restore(text, skill(phrase, english))
                self.assertEqual((item.phrase, item.normalized_english), (whole, expected))
                self.assertTrue(restored)
                self.assertIn(item.phrase, text)

    def test_nothing_is_added_without_evidence(self):
        for text, item, others in (
            ("Khana pakauchu", skill("Khana pakauchu", "food cooking"), ()),
            # Already carried, by the same word or another one
            ("Kath ko kaam garchu", skill("Kath ko kaam", "carpentry"), ()),
            ("Pipe jadan garchu", skill("Pipe jadan", "plumbing"), ()),
            # Belongs to another predicate, conjunct or extracted task
            ("I repair wooden doors. I cook.", skill("cook", "cooking"), ()),
            ("Khana pakauchu ra kath ko furniture banauchu", skill("Khana pakauchu", "food cooking"), ()),
            ("I sell Nepali tea and cook", skill("cook", "cooking"), ()),
            ("I clean glass panels", skill("panels", "panel fitting"), (skill("clean glass", "glass cleaning"),)),
            # Which "wiring" is meant is unknown
            ("House wiring aauxa. Car wiring aaudaina", skill("wiring", "wiring"), ()),
            # Not literal evidence; a place name; a location, not an object
            ("I cook Nepali food", skill("prepare meals", "meal preparation"), ()),
            ("म काठमाडौंमा खाना पकाउँछु", skill("खाना पकाउँछु", "food cooking"), ()),
            ("Ghar ma khana pakauchu", skill("khana pakauchu", "food cooking"), ()),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.restore(text, item, others), (item, []))

    def test_other_judgements_are_unchanged(self):
        for text, context, item, assertion in (
            ("Nepali khana pakauna aaudaina", "worker", skill("khana pakauna", "food cooking"), "negated_worker_ability"),
            ("Maybe I can cook Thai food", "worker", skill("cook", "cooking"), "uncertain_ability"),
            ("I want to learn wooden furniture making", "worker", skill("furniture making", "furniture making"), "learning_interest"),
            ("Truck driving licence chaincha", "job", skill("driving", "driving", "required"), "required_qualification"),
            ("Roof painting required, wall plastering preferred", "job", skill("painting", "painting", "required"), "required_job_skill"),
            ("Roof painting required, brick laying preferred", "job", skill("laying", "laying", "preferred"), "preferred_job_skill"),
        ):
            with self.subTest(text=text):
                restored, qualifiers = self.restore(text, item)
                self.assertTrue(qualifiers)
                self.assertEqual(restored.model_dump(exclude={"phrase", "normalized_english"}),
                                 item.model_dump(exclude={"phrase", "normalized_english"}))
                self.assertEqual(classify_skill(text, restored, context=context)["assertion_type"], assertion)

    def test_specific_english_is_supported_by_nepali_evidence(self):
        for text, item, eligible in (
            ("म घरको wiring गर्छु", skill("wiring", "house wiring"), True),
            ("म wiring गर्छु", skill("wiring", "house wiring"), False),
            ("म नेपाली cooking गर्छु", skill("cooking", "Nepali cooking"), True),
            ("म भारतीय cooking गर्छु", skill("cooking", "Nepali cooking"), False),
        ):
            with self.subTest(text=text):
                self.assertIs(classify_skill(text, item, context="worker")["assignment_eligible"], eligible)


class OccupationTitleTests(SimpleTestCase):
    def test_tasks_are_not_titles(self):
        for text, context, item, skills in (
            ("We need a worker for house wiring.", "job", job("house wiring"), ()),
            ("We need someone to repair motorcycles", "job", job("repair motorcycles", "motorcycle mechanic"),
             (skill("repair motorcycles", "motorcycle repair"),)),
            ("Ma khana pakauchu", "worker", job("khana pakauchu", "cook"), ()),
            ("म पाइप जडान गर्छु", "worker", job("पाइप जडान", "plumber"), ()),
            ("Sarsafai ko kaam garchu", "worker", job("Sarsafai ko kaam", "cleaning"), ()),
        ):
            with self.subTest(text=text):
                result = classify_occupation(text, item, context=context, skills=skills)
                self.assertFalse(result["suggestion_eligible"])
                self.assertEqual((result["assertion_type"], result["reason"]), ("unsupported_occupation", "task_is_not_job_title"))

    def test_titles_are_kept(self):
        for text, title, english in (
            ("I am a house painter", "house painter", "house painter"),
            ("I work as a cook and cook daily", "cook", "cook"),
            ("Ma bijuli mistri ho", "bijuli mistri", "electrician"),
            ("म सिकर्मी हुँ", "सिकर्मी", "carpenter"),
            ("Baccha herne manche chahiyo", "Baccha herne manche", "child caretaker"),
            ("I am a supervisor of plumbing", "supervisor of plumbing", "supervisor of plumbing"),
            ("I am cleaning staff", "cleaning staff", "cleaning staff"),
        ):
            with self.subTest(text=text):
                result = classify_occupation(text, job(title, english), context="worker",
                                             skills=(skill("Baccha herne", "child care"),))
                self.assertTrue(result["suggestion_eligible"], result)
                self.assertIsNone(result["reason"])

    def test_negation_is_reported_before_the_title_check(self):
        result = classify_occupation("I do not do welding", job("welding"), context="worker")
        self.assertEqual(result["assertion_type"], "negated_occupation")

    def test_expected_titles_of_every_dataset_are_accepted(self):
        for sample in (*FIDELITY, *(s for dataset in EXISTING for s in dataset)):
            for title in sample["expected"].get("occupations", []):
                self.assertFalse(names_activity(title), title)


class LanguageTests(SimpleTestCase):
    def test_every_dataset_label_is_reached_from_any_wrong_claim(self):
        for sample in (*FIDELITY, *(s for dataset in EXISTING for s in dataset)):
            for claimed in ("en", "ne", "ne-romanized", "mixed"):
                with self.subTest(sample=sample["id"], claimed=claimed):
                    self.assertEqual(resolve_language(sample["input"], claimed), sample["language"])

    def test_boundaries(self):
        for text, claimed, expected in (
            ("Ma plumber hoina tara pipe fitting garna aauxa.", "ne", "ne-romanized"),
            ("Malai Nepali khana pakauna aauxa.", "ne", "ne-romanized"),
            ("Ma plumber hoina but I repair pipes", "ne-romanized", "mixed"),
            ("म 5 वर्षदेखि काम गर्छु", "mixed", "ne"),
            ("म helper हुँ", "ne", "mixed"),
            # No grammar to judge by: only an impossible claim is changed.
            ("wiring, plumbing", "en", "en"), ("wiring, plumbing", "mixed", "mixed"), ("ghar wiring", "ne", "ne-romanized"),
            ("I visited a sauna and grew flora and fauna", "en", "en"),
            # Another language stays unknown.
            ("मैं खाना बनाता हूँ", "unknown", "unknown"), ("Main khana banata hoon, ghar ko saaf", "unknown", "unknown"),
            ("123", "unknown", "unknown"),
        ):
            with self.subTest(text=text, claimed=claimed):
                self.assertEqual(resolve_language(text, claimed), expected)


class PipelineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        area = Subcategory.objects.create(category=Category.objects.create(name="Local"), name="Kitchen and walls")
        cls.cooking, cls.nepali, cls.plastering = (
            SkillTag.objects.create(subcategory=area, name=name)
            for name in ("Food Cooking", "Nepali Food Cooking", "Plastering")
        )
        SkillAlias.objects.create(skill=cls.plastering, phrase="wall plastering", language="EN")

    def names(self, result):
        return [item["name"] for item in result["local_skill_suggestions"]]

    def test_restored_name_reaches_matching_and_the_raw_answer_is_kept(self):
        raw = skill("khana pakauna", "food cooking")
        result = analyze("Malai Nepali khana pakauna aauxa.", language="ne", skills=[raw])
        self.assertEqual(self.names(result), ["Nepali Food Cooking"])
        self.assertEqual(result["local_skill_suggestions"][0]["input_phrase"], "Nepali khana pakauna")
        self.assertEqual(result["extracted_skills"], [raw.model_dump()])
        self.assertEqual(result["contextual_skills"][0]["restored_qualifiers"], ["Nepali"])
        self.assertEqual((result["language"], result["provider_language"]), ("ne-romanized", "ne"))

    def test_denying_a_specific_skill_does_not_hide_the_general_one(self):
        result = analyze("Khana pakauchu tara Nepali khana banauna aaudaina.", language="ne-romanized", skills=[
            skill("Khana pakauchu", "food cooking"), skill("khana banauna", "food cooking", negated=True)])
        self.assertEqual(self.names(result), ["Food Cooking"])
        self.assertEqual(result["negated_skills"][0]["normalized_english"], "Nepali food cooking")

    def test_wording_the_taxonomy_already_equates_is_not_changed(self):
        result = analyze("I do wall plastering", skills=[skill("wall plastering", "plastering")])
        self.assertEqual(self.names(result), ["Plastering"])
        self.assertEqual(result["contextual_skills"][0]["restored_qualifiers"], [])

    def test_a_task_returned_as_a_title_is_reviewed_once_and_not_suggested(self):
        text = "We need a worker for shoe polishing."
        missed = analyze(text, context="job", occupations=[job("shoe polishing")])
        self.assertEqual(missed["occupation_suggestions"], [])
        self.assertEqual(missed["unresolved_terms"], ["shoe polishing"])
        self.assertEqual(missed["occupation_evidence"][0]["reason"], "task_is_not_job_title")
        both = analyze("We need a worker for food cooking.", context="job", occupations=[job("food cooking")],
                       skills=[skill("food cooking", "food cooking", "required")])
        self.assertEqual((both["occupation_suggestions"], both["unresolved_terms"]), ([], []))
        self.assertEqual(self.names(both), ["Food Cooking"])


class FidelityDatasetTests(TestCase):
    """``reference_extraction`` is the ideal provider answer, not a prediction."""

    def test_ideal_answers_are_literal_and_pass_unchanged(self):
        self.assertEqual({s["language"] for s in FIDELITY}, {"en", "ne", "ne-romanized", "mixed"})
        for sample in FIDELITY:
            with self.subTest(sample=sample["id"]):
                reference = MultilingualExtraction(**sample["reference_extraction"])
                for item in (*reference.skills, *reference.occupations, *reference.experience, *reference.qualifications):
                    self.assertIn(item.phrase, sample["input"])
                result = analyze(sample["input"], context=sample["context"], **sample["reference_extraction"])
                self.assertEqual(result["language"], sample["language"])
                self.assertFalse([s for s in result["contextual_skills"] if s["restored_qualifiers"]])
                eligible = [s["normalized_english"] for s in result["contextual_skills"] if s["assignment_eligible"]]
                self.assertEqual(eligible, sample["expected"]["skills"])
                self.assertEqual([s["normalized_english"] for s in result["negated_skills"]], sample["expected"]["negated_skills"])
                self.assertEqual([o["normalized_english"] for o in result["occupation_suggestions"]], sample["expected"]["occupations"])
                for item in result["contextual_skills"]:
                    if sample["context"] == "job":
                        self.assertEqual(item["assertion_type"], f"{item['requirement']}_job_skill")
