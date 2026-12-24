"""Offline checks that stated detail survives extraction.

Provider answers are written by hand, including the faults seen in live answers.
They show what the pipeline repairs or rejects, not how a provider behaves.
"""

import json
import time
from pathlib import Path
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase

from taxonomy.contextual_validation import classify_occupation, classify_skill
from taxonomy.models import (
    Category, EscoDatasetRelease, EscoSkill, EscoSkillLabel, SkillAlias, SkillTag, Subcategory,
)
from taxonomy.nlp_schemas import CandidateSelectionBatch, ExtractedOccupation, ExtractedSkill, MultilingualExtraction
from taxonomy.nlp_services import analyze_occupational_text
from taxonomy.occupational_lexicon import names_activity, resolve_language
from taxonomy.semantic_candidates import SkillCandidates
from taxonomy.services import SkillMatchResult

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


def described(text, item, **kwargs):
    """The skill as the pipeline understands it."""
    return analyze(text, skills=[item], **kwargs)["contextual_skills"][0]


class QualifierTests(TestCase):
    def test_directly_attached_qualifiers_are_restored(self):
        for text, phrase, english, whole, expected in (
            ("Malai Nepali khana pakauna aauxa.", "khana pakauna", "food cooking", "Nepali khana pakauna", "Nepali food cooking"),
            ("म घर सफा गर्छु र चिनियाँ खाना पकाउँछु।", "खाना पकाउँछु", "cooking food", "चिनियाँ खाना पकाउँछु", "cooking Chinese food"),
            ("Kath ko furniture banauchu", "furniture banauchu", "furniture making", "Kath ko furniture banauchu", "wooden furniture making"),
            ("म काठको ढोका बनाउँछु", "काठको ढोका बनाउँछु", "making doors", "काठको ढोका बनाउँछु", "making wooden doors"),
            ("I polish the marble floors", "polish the marble floors", "floor polishing", "polish the marble floors", "marble floor polishing"),
            ("I repair leaking taps.", "repair leaking taps", "tap repair", "repair leaking taps", "leaking tap repair"),
            ("Silai machine marmat garchu", "Silai machine marmat", "machine repair", "Silai machine marmat", "sewing machine repair"),
        ):
            with self.subTest(text=text):
                item = described(text, skill(phrase, english))
                self.assertEqual((item["phrase"], item["normalized_english"]), (whole, expected))
                self.assertEqual(len(item["restored_qualifiers"]), 1)
                self.assertIn(item["phrase"], text)

    def test_anything_less_certain_is_reported_and_not_rewritten(self):
        for text, phrase, english, stated in (
            # Negated conditions
            ("I repair non-leaking taps", "repair non-leaking taps", "tap repair", ["non-leaking"]),
            ("I store non wooden doors", "store non wooden doors", "door storage", ["non wooden"]),
            # Recipients and nationality, not a specialization
            ("I teach Chinese children maths", "teach Chinese children maths", "maths teaching", ["Chinese"]),
            ("I cook for Indian families", "cook for Indian families", "food cooking", ["Indian"]),
            ("Nepali bachchalai khana khuwauchu", "Nepali bachchalai khana khuwauchu", "feeding food", ["Nepali"]),
            # Locations
            ("म घरमा खाना पकाउँछु", "खाना पकाउँछु", "food cooking", ["घरमा"]),
            ("Ghar ma khana pakauchu", "khana pakauchu", "food cooking", ["Ghar ma"]),
            # Equipment used, or cargo carried
            ("I load bricks on a truck", "load bricks on a truck", "loading", ["bricks", "truck"]),
            # Which noun it belongs to, or whether the list is complete, is unclear
            ("I fit glass and steel doors", "steel doors", "door fitting", ["steel"]),
            ("I fit wooden doors and glass windows", "wooden doors and glass windows", "door and window fitting", ["wooden", "glass"]),
            # The noun is not in the English name
            ("I cook Indian food", "cook", "cooking", ["Indian"]),
        ):
            with self.subTest(text=text):
                item = described(text, skill(phrase, english))
                self.assertEqual((item["phrase"], item["normalized_english"]), (phrase, english))
                self.assertEqual(item["restored_qualifiers"], [])
                self.assertEqual(item.get("unresolved_qualifiers"), stated)

    def test_nothing_is_reported_when_nothing_is_missing(self):
        for text, item in (
            ("Khana pakauchu", skill("Khana pakauchu", "food cooking")),
            ("Kath ko kaam garchu", skill("Kath ko kaam", "carpentry")),
            ("I repair wooden doors. I cook food.", skill("cook food", "food cooking")),
            ("Khana pakauchu ra kath ko furniture banauchu", skill("Khana pakauchu", "food cooking")),
            ("House wiring aauxa. Car wiring aaudaina", skill("wiring", "wiring")),
            ("I cook Nepali food", skill("prepare meals", "meal preparation")),
            ("म काठमाडौंमा खाना पकाउँछु", skill("खाना पकाउँछु", "food cooking")),
        ):
            with self.subTest(text=text):
                result = described(text, item)
                self.assertEqual((result["phrase"], result["normalized_english"]), (item.phrase, item.normalized_english))
                self.assertEqual((result["restored_qualifiers"], result.get("unresolved_qualifiers", [])), ([], []))

    def test_other_judgements_are_unchanged(self):
        for text, context, item, assertion in (
            ("Nepali khana pakauna aaudaina", "worker", skill("khana pakauna", "food cooking"), "negated_worker_ability"),
            ("Maybe I can cook Thai food", "worker", skill("cook Thai food", "food cooking"), "uncertain_ability"),
            ("I want to learn wooden furniture making", "worker", skill("furniture making", "furniture making"), "learning_interest"),
            ("Steel door fitting required, brick laying preferred", "job", skill("door fitting", "door fitting", "required"), "required_job_skill"),
            ("Brick laying required, steel door fitting preferred", "job", skill("door fitting", "door fitting", "preferred"), "preferred_job_skill"),
        ):
            with self.subTest(text=text):
                result = described(text, item, context=context)
                self.assertEqual(len(result["restored_qualifiers"]), 1)
                self.assertEqual(result["assertion_type"], assertion)
                self.assertEqual((result["requirement"], result["negated"]), (item.requirement, item.negated))


class SpecializationEvidenceTests(SimpleTestCase):
    def test_long_repetitive_input_is_handled_quickly(self):
        started = time.perf_counter()
        self.eligible("nepali " * 700 + "wiring", "wiring", "house wiring")
        self.assertLess(time.perf_counter() - started, 5)

    def eligible(self, text, phrase, english):
        return classify_skill(text, skill(phrase, english), context="worker")["assignment_eligible"]

    def test_unrelated_words_do_not_support_a_specialization(self):
        for text, phrase, english in (
            # Another predicate or a coordinated task
            ("म घर सफा गर्छु र wiring गर्छु", "wiring", "house wiring"),
            ("म नेपाली बोल्छु र cooking गर्छु", "cooking", "Nepali cuisine cooking"),
            ("म नेपाली बोल्छु र खाना पकाउँछु", "खाना पकाउँछु", "Nepali food cooking"),
            ("Ghar safa ra wiring garchu", "wiring", "house wiring"),
            ("I clean the house and do wiring", "wiring", "house wiring"),
            ("I guard a house while wiring cars", "wiring cars", "house wiring"),
            ("I wash cars, driving also", "driving", "car driving"),
            # Speech, recipients and places
            ("I speak Nepali and enjoy cooking", "cooking", "Nepali cooking"),
            ("Nepali speaking cooking helper", "cooking", "Nepali cooking"),
            ("I do cooking for Indian customers", "cooking", "Indian cooking"),
            ("I do cooking in a Chinese hotel", "cooking", "Chinese cooking"),
            ("I teach Chinese children maths", "teach Chinese children maths", "Chinese teaching"),
            # Another word, or a different specialization
            ("I do warehouse wiring", "wiring", "house wiring"),
            ("I do truck driving", "truck driving", "car driving"),
            ("I do Nepali cooking", "Nepali cooking", "Indian cooking"),
            # Negated
            ("I do non-house wiring", "wiring", "house wiring"),
            ("I repair non-leaking taps", "repair non-leaking taps", "leaking tap repair"),
        ):
            with self.subTest(text=text):
                self.assertFalse(self.eligible(text, phrase, english))

    def test_stated_specializations_are_kept(self):
        for text, phrase, english in (
            ("म घरको wiring गर्छु", "wiring", "house wiring"),
            ("I know how to do electrical wiring in a house", "electrical wiring", "house wiring"),
            ("I do domestic wiring", "domestic wiring", "house wiring"),
            ("म नेपाली cooking गर्छु", "cooking", "Nepali cooking"),
            ("Nepali ra Indian khana pakauchu", "khana pakauchu", "Nepali and Indian food cooking"),
            ("I cook Nepali and Indian food", "cook Nepali and Indian food", "Nepali and Indian food cooking"),
            ("I cook Chinese fast food", "cook Chinese fast food", "Chinese fast food cooking"),
            ("Chinese momo pakauchu", "momo pakauchu", "Chinese momo cooking"),
            ("I teach Nepali language", "teach Nepali language", "Nepali language teaching"),
            ("I look after Chinese children", "look after Chinese children", "caring for Chinese children"),
            ("I paint interior rooms", "paint interior rooms", "interior wall painting"),
        ):
            with self.subTest(text=text):
                self.assertTrue(self.eligible(text, phrase, english))


class AffirmativeEvidenceTests(SimpleTestCase):
    """A recognized specialization needs evidence; no contradiction is not enough."""

    def eligible(self, text, phrase, english):
        return classify_skill(text, skill(phrase, english), context="worker")["assignment_eligible"]

    def test_absent_qualifiers_are_not_accepted(self):
        for text, phrase, english in (
            ("I repair taps", "repair taps", "leaking tap repair"),
            ("I weld frames", "weld frames", "steel frame welding"),
            ("I drive", "drive", "truck driving"),
            ("I cook", "cook", "fish cooking"),
            ("I cook food", "cook food", "Thai food cooking"),
            ("I paint", "paint", "interior painting"),
            ("I clean", "clean", "window cleaning"),
            ("Dhara marmat garchu", "Dhara marmat", "leaking tap repair"),
            ("म ढोका बनाउँछु", "ढोका बनाउँछु", "wooden door making"),
            ("Khana pakauchu", "Khana pakauchu", "Nepali food cooking"),
            ("I teach children", "teach children", "Chinese language teaching"),
            # The provider's phrase is not in the text
            ("I repair taps", "fixing of taps", "leaking tap repair"),
            # Stated of another task, a place, or something excluded
            ("I weld frames, steel polishing also", "weld frames", "steel frame welding"),
            ("I weld frames in a steel factory", "weld frames", "steel frame welding"),
            ("Steel factory ma frame weld garchu", "frame weld", "steel frame welding"),
            ("I repair taps in wooden houses", "repair taps", "wooden tap repair"),
            ("I repair everything except leaking taps", "leaking taps", "leaking tap repair"),
            ("Nepali khana bahek aru pakauchu", "aru pakauchu", "Nepali food cooking"),
        ):
            with self.subTest(text=text, english=english):
                self.assertFalse(self.eligible(text, phrase, english))

    def test_synonyms_and_translations_are_evidence(self):
        for text, phrase, english in (
            ("Chuheko dhara marmat garchu", "Chuheko dhara marmat", "leaking tap repair"),
            ("म चुहिएको पाइप मर्मत गर्छु", "चुहिएको पाइप मर्मत", "leaking pipe repair"),
            ("I fix leakage in pipes", "fix leakage in pipes", "leaking pipe repair"),
            ("Kath ko dhoka banauchu", "Kath ko dhoka banauchu", "wooden door making"),
            ("म दाउरा काट्छु", "दाउरा काट्छु", "wood cutting"),
            ("Dhalan garchu", "Dhalan", "concrete casting"),
            ("Bike marmat garchu", "Bike marmat", "motorcycle repair"),
            ("म गाडी चलाउँछु", "गाडी चलाउँछु", "car driving"),
            ("म माछा पकाउँछु", "माछा पकाउँछु", "fish cooking"),
            ("म ट्रक चलाउँछु", "ट्रक चलाउँछु", "truck driving"),
            ("Kotha rang lagauchu", "Kotha rang lagauchu", "interior wall painting"),
            ("I weld frames made of steel", "weld frames", "steel frame welding"),
            ("I work in steel welding", "steel welding", "steel welding"),
            ("म घरायसी सरसफाइ गर्छु", "घरायसी सरसफाइ", "house cleaning"),
            ("Nepali khana matra hoina, Indian khana pani pakauchu", "Nepali khana", "Nepali food cooking"),
            ("I repair taps, leaking taps", "fixing of taps", "leaking tap repair"),
        ):
            with self.subTest(text=text):
                self.assertTrue(self.eligible(text, phrase, english))

    def test_generic_skills_and_trades_need_no_qualifier(self):
        for text, phrase, english in (
            ("I repair taps", "repair taps", "tap repair"),
            ("I weld frames", "weld frames", "frame welding"),
            ("Dakarmi kaam garchu", "Dakarmi kaam", "masonry"),
            ("Sikarmi kaam garchu", "Sikarmi kaam", "carpentry"),
            ("Luga silauchu", "Luga silauchu", "sewing clothes"),
            ("म खाना पकाउँछु", "खाना पकाउँछु", "food cooking"),
            ("म बच्चा हेर्छु", "बच्चा हेर्छु", "child care"),
            ("म भाँडा माझ्छु", "भाँडा माझ्छु", "dishwashing"),
        ):
            with self.subTest(text=text):
                self.assertTrue(self.eligible(text, phrase, english))


class ExcludedQualifierTests(TestCase):
    def test_excluded_qualifiers_are_kept_as_written_and_never_restored(self):
        for text, phrase, english, stated in (
            ("Ma Nepali khana bahek aru pakauchu", "Nepali khana", "food cooking", "Nepali khana bahek"),
            ("Ma Nepali khana bahek aru pakauchu", "Nepali khana bahek aru pakauchu", "food cooking", "Nepali khana bahek"),
            ("Ma leaking taps bahek marmat garchu", "leaking taps", "tap repair", "leaking taps bahek"),
            ("leaking taps bahek", "leaking taps", "tap repair", "leaking taps bahek"),
            ("म नेपाली खाना बाहेक पकाउँछु", "नेपाली खाना", "food cooking", "नेपाली खाना बाहेक"),
            ("Kath ko dhoka banauna chhodera aru garchu", "Kath ko dhoka banauna", "door making", "Kath ko dhoka banauna chhodera"),
            ("I repair everything except leaking taps", "leaking taps", "tap repair", "except leaking"),
            ("I cook anything other than Indian food", "cook anything other than Indian food", "food cooking", "other than Indian"),
            ("I fit all doors excluding steel doors", "steel doors", "door fitting", "excluding steel"),
        ):
            with self.subTest(text=text, phrase=phrase):
                result = analyze(text, skills=[skill(phrase, english)])
                item = result["contextual_skills"][0]
                self.assertEqual((item["phrase"], item["normalized_english"]), (phrase, english))
                self.assertEqual(item["restored_qualifiers"], [])
                self.assertTrue(any(stated in words for words in item["unresolved_qualifiers"]), item["unresolved_qualifiers"])
                self.assertEqual(result["extracted_skills"], [skill(phrase, english).model_dump()])


class OccupationTitleTests(SimpleTestCase):
    def test_tasks_are_not_titles(self):
        for text, context, item, skills in (
            ("We need a worker for house wiring.", "job", job("house wiring"), ()),
            ("We need someone to repair motorcycles", "job", job("repair motorcycles", "motorcycle mechanic"),
             (skill("repair motorcycles", "motorcycle repair"),)),
            ("Ma khana pakauchu", "worker", job("khana pakauchu", "cook"), ()),
            ("म पाइप जडान गर्छु", "worker", job("पाइप जडान", "plumber"), ()),
            ("Sarsafai ko kaam garchu", "worker", job("Sarsafai ko kaam", "cleaning"), ()),
            ("I do water pipe fitting", "worker", job("water pipe fitting"), ()),
            ("Computer repair garne", "worker", job("Computer repair"), ()),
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
            ("I am the person in charge of road construction", "person in charge of road construction", "person in charge of road construction"),
            ("Ma road construction in charge hu", "road construction in charge", "road construction in charge"),
            ("I am head of cleaning", "head of cleaning", "head of cleaning"),
            ("I am a machine operative cigar production", "machine operative cigar production", "machine operative"),
            ("Ma driver ko kaam garchu", "driver ko kaam garchu", "driver"),
            ("Ma security guard hunchhu", "security guard hunchhu", "security guard"),
            ("House painting worker needed", "House painting", "house painter"),
            ("म निर्माण ठेकेदार हुँ", "निर्माण ठेकेदार", "construction contractor"),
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
            # One English word is not a clause, and digits are not a language.
            ("Ma tiles fit garna sakchhu with cement", "ne-romanized", "ne-romanized"),
            ("Ma tiles fit garna sakchhu with cement", "mixed", "ne-romanized"),
            ("Ma hotel ko manager for night shift ho", "ne-romanized", "ne-romanized"),
            ("१२३ I install pipes", "en", "en"), ("१२३ I install pipes", "mixed", "en"),
            ("Ma ५ barsa kaam gareko", "ne-romanized", "ne-romanized"), ("१२३ ।", "unknown", "unknown"),
            # Ambiguous: a name, or an English fragment. The claim stands.
            ("I work for Tara", "en", "en"), ("I sell pani puri", "en", "en"),
            ("Driver must, licence chahincha", "mixed", "mixed"), ("Driver must, licence chahincha", "ne-romanized", "ne-romanized"),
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
        cls.cooking, cls.nepali, cls.doors = (
            SkillTag.objects.create(subcategory=area, name=name)
            for name in ("Food Cooking", "Nepali Food Cooking", "Door Fitting")
        )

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

    def test_source_meaning_is_kept_when_the_taxonomy_maps_to_a_general_skill(self):
        SkillAlias.objects.create(skill=self.doors, phrase="steel door fitting", language="EN")
        result = analyze("I do steel door fitting", skills=[skill("steel door fitting", "door fitting")])
        self.assertEqual(self.names(result), ["Door Fitting"])
        self.assertEqual(result["contextual_skills"][0]["normalized_english"], "steel door fitting")
        self.assertEqual(result["contextual_skills"][0]["restored_qualifiers"], ["steel"])

    def test_a_fuzzy_match_cannot_add_a_specialization(self):
        self.cooking.delete()
        similar = SkillMatchResult(self.nepali, "fuzzy", 95.0, "food cooking", candidate=self.nepali)
        for text, english, expected in (
            ("I cook food", "food cooking", []),
            ("I speak Nepali and cook food", "food cooking", []),
            ("I cook Nepali food", "Nepali foods cooking", ["Nepali Food Cooking"]),
        ):
            phrase = text[text.index("cook"):]
            with self.subTest(text=text), patch("taxonomy.nlp_services.normalize_skill_phrase", return_value=similar):
                result = analyze(text, skills=[skill(phrase, english)])
                self.assertEqual([i["name"] for i in result["local_skill_suggestions"] if i["method"] == "fuzzy"], expected)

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


class CanonicalTargetTests(TestCase):
    """Every way of reaching a taxonomy skill applies the same evidence rule."""

    @classmethod
    def setUpTestData(cls):
        area = Subcategory.objects.create(category=Category.objects.create(name="Repairs"), name="Plumbing")
        cls.leaking, cls.general = (SkillTag.objects.create(subcategory=area, name=n) for n in ("Leaking Tap Repair", "Lock Repair"))
        for phrase in ("tap repair", "dhara marmat", "leaking tap fixing"):
            SkillAlias.objects.create(skill=cls.leaking, phrase=phrase, language="EN")
        SkillAlias.objects.create(skill=cls.general, phrase="tala marmat", language="NE_ROMANIZED")
        release = EscoDatasetRelease.objects.create(version="test", source_name="test")
        cls.steel = EscoSkill.objects.create(
            release=release, concept_uri="http://example.test/skill/steel", preferred_label="weld steel frames",
            skill_type="skill/competence", status="released")
        EscoSkillLabel.objects.create(
            skill=cls.steel, language="en", kind="alternative", label="frame welding", normalized_label="frame welding")

    def confirmable(self, result):
        return [i["name"] for i in result["local_skill_suggestions"]] + [
            i["preferred_label"] for i in result["esco_skill_suggestions"] if i["confirmation_eligible"]]

    def test_exact_names_and_aliases(self):
        for text, phrase, english, expected in (
            ("I repair taps", "repair taps", "leaking tap repair", []),
            ("I repair taps", "repair taps", "tap repair", []),
            # Found by the text scan, with no provider answer
            ("I do tap repair", None, None, []),
            ("Dhara marmat garchu", None, None, []),
            ("Dhara marmat garchu", "Dhara marmat", "tap repair", []),
            ("I repair leaking taps", "repair leaking taps", "leaking tap repair", ["Leaking Tap Repair"]),
            ("I repair leaking taps", "repair leaking taps", "tap repair", ["Leaking Tap Repair"]),
            ("I do leaking tap fixing", None, None, ["Leaking Tap Repair"]),
            ("Tala marmat garchu", "Tala marmat", "lock repair", ["Lock Repair"]),
            ("Tala marmat garchu", None, None, ["Lock Repair"]),
        ):
            with self.subTest(text=text, english=english):
                result = analyze(text, skills=[skill(phrase, english)] if phrase else [])
                self.assertEqual(self.confirmable(result), expected)
                if not expected:
                    self.assertTrue(result["unresolved_terms"])

    def test_an_unsupported_phrase_does_not_block_a_supported_one(self):
        result = analyze("I do tap repair. I mend leaking taps.", skills=[skill("mend leaking taps", "leaking tap repair")])
        self.assertEqual(self.confirmable(result), ["Leaking Tap Repair"])

    def test_fuzzy_targets(self):
        match = SkillMatchResult(self.leaking, "fuzzy", 95.0, "x", candidate=self.leaking)
        for text, expected in (("I mend taps", []), ("I mend leaking taps", ["Leaking Tap Repair"])):
            with self.subTest(text=text), patch("taxonomy.nlp_services.normalize_skill_phrase", return_value=match):
                self.assertEqual(self.confirmable(analyze(text, skills=[skill(text[2:], "tap mending")])), expected)

    def test_exact_esco_labels(self):
        for text, expected in (("I weld frames", []), ("I weld steel frames", ["weld steel frames"])):
            with self.subTest(text=text):
                self.assertEqual(self.confirmable(analyze(text, skills=[skill(text[2:], "frame welding")])), expected)

    def run_semantic(self, text, english):
        provider = Mock(spec=["extract", "disambiguate_batch"])
        provider.extract.return_value = MultilingualExtraction(language="en", skills=[skill(text[2:], english)])
        provider.disambiguate_batch.side_effect = lambda requests, context: CandidateSelectionBatch(selections=[
            {"request_key": r["request_key"], "selected_identifier": r["candidates"][0]["identifier"],
             "relation": "equivalent", "rationale": ""} for r in requests])
        with patch("taxonomy.nlp_services.semantic_candidates.retrieve_skill_candidates") as retrieve:
            retrieve.side_effect = lambda phrases: ("used", [SkillCandidates(local=[self.leaking]) for _ in phrases])
            return analyze_occupational_text(text, provider=provider), retrieve.call_args.args[0]

    def test_unsupported_names_are_not_queried_and_unsupported_targets_not_confirmable(self):
        result, queries = self.run_semantic("I mend taps", "leaking tap mending")
        self.assertEqual((queries, self.confirmable(result)), ([], []))
        result, queries = self.run_semantic("I mend taps", "tap mending")
        self.assertEqual((queries, self.confirmable(result)), ([("mend taps", "tap mending")], []))
        self.assertEqual(result["local_skill_review_suggestions"][0]["relation"], "narrower")
        result, queries = self.run_semantic("I mend leaking taps", "leaking tap mending")
        self.assertEqual((queries, self.confirmable(result)), ([("mend leaking taps", "leaking tap mending")], ["Leaking Tap Repair"]))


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
