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
from taxonomy import esco_services
from taxonomy.models import (
    Category, EscoDatasetRelease, EscoSkill, EscoSkillLabel, LocalSkillEscoMapping, SkillAlias, SkillTag, Subcategory,
)
from taxonomy.nlp_schemas import CandidateSelectionBatch, ExtractedOccupation, ExtractedSkill, MultilingualExtraction
from taxonomy.nlp_services import analyze_occupational_text
from taxonomy.occupational_lexicon import QUALIFIERS, names_activity, resolve_language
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
    def test_omitted_qualifiers_are_reported_and_never_inserted(self):
        for text, phrase, english, stated in (
            ("Malai Nepali khana pakauna aauxa.", "khana pakauna", "food cooking", "Nepali"),
            ("म घर सफा गर्छु र चिनियाँ खाना पकाउँछु।", "खाना पकाउँछु", "cooking food", "चिनियाँ"),
            ("Kath ko furniture banauchu", "furniture banauchu", "furniture making", "Kath ko"),
            ("म काठको ढोका बनाउँछु", "काठको ढोका बनाउँछु", "making doors", "काठको"),
            ("I polish the marble floors", "polish the marble floors", "floor polishing", "marble"),
            ("I repair leaking taps.", "repair leaking taps", "tap repair", "leaking"),
            ("Silai machine marmat garchu", "Silai machine marmat", "machine repair", "Silai"),
        ):
            with self.subTest(text=text):
                item = described(text, skill(phrase, english))
                self.assertEqual((item["phrase"], item["normalized_english"]), (phrase, english))
                self.assertEqual((item["restored_qualifiers"], item["unresolved_qualifiers"]), ([], [stated]))
                self.assertTrue(item["assignment_eligible"])

    def test_places_recipients_and_conditions_are_reported_as_written(self):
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
            ("Kath ko kaam garchu", skill("Kath ko kaam", "wood work")),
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

    def test_claims_that_are_not_positive_keep_their_judgement_and_detail(self):
        for text, context, item, assertion in (
            ("I do not repair leaking taps", "worker", skill("repair leaking taps", "tap repair"), "negated_worker_ability"),
            ("Nepali khana pakauna aaudaina", "worker", skill("khana pakauna", "food cooking"), "negated_worker_ability"),
            # Only the provider noticed the negation
            ("Chuhine dhara banauna sakdina", "worker", skill("Chuhine dhara banauna", "tap repair", negated=True), "negated_worker_ability"),
            ("Steel door fitting is not required", "job", skill("Steel door fitting", "door fitting"), "excluded_job_requirement"),
            ("Maybe I can cook Thai food", "worker", skill("cook Thai food", "food cooking"), "uncertain_ability"),
            ("I want to learn wooden furniture making", "worker", skill("wooden furniture making", "furniture making"), "learning_interest"),
            ("Nepali khana banauna sikna chahanchu", "worker", skill("Nepali khana banauna", "food cooking"), "learning_interest"),
            ("I have a licence for sewing machine repair", "worker", skill("sewing machine repair", "machine repair"), "qualification"),
            # Another part of the name is unsupported
            ("I fit wooden doors", "worker", skill("fit wooden doors", "house door fitting"), "underspecified_concept"),
        ):
            with self.subTest(text=text):
                result = described(text, item, context=context)
                self.assertEqual((result["phrase"], result["normalized_english"]), (item.phrase, item.normalized_english))
                self.assertEqual((result["restored_qualifiers"], result["assertion_type"]), ([], assertion))
                self.assertTrue(result["unresolved_qualifiers"])

    def test_requirement_is_kept_when_a_detail_is_reported(self):
        for text, item, assertion in (
            ("Steel door fitting required, brick laying preferred", skill("door fitting", "door fitting", "required"), "required_job_skill"),
            ("Brick laying required, steel door fitting preferred", skill("door fitting", "door fitting", "preferred"), "preferred_job_skill"),
        ):
            with self.subTest(text=text):
                result = described(text, item, context="job")
                self.assertEqual([words.casefold() for words in result["unresolved_qualifiers"]], ["steel"])
                self.assertEqual((result["restored_qualifiers"], result["assertion_type"]), ([], assertion))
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
            # Only where the work is, or part of another object
            ("I paint windows at a house", "paint windows", "house painting"),
            ("I paint windows in old houses", "paint windows", "house painting"),
            ("म घरमा झ्याल रङ्गाउँछु", "झ्याल रङ्गाउँछु", "house painting"),
            ("Ghar ma jhyal rang lagauchu", "jhyal rang lagauchu", "house painting"),
            ("I paint windows of a house", "paint windows of a house", "house painting"),
            ("I clean house windows", "clean house windows", "house cleaning"),
            ("I sell food on a bus", "sell food", "bus cleaning"),
            ("I repair phones in a car", "repair phones", "car repair"),
            ("I paint windows next to a house", "paint windows", "house painting"),
            ("I paint windows close to old houses", "paint windows", "house painting"),
            ("I paint windows in front of the house", "paint windows", "house painting"),
            ("म गाडीमा खाना बेच्छु", "खाना बेच्छु", "car sales"),
            ("I do electrical wiring in a house", "electrical wiring", "house wiring"),
            # Reads like a place, so it is left for review
            ("I fix leakage in pipes", "fix leakage in pipes", "leaking pipe repair"),
            ("I do cooking at a Nepali food stall", "cooking", "Nepali cooking"),
            # Negated
            ("I do non-house wiring", "wiring", "house wiring"),
            ("I repair non-leaking taps", "repair non-leaking taps", "leaking tap repair"),
        ):
            with self.subTest(text=text):
                self.assertFalse(self.eligible(text, phrase, english))

    def test_stated_specializations_are_kept(self):
        for text, phrase, english in (
            ("म घरको wiring गर्छु", "wiring", "house wiring"),
            ("I do domestic wiring", "domestic wiring", "house wiring"),
            ("I have experience in house wiring", "house wiring", "house wiring"),
            ("I am skilled in car repair", "car repair", "car repair"),
            ("I work on roofs", "work on roofs", "roof work"),
            ("Ghar ko wiring ma kaam garchu", "Ghar ko wiring", "house wiring"),
            ("I paint houses and windows", "paint houses", "house painting"),
            ("I have experience in Nepali food", "Nepali food", "Nepali food cooking"),
            ("म नेपाली cooking गर्छु", "cooking", "Nepali cooking"),
            ("Nepali ra Indian khana pakauchu", "khana pakauchu", "Nepali and Indian food cooking"),
            ("I cook Nepali and Indian food", "cook Nepali and Indian food", "Nepali and Indian food cooking"),
            ("I cook Chinese fast food", "cook Chinese fast food", "Chinese fast food cooking"),
            ("Chinese momo pakauchu", "momo pakauchu", "Chinese momo cooking"),
            ("I teach Nepali language", "teach Nepali language", "Nepali language teaching"),
            ("I look after Chinese children", "look after Chinese children", "caring for Chinese children"),
            ("I paint interior rooms", "paint interior rooms", "interior painting"),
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
            ("I fix pipe leakage", "fix pipe leakage", "leaking pipe repair"),
            ("Kath ko dhoka banauchu", "Kath ko dhoka banauchu", "wooden door making"),
            ("म माछा पकाउँछु", "माछा पकाउँछु", "fish cooking"),
            ("म ट्रक चलाउँछु", "ट्रक चलाउँछु", "truck driving"),
            ("I drive lorries", "drive lorries", "truck driving"),
            ("म मोटरसाइकल मर्मत गर्छु", "मोटरसाइकल मर्मत", "motorcycle repair"),
            ("Bhitra ko wall paint garchu", "Bhitra ko wall paint", "interior wall painting"),
            ("Dozer chalauchu", "Dozer chalauchu", "bulldozer operation"),
            ("Dailo banauchu", "Dailo banauchu", "door making"),
            ("म कार मर्मत गर्छु", "कार मर्मत", "car repair"),
            ("I cook traditional Newari food", "cook traditional Newari food", "Newari food cooking"),
            ("I weld frames made of steel", "weld frames", "steel frame welding"),
            ("I work in steel welding", "steel welding", "steel welding"),
            ("म घरायसी सरसफाइ गर्छु", "घरायसी सरसफाइ", "house cleaning"),
            ("Nepali khana matra hoina, Indian khana pani pakauchu", "Nepali khana", "Nepali food cooking"),
            ("I repair taps, leaking taps", "fixing of taps", "leaking tap repair"),
        ):
            with self.subTest(text=text):
                self.assertTrue(self.eligible(text, phrase, english))

    def test_related_words_are_not_evidence(self):
        for text, english in (
            # Broader, narrower or sibling things
            ("repair vehicles", "car repair"), ("gadi marmat", "car repair"), ("गाडी मर्मत", "car repair"),
            ("drive a jeep", "car driving"), ("drive a van", "car driving"),
            ("use a dozer", "excavator operation"), ("operate a JCB", "excavator operation"),
            ("operate a backhoe", "excavator operation"), ("employ diggers", "excavator operation"),
            ("drive a tipper", "truck driving"), ("drive a microbus", "bus driving"),
            ("repair scooters", "motorcycle repair"), ("बाइक मर्मत", "motorcycle repair"), ("bike marmat", "motorcycle repair"), ("repair bikes", "motorcycle repair"),
            ("repair chairs", "furniture repair"), ("make cupboards", "furniture making"), ("make furniture", "cabinet making"),
            ("cook seafood", "fish cooking"), ("clean apartments", "house cleaning"), ("clean buildings", "house cleaning"),
            ("repair gates", "door repair"), ("repair shutters", "door repair"),
            # Parts, surfaces and materials
            ("polish glass panels", "window polishing"), ("clean mirrors", "glass cleaning"), ("clean glass", "window cleaning"),
            ("paint rooms", "interior painting"), ("paint houses", "wall painting"), ("paint interiors", "wall painting"),
            ("lay tiles", "floor laying"), ("repair jasta", "roof repair"), ("maintain a garden", "outdoor maintenance"),
            ("fix rebar", "steel fixing"), ("polish stainless ware", "steel polishing"), ("fit plywood", "wooden panel fitting"),
            ("spread gitti", "stone spreading"), ("cut daura", "wood cutting"),
            # Activities and trades
            ("do plumbing", "pipe repair"), ("do plumbing", "tap repair"), ("do drain work", "pipe repair"),
            ("build formwork", "concrete work"), ("dhalan garne", "concrete work"), ("do housekeeping", "house cleaning"),
            ("do barbecue", "grilled food cooking"), ("do tailoring", "sewing machine repair"), ("do drip irrigation", "leaking pipe repair"),
            # Ambiguous words
            ("chhala ko upachar", "leather treatment"), ("छाला उपचार", "leather treatment"), ("clean a truck cab", "taxi cleaning"),
            ("उनको काम", "woollen work"), ("nal marmat", "tap repair"), ("paint cars inside a garage", "interior painting"),
            # A nationality that is not a cuisine
            ("clean a Nepali kitchen for cooking", "Nepali cooking"), ("help a Chinese cook", "Chinese cooking"),
            ("teach in a Chinese school", "Chinese language teaching"), ("cook Nepali school meals", "Nepali food cooking"),
        ):
            with self.subTest(text=text, english=english):
                self.assertFalse(self.eligible(f"I {text}", text, english))

    def test_every_claim_is_evidence_for_itself_and_for_no_other_meaning(self):
        shared = {frozenset(pair) for pair in (("interior", "indoor"), ("exterior", "outdoor"))}
        for qualifier in QUALIFIERS:
            word = "sewing machine" if qualifier.english == "sewing" else qualifier.english
            self.assertTrue(qualifier.source.search(word) and qualifier.claims.search(word), word)
            for other in QUALIFIERS:
                if other is not qualifier and frozenset((qualifier.english, other.english)) not in shared:
                    self.assertFalse(other.source.search(word), (word, other.english))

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


class DenialTests(SimpleTestCase):
    def assertion(self, text, phrase, context="worker"):
        return classify_skill(text, skill(phrase, "some skill"), context=context)["assertion_type"]

    def test_inability_is_denied_even_if_the_provider_says_positive(self):
        for text, phrase in (
            ("I am unable to repair leaking taps.", "repair leaking taps"),
            ("I am incapable of welding", "welding"), ("I have an inability to weld", "weld"),
            ("I lack the ability to repair taps.", "repair taps"), ("I lack any skill to weld", "weld"), ("I lack welding skills", "welding"),
            ("I can’t repair taps", "repair taps"), ("I don’t weld", "weld"), ("I cant weld", "weld"), ("I dont weld", "weld"),
            ("I couldn't weld", "weld"), ("I won't weld", "weld"), ("I haven't done welding", "welding"),
            ("Dhara marmat garna sakdina", "Dhara marmat"), ("Welding garna jandina", "Welding"),
            ("Khana pakaundina", "Khana pakaundina"), ("Welding gardaina", "Welding"), ("Welding garna aaundaina", "Welding"),
            ("Malai welding ko gyan chhaina", "welding"), ("Welding garna nasakne", "Welding"),
            ("म धारा मर्मत गर्न सक्दिन", "धारा मर्मत"), ("म वेल्डिङ गर्न जान्दिनँ", "वेल्डिङ"),
            ("म खाना पकाउँदिन", "खाना पकाउँदिन"), ("उनी वेल्डिङ गर्दैनन्", "वेल्डिङ"), ("वेल्डिङ गर्न असमर्थ छु", "वेल्डिङ"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.assertion(text, phrase), "negated_worker_ability")
        self.assertEqual(self.assertion("Workers unable to weld need not apply", "weld", "job"), "excluded_job_requirement")

    def test_similar_words_are_not_denials(self):
        for text, phrase in (
            ("म हरेक दिन खाना पकाउँछु", "खाना पकाउँछु"), ("म दैनिक सफाइ गर्छु", "सफाइ"), ("म प्रतिदिन सफाइ गर्छु", "सफाइ"),
            ("I care for people unable to walk", "care for people"), ("Ma dinahu safai garchu", "safai"),
            ("I am unable to weld but I repair taps", "repair taps"), ("I lack the ability to weld but I repair taps", "repair taps"), ("Welding garna sakdina tara safai garchu", "safai"),
            ("Welding garna sakdina ra safai garchu", "safai"), ("म वेल्डिङ गर्न सक्दिन र सफाइ गर्छु", "सफाइ"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.assertion(text, phrase), "positive_worker_ability")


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

    def test_provider_wording_is_matched_as_given_and_the_omission_is_reported(self):
        raw = skill("khana pakauna", "food cooking")
        result = analyze("Malai Nepali khana pakauna aauxa.", language="ne", skills=[raw])
        self.assertEqual(self.names(result), ["Food Cooking"])
        self.assertEqual(result["local_skill_suggestions"][0]["input_phrase"], "khana pakauna")
        self.assertEqual(result["extracted_skills"], [raw.model_dump()])
        self.assertEqual(result["contextual_skills"][0]["restored_qualifiers"], [])
        self.assertEqual(result["contextual_skills"][0]["unresolved_qualifiers"], ["Nepali"])
        self.assertEqual((result["language"], result["provider_language"]), ("ne-romanized", "ne"))

    def test_denying_a_specific_skill_keeps_the_general_one(self):
        """Confirmable if the denial has its own exact skill, otherwise for review."""
        text = "Khana pakauchu tara Nepali khana banauna aaudaina."
        general = skill("Khana pakauchu", "food cooking")
        named = skill("Nepali khana banauna", "nepali food cooking", negated=True)
        for order in ([general, named], [named, general]):
            result = analyze(text, language="ne-romanized", skills=order)
            self.assertEqual((self.names(result), result["contradiction_check"]), (["Food Cooking"], "not_needed"))
        result = analyze(text, language="ne-romanized", skills=[general, skill("khana banauna", "food cooking", negated=True)])
        self.assertEqual(self.names(result), [])
        self.assertEqual([(i["name"], i["review_reason"]) for i in result["local_skill_review_suggestions"]],
                         [("Food Cooking", "possible_contradiction")])
        self.assertEqual(result["contextual_skills"][0]["assertion_type"], "positive_worker_ability")
        self.assertEqual(result["negated_skills"][0]["normalized_english"], "food cooking")
        self.assertEqual(result["contextual_skills"][1]["unresolved_qualifiers"], ["Nepali"])

    def test_source_meaning_is_kept_when_the_taxonomy_maps_to_a_general_skill(self):
        SkillAlias.objects.create(skill=self.doors, phrase="steel door fitting", language="EN")
        result = analyze("I do steel door fitting", skills=[skill("steel door fitting", "door fitting")])
        self.assertEqual(self.names(result), ["Door Fitting"])
        self.assertEqual(result["contextual_skills"][0]["normalized_english"], "door fitting")
        self.assertEqual(result["contextual_skills"][0]["unresolved_qualifiers"], ["steel"])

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

    def test_a_denied_claim_still_blocks_when_nothing_affirms_the_skill(self):
        result = analyze("Food cooking garchu bhanne hoina, Nepali khana banauna sakdina", language="ne-romanized", skills=[
            skill("Nepali khana banauna", "food cooking", negated=True)])
        self.assertEqual(self.names(result), [])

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
        cls.pastry, cls.faucets = (EscoSkill.objects.create(
            release=release, concept_uri=f"http://example.test/skill/{key}", preferred_label=label,
            skill_type="skill/competence", status="released",
        ) for key, label in (("pastry", "decorate pastry"), ("faucets", "replace faucets")))

    def setUp(self):
        esco_services.reset_preferred_index()
        self.addCleanup(esco_services.reset_preferred_index)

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

    def test_contradictory_entries_are_denied_in_both_orders(self):
        """The denial wins on every path to a suggestion."""
        for text, phrase, english, other_phrase, other_english in (
            # Identical, with and without an omitted detail
            ("I repair leaking taps", "repair leaking taps", "tap repair", "repair leaking taps", "tap repair"),
            ("Tala marmat", "Tala marmat", "lock repair", "Tala marmat", "lock repair"),
            # The same words with another name, case or spacing
            ("Tala marmat", "Tala marmat", "lock repair", "tala  marmat", "fixing locks"),
            # Overlapping words, or one predicate
            ("I do steel lock repair", "lock repair", "lock repair", "steel lock repair", "lock repair"),
            # A different predicate but no stated difference
            ("I mend locks. My locks work is good.", "mend locks", "lock repair", "locks work", "lock repair"),
            # No local skill: exact ESCO label
            ("I weld steel frames", "weld steel frames", "frame welding", "weld steel frames", "frame welding"),
        ):
            pair = [skill(phrase, english), skill(other_phrase, other_english, negated=True)]
            for order in (pair, pair[::-1]):
                with self.subTest(text=text, first_negated=order[0].negated):
                    result = analyze(text, skills=order)
                    self.assertEqual(self.confirmable(result), [])
                    self.assertFalse([i for i in result["contextual_skills"] if i["assignment_eligible"]])
                    self.assertEqual(result["extracted_skills"], [item.model_dump() for item in order])
                    self.assertIn("contradictory_provider_claims", [i["reason"] for i in result["contextual_skills"]])

    def resolve(self, text, skills, concept, *, esco=False, lookups=None):
        """Run with E5 returning ``concept`` and the provider calling it equivalent.

        ``lookups`` maps a phrase to its own candidates, or to None if not retrieved.
        """
        provider = Mock(spec=["extract", "disambiguate_batch"])
        provider.extract.return_value = MultilingualExtraction(language="en", skills=skills)
        provider.disambiguate_batch.side_effect = lambda requests, context: CandidateSelectionBatch(selections=[
            {"request_key": r["request_key"], "selected_identifier": r["candidates"][0]["identifier"],
             "relation": "equivalent", "rationale": ""} for r in requests])
        found = SkillCandidates(**{"esco" if esco else "local": [concept]})
        # The choice is taken as right: test_equivalence.py covers which ones are.
        with patch("taxonomy.nlp_services.semantic_candidates.retrieve_skill_candidates") as retrieve, patch(
                "taxonomy.nlp_services.limit_equivalence", return_value="equivalent"):
            retrieve.side_effect = lambda phrases: ("used", [(lookups or {}).get(phrase, found) for phrase, _ in phrases])
            result = analyze_occupational_text(text, provider=provider)
        self.assertLessEqual(provider.extract.call_count + provider.disambiguate_batch.call_count, 2)
        self.retrieved = [[phrase for phrase, _ in call.args[0]] for call in retrieve.call_args_list]
        sent = [r["phrase"] for call in provider.disambiguate_batch.call_args_list for r in call.args[0]]
        return result, sent

    def both_orders(self, positive, denied):
        return [positive, denied], [denied, positive]

    def test_overlapping_evidence_is_contradictory_whatever_the_names(self):
        faucet = SkillTag.objects.create(subcategory=self.leaking.subcategory, name="Leaky Faucet Service")
        for text, positive, denied in (
            ("I repair leaking taps.", "repair leaking taps", "leaking taps"),
            ("I repair leaking taps.", "leaking taps", "repair leaking taps"),
            ("I repair leaking taps.", "repair leaking", "leaking taps"),
            ("I repair  leaking taps.", "repair leaking taps", "Leaking Taps"),
            # The provider did not copy the phrase literally
            ("I repair leaking taps.", "repair leaking taps", "repair of leaking taps"),
        ):
            for order in self.both_orders(skill(positive, "leaky faucet mending"), skill(denied, "leaking tap repair", negated=True)):
                with self.subTest(claims=[(claim.phrase, claim.negated) for claim in order]):
                    for concept, esco in ((faucet, False), (self.steel, True)):
                        result, sent = self.resolve(text, order, concept, esco=esco)
                        self.assertEqual((self.confirmable(result), sent), ([], []))
                        self.assertEqual(result["extracted_skills"], [item.model_dump() for item in order])

    def test_final_check_uses_the_resolved_skill(self):
        """Different words and names; only the resolved skill shows the conflict."""
        text = "I mend leaking taps. Work on leaking faucets is something else."
        positive = skill("mend leaking taps", "dripping tap care")
        for order in self.both_orders(positive, skill("Work on leaking faucets", "leaking tap repair", negated=True)):
            with self.subTest(claims=[(claim.phrase, claim.negated) for claim in order]):
                result, sent = self.resolve(text, order, self.leaking)
                self.assertEqual(self.confirmable(result), [])
                self.assertNotIn("Work on leaking faucets", sent)
        # Through an exact ESCO label of the denied entry
        text = "I join steel frames. Work on steel sections is something else."
        positive = skill("join steel frames", "metal joining")
        for order in self.both_orders(positive, skill("Work on steel sections", "frame welding", negated=True)):
            with self.subTest(claims=[(claim.phrase, claim.negated) for claim in order]):
                result, sent = self.resolve(text, order, self.steel, esco=True)
                self.assertEqual(self.confirmable(result), [])
                self.assertIn("join steel frames", result["unresolved_terms"])
                entry = next(i for i in result["contextual_skills"] if i["phrase"] == positive.phrase)
                self.assertEqual((entry["assignment_eligible"], entry["reason"]), (False, "contradictory_provider_claims"))
        # Through an approved local equivalent
        LocalSkillEscoMapping.objects.create(local_skill=self.general, esco_skill=self.steel, status="approved", match_method="test")
        for order in self.both_orders(positive, skill("Work on steel sections", "lock repair", negated=True)):
            with self.subTest(claims=[(claim.phrase, claim.negated) for claim in order]):
                self.assertEqual(self.confirmable(self.resolve(text, order, self.steel, esco=True)[0]), [])

    def test_the_text_scan_cannot_restore_a_denied_claim(self):
        for order in self.both_orders(skill("Tala marmat", "padlock care"), skill("Tala marmat garna gahro", "padlock service", negated=True)):
            with self.subTest(claims=[(claim.phrase, claim.negated) for claim in order]):
                result = analyze("Tala marmat garna gahro lagcha", language="ne-romanized", skills=order)
                self.assertEqual(self.confirmable(result), [])
        self.assertEqual(self.confirmable(analyze(
            "Tala marmat garna gahro lagcha", skills=[skill("Tala marmat garna gahro", "padlock service", negated=True)])), [])

    def test_separate_claims_survive_the_final_check(self):
        for text, positive, denied in (
            # An unrelated denial, in the same predicate or another one
            ("I mend leaking taps and locks", skill("mend leaking taps", "tap mending"), skill("locks", "lock repair", negated=True)),
            ("I mend leaking taps but I cannot weld steel frames", skill("mend leaking taps", "tap mending"),
             skill("weld steel frames", "frame welding")),
        ):
            lookups = {
                positive.phrase: SkillCandidates([self.leaking], [self.pastry]),
                denied.phrase: SkillCandidates([self.general], [self.steel]),
            }
            for order in self.both_orders(positive, denied):
                with self.subTest(claims=[(claim.phrase, claim.negated) for claim in order]):
                    self.assertEqual(self.confirmable(self.resolve(text, order, self.leaking, lookups=lookups)[0]), ["Leaking Tap Repair"])

    def test_a_claim_that_contains_the_denied_words_is_never_confirmed(self):
        """An exclusion makes the conflict uncertain, so it is reviewed, not denied."""
        frames = "I do everything except plumbing and weld frames."
        locks = "I repair all locks except steel locks"
        SkillTag.objects.create(subcategory=self.general.subcategory, name="Steel Lock Repair")
        for text, positive, denied, name in (
            (frames, skill(frames.rstrip("."), "frame welding"), skill("weld frames", "frame welding", negated=True), "weld steel frames"),
            # Even if the denied name is exactly another skill
            (frames, skill(frames.rstrip("."), "frame welding"), skill("weld frames", "decorate pastry", negated=True), "weld steel frames"),
            # A genuine exclusion
            (locks, skill("repair all locks except steel locks", "lock repair"), skill("steel locks", "steel lock repair", negated=True), "Lock Repair"),
        ):
            for order in self.both_orders(positive, denied):
                with self.subTest(denied=denied.normalized_english, first_negated=order[0].negated), patch(
                        "taxonomy.nlp_services.is_unsupported_specialization", return_value=False):
                    result = analyze(text, skills=order)
                    self.assert_review_only(result, name, "possible_contradiction")
                    # The evidence is kept as given, and the claim is not turned into a denial
                    self.assertEqual(result["extracted_skills"], [item.model_dump() for item in order])
                    self.assertEqual([i["phrase"] for i in result["negated_skills"]], [denied.phrase])

    def test_the_final_check_also_reviews_an_excluded_claim(self):
        """The same through E5, where only the resolved skill is confirmable."""
        text = "I do everything except plumbing and ice cakes."
        whole = text.rstrip(".")
        for order in self.both_orders(skill(whole, "cake icing"), skill("ice cakes", "icing of cakes", negated=True)):
            result, sent = self.resolve(text, order, self.pastry, esco=True, lookups={
                whole: SkillCandidates([], [self.pastry]), "ice cakes": SkillCandidates([self.general], [self.steel])})
            self.assert_review_only(result, "decorate pastry", "possible_contradiction")
            self.assertEqual(sent, [whole])

    def test_an_unrelated_exclusion_keeps_a_separate_claim(self):
        text = "I repair locks. I do all jobs except weld steel frames."
        for order in self.both_orders(skill("repair locks", "lock repair"), skill("weld steel frames", "frame welding", negated=True)):
            result, _ = self.resolve(text, order, self.general, lookups={
                "repair locks": SkillCandidates([self.general], [self.pastry]),
                "weld steel frames": SkillCandidates([self.leaking], [self.steel])})
            self.assertEqual(self.confirmable(result), ["Lock Repair"])

    def test_one_contradicted_claim_does_not_remove_a_skill_another_claim_supports(self):
        text = "I repair locks. I do lock work."
        order = [skill("repair locks", "lock repair"), skill("do lock work", "lock service"),
                 skill("lock work", "lock servicing", negated=True)]
        for skills in (order, order[::-1]):
            unrelated = SkillCandidates(local=[self.leaking], esco=[self.steel])
            other = SkillCandidates(local=[self.general], esco=[self.pastry])
            result, _ = self.resolve(text, skills, self.general, lookups={
                "lock work": unrelated, "repair locks": other, "do lock work": other})
            self.assertEqual([i["input_phrase"] for i in result["local_skill_suggestions"]], ["repair locks"])

    def test_an_unrelated_denial_keeps_an_exact_match_in_both_orders(self):
        positive, denied = skill("repair locks", "lock repair"), skill("weld steel frames", "frame welding")
        for order in self.both_orders(positive, denied):
            with self.subTest(first=order[0].phrase):
                result, _ = self.resolve("I repair locks but I am unable to weld steel frames", order, self.general, lookups={
                    "repair locks": SkillCandidates([self.general], [self.pastry]),
                    "weld steel frames": SkillCandidates([self.leaking], [self.steel])})
                self.assertEqual(self.confirmable(result), ["Lock Repair"])

    def test_a_stated_material_does_not_settle_a_denial_of_the_same_skill(self):
        for denied in ("repair steel locks", "repair locks at a steel factory", "repair locks for steel workers"):
            for order in self.both_orders(skill("mend locks", "lock repair"), skill(denied, "lock repair", negated=True)):
                with self.subTest(denied=denied, first=order[0].phrase):
                    result = analyze(f"I mend locks. I do not {denied}.", skills=order)
                    self.assertEqual(self.confirmable(result), [])
                    self.assertEqual([i["name"] for i in result["local_skill_review_suggestions"] if "review_reason" in i], ["Lock Repair"])
                    self.assertEqual([i["phrase"] for i in result["negated_skills"]], [denied])

    def test_an_incidental_material_does_not_bypass_the_check(self):
        self.mend()
        for detail in ("at a steel factory", "for steel workers", "in a Nepali restaurant", "with wooden handles"):
            text = f"I mend taps. I do not service faucets {detail}."
            for phrase in (f"service faucets {detail}", "service faucets"):
                for order in self.both_orders(skill("mend taps", "tap mending"), skill(phrase, "faucet servicing", negated=True)):
                    for found, reason, check in (
                        (SkillCandidates([self.tap], [self.pastry]), "possible_contradiction", "complete"),
                        (None, "contradiction_not_checked", "incomplete"),
                    ):
                        with self.subTest(detail=detail, phrase=phrase, first=order[0].phrase, reason=reason):
                            result, sent = self.resolve(text, order, self.tap, lookups={
                                "mend taps": SkillCandidates([self.tap], [self.steel]), phrase: found})
                            self.assert_review_only(result, "Tap Overhaul", reason, check)
                            self.assertEqual(sent, ["mend taps"])

    def label(self, concept, label):
        EscoSkillLabel.objects.create(skill=concept, language="en", kind="alternative", label=label, normalized_label=label)

    def test_only_a_unique_esco_label_settles_a_denial(self):
        self.mend()
        order = [skill("mend taps", "tap mending"), skill("service faucets", "faucet servicing", negated=True)]
        lookups = {"mend taps": SkillCandidates([], [self.pastry]), "service faucets": None}
        self.label(self.steel, "faucet servicing")
        for skills in (order, order[::-1]):
            result, _ = self.resolve(self.MEND, skills, self.pastry, esco=True, lookups=lookups)
            self.assertEqual((self.confirmable(result), result["contradiction_check"]), (["decorate pastry"], "not_needed"))
        self.label(self.faucets, "faucet servicing")
        for skills in (order, order[::-1]):
            # Neither concept is chosen, so the denial must be looked up
            result, _ = self.resolve(self.MEND, skills, self.pastry, esco=True, lookups=lookups)
            self.assert_review_only(result, "decorate pastry", "contradiction_not_checked", "incomplete")
            self.assertIn(["service faucets"], self.retrieved)
            # Either of them is a possible match for the denial
            result, _ = self.resolve(self.MEND, skills, self.faucets, esco=True, lookups={"service faucets": None})
            self.assert_review_only(result, "replace faucets", "possible_contradiction")

    def test_a_duplicate_label_beyond_the_search_limit_is_found(self):
        self.mend()
        for number in range(6):
            EscoSkill.objects.create(
                release=self.steel.release, concept_uri=f"http://example.test/skill/a{number}",
                preferred_label=f"a{number} faucet servicing", skill_type="skill/competence", status="released")
        for concept in (self.steel, self.faucets):
            self.label(concept, "faucet servicing")
        for skills in self.both_orders(skill("mend taps", "tap mending"), skill("service faucets", "faucet servicing", negated=True)):
            result, _ = self.resolve(self.MEND, skills, self.faucets, esco=True, lookups={"service faucets": None})
            self.assert_review_only(result, "replace faucets", "possible_contradiction")

    def concept(self, label, key, release=None):
        return EscoSkill.objects.create(
            release=release or self.steel.release, concept_uri=f"http://example.test/skill/{key}", preferred_label=label,
            skill_type="skill/competence", status="released")

    def settled_by(self, name="faucet servicing"):
        """The check for a denied ``name`` that was not retrieved, in both orders."""
        self.mend()
        checks = set()
        for order in self.both_orders(skill("mend taps", "tap mending"), skill("service faucets", name, negated=True)):
            result, _ = self.resolve(self.MEND, order, self.pastry, esco=True, lookups={
                "mend taps": SkillCandidates([], [self.pastry]), "service faucets": None})
            checks.add((*self.confirmable(result), result["contradiction_check"]))
        self.assertEqual(len(checks), 1)
        return checks.pop()

    def test_punctuation_variants_of_one_label_are_ambiguous(self):
        settled, open_ = ("decorate pastry", "not_needed"), ("incomplete",)
        self.concept("Faucet-Servicing", "one")
        for name in ("faucet servicing", "faucet-servicing", "Faucet  servicing."):
            with self.subTest(name=name):
                self.assertEqual(self.settled_by(name), settled)
        for variant in ("faucet servicing", "faucet/servicing", "(faucet) servicing"):
            other = self.concept(variant, "two")
            for name in ("faucet servicing", "faucet-servicing"):
                with self.subTest(variant=variant, name=name):
                    self.assertEqual(self.settled_by(name), open_)
            other.delete()
        # Longer labels with the same words are other names
        self.concept("faucet servicing tools", "three")
        self.concept("servicing faucet", "four")
        self.assertEqual(self.settled_by(), settled)
        # A preferred label against an alternative one
        self.label(self.steel, "faucet servicing")
        self.assertEqual(self.settled_by(), open_)

    def test_uniqueness_is_by_concept_within_the_latest_release(self):
        old = EscoDatasetRelease.objects.create(version="0-old", source_name="test")
        self.concept("faucet servicing", "one")
        self.concept("faucet servicing", "one", old)
        self.concept("faucet-servicing", "retired", old)
        self.assertEqual(self.settled_by(), ("decorate pastry", "not_needed"))
        self.concept("faucet-servicing", "two")
        self.assertEqual(self.settled_by(), ("incomplete",))

    def test_one_concept_in_two_releases_is_the_same_skill(self):
        old = EscoDatasetRelease.objects.create(version="0-old", source_name="test")
        earlier = self.concept("overhaul of taps", "one", old)
        self.concept("faucet servicing", "one")
        for order in self.mend():
            result, _ = self.resolve(self.MEND, order, earlier, esco=True)
            self.assertEqual(self.confirmable(result), [])

    def test_a_positive_claim_is_not_given_one_of_several_exact_concepts(self):
        self.concept("tap mending", "one")
        text, claim = "I mend taps", skill("mend taps", "tap mending")
        self.assertEqual(self.confirmable(analyze(text, skills=[claim])), ["tap mending"])
        self.concept("tap-mending", "two")
        self.assertEqual(self.confirmable(analyze(text, skills=[claim])), [])

    def choose_first(self, text, claim, found=None):
        """Analyze with the provider calling the first candidate equivalent; E5 is off unless ``found``."""
        provider = Mock(spec=["extract", "disambiguate_batch"])
        provider.extract.return_value = MultilingualExtraction(language="en", skills=[claim])
        provider.disambiguate_batch.side_effect = lambda requests, context: CandidateSelectionBatch(selections=[
            {"request_key": r["request_key"], "selected_identifier": r["candidates"][0]["identifier"],
             "relation": "equivalent", "rationale": ""} for r in requests])
        with patch("taxonomy.nlp_services.semantic_candidates.retrieve_skill_candidates",
                   side_effect=lambda phrases: ("used" if found else "disabled", [found for _ in phrases])):
            result = analyze_occupational_text(text, provider=provider)
        shown = [r["candidates"] for call in provider.disambiguate_batch.call_args_list for r in call.args[0]]
        return result, shown

    def test_a_concept_of_an_older_release_is_not_offered(self):
        old = EscoDatasetRelease.objects.create(version="0-old", source_name="test")
        self.concept("tap mending", "old-only", old)
        self.concept("tap mending tools", "old-tools", old)
        result, shown = self.choose_first("I mend taps", skill("mend taps", "tap mending"))
        self.assertEqual((result["esco_skill_suggestions"], shown), ([], []))
        self.assertIn("mend taps", result["unresolved_terms"])
        self.concept("tap mending", "current")
        self.assertEqual(self.confirmable(self.choose_first("I mend taps", skill("mend taps", "tap mending"))[0]), ["tap mending"])

    def test_exact_and_lexical_candidates_share_one_bound(self):
        """Past the bound, a choice among same-named concepts cannot be confirmed."""
        variants = ("frame mending", "frame-mending", "frame/mending", "frame.mending", "(frame) mending", "frame: mending")
        claim = skill("mend frames", "frame mending")
        for number, label in enumerate(variants):
            concept = self.concept(label, f"frame-{number}")
            count = number + 1
            with self.subTest(count=count):
                result, shown = self.choose_first("I mend frames", claim)
                self.assertEqual([len(candidates) for candidates in shown], [] if count == 1 else [min(count, 5)])
                self.assertEqual(self.confirmable(result), ["frame mending"] if count <= 5 else [])
        self.assertEqual([i["relation"] for i in result["esco_skill_suggestions"]], ["related"])
        self.assertIn("mend frames", result["unresolved_terms"])
        # The same if E5 adds other candidates to the list
        result, shown = self.choose_first("I mend frames", claim, SkillCandidates([], [concept, self.pastry]))
        self.assertEqual((self.confirmable(result), len(shown[0])), ([], 5))

    def test_preferred_labels_are_read_once_until_they_change(self):
        names = [f"faucet servicing {number}" for number in range(12)]
        found = {"decorate pastry": [self.pastry]}
        for queries in (5, 4, 4):  # The first call also reads the labels
            with self.assertNumQueries(queries):
                self.assertEqual(esco_services.exact_esco_concepts([*names, "decorate-pastry"]), found)
        with self.assertNumQueries(0):
            self.assertEqual(esco_services.exact_esco_concepts(["", " - "]), {})
        # An import that renames a skill keeps the counts and updates the release
        EscoSkill.objects.filter(pk=self.pastry.pk).update(preferred_label="ice-pastry")
        self.pastry.release.save()
        self.assertEqual(esco_services.exact_esco_concepts(["ice pastry", "decorate pastry"]), {"ice pastry": [self.pastry]})

    def test_only_a_unique_local_name_settles_a_denial(self):
        self.mend()
        lookups = {"mend taps": SkillCandidates([self.tap], [self.steel]), "service faucets": None}
        order = [skill("mend taps", "tap mending"), skill("service faucets", "faucet servicing", negated=True)]
        SkillAlias.objects.create(skill=self.general, phrase="faucet servicing", language="EN")
        for skills in (order, order[::-1]):
            result, _ = self.resolve(self.MEND, skills, self.tap, lookups=lookups)
            self.assertEqual((self.confirmable(result), result["contradiction_check"]), (["Tap Overhaul"], "not_needed"))
        # Now also the name of another skill
        SkillTag.objects.create(subcategory=self.leaking.subcategory, name="Faucet Servicing")
        for skills in (order, order[::-1]):
            result, _ = self.resolve(self.MEND, skills, self.tap, lookups=lookups)
            self.assert_review_only(result, "Tap Overhaul", "contradiction_not_checked", "incomplete")

    MEND = "I mend taps. I do not service faucets."

    def mend(self, *, negated=True):
        self.tap, _ = SkillTag.objects.get_or_create(subcategory=self.general.subcategory, name="Tap Overhaul")
        return self.both_orders(skill("mend taps", "tap mending"), skill("service faucets", "faucet servicing", negated=negated))

    def assert_review_only(self, result, name, reason, check="complete"):
        self.assertEqual(self.confirmable(result), [])
        review = [i for i in (*result["local_skill_review_suggestions"], *result["esco_skill_suggestions"])
                  if i.get("name", i.get("preferred_label")) == name]
        self.assertEqual([(i["review_reason"], i["confirmation_eligible"], i["mapping_status"]) for i in review],
                         [(reason, False, "non_equivalent_review_only")])
        self.assertEqual(result["contradiction_check"], check)
        self.assertIn(review[0]["input_phrase"], result["unresolved_terms"])

    def test_a_plausible_semantic_contradiction_is_review_only(self):
        for negated in (True, False):  # Marked by the provider, or found in the text only
            for order in self.mend(negated=negated):
                for own, other, concept, esco in (
                    # The offered skill is a candidate for the denied claim
                    (([self.tap], [self.steel]), ([self.general, self.tap], [self.pastry]), self.tap, False),
                    (([], [self.faucets]), ([self.general], [self.pastry, self.faucets]), self.faucets, True),
                    # Only an ESCO candidate is shared, as with the real index
                    (([self.tap], [self.steel, self.faucets]), ([self.general], [self.faucets]), self.tap, False),
                ):
                    with self.subTest(first=order[0].phrase, negated=negated, concept=str(concept), other=other):
                        result, sent = self.resolve(self.MEND, order, concept, esco=esco, lookups={
                            "mend taps": SkillCandidates(*own), "service faucets": SkillCandidates(*other)})
                        self.assert_review_only(
                            result, concept.preferred_label if esco else concept.name, "possible_contradiction")
                        self.assertEqual(sent, ["mend taps"])
                        entry = next(i for i in result["contextual_skills"] if i["phrase"] == "mend taps")
                        # Not proven, so the claim is not turned into a denial.
                        self.assertEqual((entry["assertion_type"], entry["assignment_eligible"]), ("positive_worker_ability", False))
                        self.assertEqual([i["phrase"] for i in result["negated_skills"]], ["service faucets"])
                        self.assertEqual(result["extracted_skills"], [item.model_dump() for item in order])

    def test_exact_names_and_the_text_scan_are_checked_too(self):
        lookups = {"service bolts": SkillCandidates([self.general], [self.steel])}
        text, denied = "I do lock repair. I do not service bolts.", skill("service bolts", "bolt servicing", negated=True)
        for skills in ([skill("lock repair", "lock repair"), denied], [denied, skill("lock repair", "lock repair")], [denied]):
            with self.subTest(count=len(skills), first=skills[0].phrase):
                self.assert_review_only(
                    self.resolve(text, skills, self.general, lookups=lookups)[0], "Lock Repair", "possible_contradiction")

    def test_an_unrelated_denial_leaves_the_suggestion_confirmable(self):
        for order in self.mend():
            for concept, esco in ((self.tap, False), (self.faucets, True)):
                with self.subTest(first=order[0].phrase, esco=esco):
                    result, sent = self.resolve(self.MEND, order, concept, esco=esco, lookups={
                        "mend taps": SkillCandidates([] if esco else [self.tap], [self.faucets]),
                        "service faucets": SkillCandidates([self.general], [self.pastry])})
                    self.assertEqual(self.confirmable(result), ["replace faucets" if esco else "Tap Overhaul"])
                    self.assertEqual((result["contradiction_check"], sent), ("complete", ["mend taps"]))

    def test_a_settled_denial_needs_no_lookup(self):
        self.mend()
        for text, denied in (
            # The denied name is another skill of the same taxonomy
            ("I mend taps. I do not repair locks.", skill("repair locks", "lock repair")),
        ):
            for order in self.both_orders(skill("mend taps", "tap mending"), denied):
                with self.subTest(text=text, first=order[0].phrase):
                    result, _ = self.resolve(text, order, self.tap, lookups={denied.phrase: None})
                    self.assertEqual(self.confirmable(result), ["Tap Overhaul"])
                    self.assertEqual((result["contradiction_check"], self.retrieved), ("not_needed", [["mend taps"]]))

    def test_a_fuzzy_match_does_not_settle_a_denial(self):
        match = SkillMatchResult(self.general, "fuzzy", 90.0, "faucet servicing")
        with patch("taxonomy.nlp_services.normalize_skill_phrase", side_effect=lambda name, **_: (
                match if name == "faucet servicing" else SkillMatchResult(None, "unmatched", 0.0, name))):
            for order in self.mend():
                result, _ = self.resolve(self.MEND, order, self.tap, lookups={
                    "service faucets": SkillCandidates([self.tap], [self.pastry])})
                self.assert_review_only(result, "Tap Overhaul", "possible_contradiction")

    def test_an_unchecked_denial_is_review_only(self):
        for order in self.mend():
            for case, own, other in (
                ("not retrieved", ([self.tap], [self.steel]), None),
                ("no local index", ([self.tap], [self.steel]), ([], [self.pastry])),
                ("no ESCO index", ([self.tap], []), ([self.general], [])),
            ):
                with self.subTest(case=case, first=order[0].phrase):
                    result, _ = self.resolve(self.MEND, order, self.tap, lookups={
                        "mend taps": SkillCandidates(*own), "service faucets": other and SkillCandidates(*other)})
                    self.assert_review_only(result, "Tap Overhaul", "contradiction_not_checked", "incomplete")

    def test_real_retrieval_failures_are_reported(self):
        """Through the real retrieval service: feature off, stale index and missing model."""
        from taxonomy.embeddings.errors import EmbeddingModelUnavailableError, IndexStaleError

        text = "I do lock repair. I do not service faucets."
        skills = [skill("lock repair", "lock repair"), skill("service faucets", "faucet servicing", negated=True)]
        for error in (None, IndexStaleError("stale"), EmbeddingModelUnavailableError("missing")):
            for order in (skills, skills[::-1]):
                with self.subTest(error=error), patch(
                    "taxonomy.semantic_candidates.is_enabled", return_value=error is not None,
                ), patch("taxonomy.semantic_candidates._retrieve", side_effect=error):
                    self.assert_review_only(analyze(text, skills=order), "Lock Repair", "contradiction_not_checked", "incomplete")
        self.assertEqual(analyze(text, skills=skills[:1])["contradiction_check"], "not_needed")

    def test_an_exhausted_budget_is_reported(self):
        """Only the first eight denied claims can be looked up; the ninth stays open."""
        names = "alpha bravo charlie delta echo foxtrot golf hotel india".split()
        unrelated = SkillCandidates([self.leaking], [self.pastry])
        own = SkillCandidates([self.general], [self.steel])
        for count, expected, check in ((8, ["Lock Repair"], "complete"), (9, [], "incomplete")):
            text = "I do lock repair. " + " ".join(f"I do not service {name}." for name in names[:count])
            skills = [skill(f"service {name}", f"{name} servicing", negated=True) for name in names[:count]]
            with self.subTest(count=count), patch("taxonomy.semantic_candidates.is_enabled", return_value=True), patch(
                "taxonomy.semantic_candidates._retrieve",
                side_effect=lambda phrases: [own if phrase == "lock repair" else unrelated for phrase, _ in phrases],
            ) as retrieve:
                result = analyze(text, skills=[skill("lock repair", "lock repair"), *skills])
                self.assertEqual((self.confirmable(result), result["contradiction_check"]), (expected, check))
                self.assertLessEqual(max(len(call.args[0]) for call in retrieve.call_args_list), 8)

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
