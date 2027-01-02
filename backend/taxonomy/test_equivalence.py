"""Which "equivalent" answers survive. The provider is a mock that always says "equivalent".

This shows what the checks guarantee whatever the provider answers. It does not show
how a real model reacts to the definitions or to the prompt; that needs a live test.
"""

import json
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase

from taxonomy.contextual_validation import classify_skill, is_unsupported_specialization, leaves_out_detail
from taxonomy.equivalence import content_words, limit_equivalence, limit_occupation_equivalence
from taxonomy.models import (
    Category, EscoDatasetRelease, EscoISCOGroup, EscoOccupation, EscoOccupationLabel, EscoSkill, EscoSkillLabel, SkillAlias,
    SkillTag, Subcategory,
)
from taxonomy.nlp_schemas import CandidateSelectionBatch, ExtractedOccupation, ExtractedSkill, MultilingualExtraction
from taxonomy.nlp_services import (
    MAX_ALL_DEFINITION_CHARS, MAX_DEFINITION_CHARS, MAX_DISAMBIGUATION_CHARS, _add_definitions, analyze_occupational_text,
)
from taxonomy.semantic_candidates import SkillCandidates
from taxonomy.services import SkillMatchResult

# Labels and texts of ESCO 1.2.1
FAUCETS = ("replace faucets", ("fit taps", "replacing taps", "tap removal"), (
    "Remove taps using the appropriate tool, such as a tap wrench, a monkey wrench or a ratcheting wrench. "
    "Perform the same operations to replace the tap with a repaired or new one."))
FORTUNE = ("fortune-telling techniques", ("fortune telling techniques", "fortune-telling methods"), (
    "The methods or objects that are used by fortune tellers to interpret and predict the future, such as card reading, "
    "palm reading or tea-leaves reading."))
AU_PAIR = "Au pairs live and work for a host family in another country and are usually in charge of the family's children."


class LimitTests(SimpleTestCase):
    def test_equivalents_are_kept(self):
        for source, label, others in (
            ("Nepali food cooking", "Nepali Cuisine Cooking", ("nepali khana pakaune", "traditional nepali cooking")),
            ("pest control in homes", "Rodent Control", ("musa niyantran", "rat control")),
            ("sewing loose buttons onto shirts", "Button Fixing", ("button lagaune", "button stitching")),
            ("fit water pipes", "Pipe Fitting", ()), ("washing dishes", "wash the dishes", ()),
            ("mending leaky pipes", "Leaking Pipe Repair", ()), ("clothes washing", "Laundry Cleaning", ()),
            ("installing doors", "Door Fitting", ()), ("wooden chair making", "Carpentry", ("wood furniture making",)),
            ("tap replacement", *FAUCETS[:2]),
        ):
            with self.subTest(source=source, label=label):
                self.assertEqual(limit_equivalence(source, label, others), "equivalent")

    def test_a_dropped_detail_is_not_equivalent(self):
        for source, label, others, expected in (
            ("silk sari ironing", "Ironing", ("clothes pressing", "istri garne"), "broader"),
            ("marble floor polishing", "Floor Polishing", (), "broader"),
            ("Thai food cooking", "Food Cooking", (), "broader"),
            ("leaking roof repair", "Building Maintenance", (), "related"),
            ("wooden door painting", "Wall Painting", (), "related"),
        ):
            with self.subTest(source=source):
                self.assertEqual(limit_equivalence(source, label, others), expected)

    def test_another_task_on_the_same_object_is_related(self):
        for source, label in (
            ("tap repair", "replace faucets"), ("window cleaning", "Window Installation"), ("car selling", "Car Maintenance"),
            ("phone repair", "Phone Sales"), ("door removal", "Door Fitting"),
        ):
            with self.subTest(source=source):
                self.assertEqual(limit_equivalence(source, label), "related")
        self.assertEqual(limit_equivalence("leaking tap repair", *FAUCETS), "related")

    def test_a_field_of_knowledge_is_not_one_of_its_tasks(self):
        for source, expected in (
            ("palm reading", "broader"), ("card reading", "broader"),  # Examples in the definition
            ("hand reading fortune telling", "related"), ("predicting the future", "related"),
            ("fortune telling", "equivalent"),  # The same name
        ):
            with self.subTest(source=source):
                self.assertEqual(limit_equivalence(source, *FORTUNE, is_knowledge=True), expected)

    def test_occupations_need_their_preferred_label(self):
        for source, label, expected in (
            ("child caretaker", "au pair", "related"), ("plumber", "pipe welder", "related"),
            ("tailor", "tailor", "equivalent"), ("Shop assistants", "shop assistant", "equivalent"), ("", "tailor", "related"),
        ):
            with self.subTest(source=source):
                self.assertEqual(limit_occupation_equivalence(source, label), expected)

    def test_word_forms(self):
        self.assertEqual(content_words("Washing the dishes"), content_words("wash dish"))
        self.assertEqual(content_words("fitting taps"), content_words("fit tap"))
        self.assertEqual(content_words("job of the work"), frozenset())


class PipelineCase:
    @classmethod
    def setUpTestData(cls):
        area = Subcategory.objects.create(category=Category.objects.create(name="Domestic"), name="Household")
        cls.ironing, cls.nepali = (SkillTag.objects.create(subcategory=area, name=n) for n in ("Ironing", "Nepali Cuisine Cooking"))
        SkillAlias.objects.create(skill=cls.nepali, phrase="traditional nepali cooking", language="EN")
        cls.release = EscoDatasetRelease.objects.create(version="test", source_name="test")
        cls.fortune, cls.faucets = (cls.skill(*entry) for entry in ((*FORTUNE, "knowledge"), (*FAUCETS, "skill/competence")))
        group = EscoISCOGroup.objects.create(release=cls.release, concept_uri="http://example.test/isco", code="5311", preferred_label="Care")
        for number, (label, others, description) in enumerate((
            ("au pair", ("child caretaker",), AU_PAIR), ("tailor", (), "Tailors make clothes."), ("dressmaker", ("tailor",), "Dressmakers sew."),
        )):
            occupation = EscoOccupation.objects.create(
                release=cls.release, isco_group=group, concept_uri=f"http://example.test/occupation/{number}", preferred_label=label,
                status="released", description=description, code=f"5311.{number}")
            for other in others:
                EscoOccupationLabel.objects.create(occupation=occupation, kind="alternative", label=other, normalized_label=other)

    @classmethod
    def skill(cls, label, others, description, kind):
        concept = EscoSkill.objects.create(
            release=cls.release, concept_uri=f"http://example.test/skill/{label.replace(' ', '-')}", preferred_label=label,
            skill_type=kind, status="released", description=description)
        for other in others:
            EscoSkillLabel.objects.create(skill=concept, kind="alternative", label=other, normalized_label=other.replace("-", " "))
        return concept

    def analyze(self, text, choose=None, found=None, **fields):
        """``choose`` is the label that the provider always calls equivalent."""
        self.provider = Mock(spec=["extract", "disambiguate_batch"])
        self.provider.extract.return_value = MultilingualExtraction(language="en", **fields)

        def answer(requests, context):
            self.requests = requests
            return CandidateSelectionBatch(selections=[
                {"request_key": r["request_key"], "relation": "equivalent", "rationale": "", "selected_identifier": next(
                    (c["identifier"] for c in r["candidates"] if c["label"] == choose), None)} for r in requests])

        self.provider.disambiguate_batch.side_effect = answer
        with patch("taxonomy.nlp_services.semantic_candidates.retrieve_skill_candidates",
                   side_effect=lambda phrases: ("used" if found else "disabled", [found for _ in phrases])):
            return analyze_occupational_text(text, provider=self.provider)

    def claim(self, phrase, english):
        return ExtractedSkill(phrase=phrase, normalized_english=english, requirement="claimed", evidence="explicit")

    def confirmable(self, result):
        return [i["name"] for i in result["local_skill_suggestions"]] + [
            i["preferred_label"] for i in result["esco_skill_suggestions"] if i["confirmation_eligible"]]


class PipelineTests(PipelineCase, TestCase):
    def test_the_reported_skills_are_review_only(self):
        for text, phrase, english, concept, relation in (
            ("Ma silk sari iron garchu", "silk sari iron garchu", "silk sari ironing", self.ironing, "broader"),
            ("म हात हेरेर भविष्य बताउँछु", "हात हेरेर भविष्य बताउँछु", "palm reading", self.fortune, "broader"),
            ("म हात हेरेर भविष्य बताउँछु", "हात हेरेर भविष्य बताउँछु", "hand reading fortune telling", self.fortune, "related"),
            ("I repair leaking taps", "repair leaking taps", "leaking tap repair", self.faucets, "related"),
        ):
            local = isinstance(concept, SkillTag)
            with self.subTest(english=english):
                result = self.analyze(text, choose=concept.name if local else concept.preferred_label,
                                      found=SkillCandidates([concept] if local else [], [] if local else [concept]),
                                      skills=[self.claim(phrase, english)])
                self.assertEqual(self.confirmable(result), [])
                review = result["local_skill_review_suggestions" if local else "esco_skill_suggestions"]
                self.assertEqual([(i["relation"], i["mapping_status"]) for i in review], [(relation, "non_equivalent_review_only")])
                self.assertIn(phrase, result["unresolved_terms"])

    def test_a_legitimate_equivalent_stays_confirmable(self):
        result = self.analyze("I cook Nepali food", choose="Nepali Cuisine Cooking", found=SkillCandidates([self.nepali, self.ironing]),
                              skills=[self.claim("cook Nepali food", "Nepali food cooking")])
        self.assertEqual(self.confirmable(result), ["Nepali Cuisine Cooking"])

    def test_the_check_also_covers_lexical_candidates_without_e5(self):
        self.skill("cloth dyeing tools", (), "Tools.", "knowledge")
        self.skill("vintage cloth dyeing", (), "Dyeing cloth.", "skill/competence")
        result = self.analyze("I do cloth dyeing", choose="cloth dyeing tools", skills=[self.claim("cloth dyeing", "cloth dyeing")])
        self.assertEqual(self.confirmable(result), [])
        self.assertEqual([i["relation"] for i in result["esco_skill_suggestions"]], ["related"])

    def occupation(self, text, phrase, english, choose=None):
        result = self.analyze(text, choose=choose, occupations=[ExtractedOccupation(phrase=phrase, normalized_english=english, explicit=True)])
        concept = result["occupation_suggestions"][0]["concept"]
        return concept["preferred_label"], concept["relation"], concept["confirmation_eligible"]

    def test_an_alternative_occupation_label_is_not_equivalence(self):
        # The only exact label, so the provider is not asked
        self.assertEqual(self.occupation("I am a child caretaker", "child caretaker", "child caretaker"), ("au pair", "related", False))
        self.provider.disambiguate_batch.assert_not_called()
        # Several exact labels, chosen by the provider
        self.assertEqual(self.occupation("Ma darji ho", "darji", "tailor", "dressmaker"), ("dressmaker", "related", False))
        self.assertEqual(self.occupation("Ma darji ho", "darji", "tailor", "tailor"), ("tailor", "equivalent", True))

    def test_definitions_reach_the_provider_in_the_same_call(self):
        self.analyze("I repair leaking taps. I am a tailor", choose="replace faucets", found=SkillCandidates([self.ironing], [self.faucets]),
                     skills=[self.claim("repair leaking taps", "leaking tap repair")],
                     occupations=[ExtractedOccupation(phrase="tailor", normalized_english="tailor", explicit=True)])
        self.assertEqual((self.provider.extract.call_count, self.provider.disambiguate_batch.call_count), (1, 1))
        shown = {c["label"]: c.get("definition") for r in self.requests for c in r["candidates"]}
        self.assertTrue(shown["replace faucets"].startswith("Remove taps using the appropriate tool"))
        self.assertEqual((shown["tailor"], shown["Ironing"]), ("Tailors make clothes.", None))

    def test_definitions_stay_within_their_budget(self):
        concepts = {str(n): EscoSkill(preferred_label=f"skill {n}", description=f"विवरण {n} " * 60) for n in range(40)}

        def requests(padding):
            return [{"request_key": key, "phrase": padding, "candidates": [
                {"identifier": n, "label": concepts[n].preferred_label} for n in concepts]} for key in ("a", "b")]

        details = {key: {"allowed": concepts} for key in ("a", "b")}
        plain = len(json.dumps(requests(""), ensure_ascii=False))
        for padding in ("", "x" * ((MAX_DISAMBIGUATION_CHARS - plain) // 2 - 200), "x" * MAX_DISAMBIGUATION_CHARS):
            shown = requests(padding)
            before = len(json.dumps(shown, ensure_ascii=False))
            _add_definitions(shown, details)
            size = len(json.dumps(shown, ensure_ascii=False))
            definitions = [[c.get("definition") for c in r["candidates"]] for r in shown]
            self.assertLessEqual(size - before, MAX_ALL_DEFINITION_CHARS)
            self.assertLessEqual(size, max(before, MAX_DISAMBIGUATION_CHARS))
            self.assertLessEqual(max((len(d) for row in definitions for d in row if d), default=0), MAX_DEFINITION_CHARS)
            if not padding:
                self.assertTrue(definitions[0][0] and definitions[1][0])  # Shared between the requests


class LiveEvaluationTests(SimpleTestCase):
    """The rules behind three code errors in the live evaluation of 2026-12-25."""

    def test_a_name_in_the_text_with_an_added_detail_is_not_that_skill(self):
        for text, expected in (
            ("I do silk ironing", True), ("म silk ironing गर्छु", True), ("Ma silk sari ironing garchu", True),
            ("I do ironing silk", True), ("I do ironing", False), ("I do silk ironing. I do ironing", False),
            ("I sell silk and do ironing", False), ("म silk बेच्छु र ironing गर्छु", False), ("Silk sales. Ironing", False), ("I do ironing in a silk factory", False),
            ("Ma steel factory ma ironing garchu", False), ("I do silk weaving, ironing and cooking", False),
        ):
            with self.subTest(text=text):
                self.assertIs(leaves_out_detail(text, "ironing", "Ironing clothes pressing"), expected)
        for text, phrase, described in (("I do house wiring", "wiring", "House Wiring"), ("Ma ghar ko AC service garchu", "AC service", "AC Servicing"),
                                        ("I cook for Nepali guests, tea making too", "tea making", "Tea Preparation")):
            self.assertFalse(leaves_out_detail(text, phrase, described))

    def eligible(self, text, phrase, english, requirement):
        item = ExtractedSkill(phrase=phrase, normalized_english=english, requirement=requirement, evidence="explicit")
        result = classify_skill(text, item, context="job")
        return result["assertion_type"], result["assignment_eligible"]

    def test_an_exclusion_with_its_own_subject_leaves_a_finished_requirement_alone(self):
        for ending in ("and cooking is not part of the job", "cooking is not needed", "and pet care isn't included",
                       "and heavy lifting will not be expected"):
            text = f"Bed making is required, carpet cleaning is preferred, {ending}."
            other = ending.removeprefix("and ").split(" is")[0].split(" will")[0]
            with self.subTest(ending=ending):
                self.assertEqual(self.eligible(text, "Bed making", "bed making", "required"), ("required_job_skill", True))
                self.assertEqual(self.eligible(text, "carpet cleaning", "carpet cleaning", "preferred"), ("preferred_job_skill", True))
                self.assertEqual(self.eligible(text, other, other, "unspecified"), ("excluded_job_requirement", False))

    def test_an_exclusion_that_may_concern_the_skill_still_blocks_it(self):
        for text in (
            "Carpet cleaning is not required, and cooking is not part of the job.", "Carpet cleaning and cooking are not required.",
            "Carpet cleaning, cooking is not needed.", "Carpet cleaning is preferred, and it is not part of the job.",
            "Carpet cleaning is preferred, and is not part of the job.", "No carpet cleaning is required, and cooking is not needed.",
            "Must not do carpet cleaning, bed making preferred, and cooking is not needed.",
        ):
            with self.subTest(text=text):
                phrase = "arpet cleaning"
                self.assertEqual(self.eligible(text, phrase, "carpet cleaning", "preferred"), ("excluded_job_requirement", False))

    def test_a_place_in_the_english_name_needs_only_the_same_place(self):
        for text, phrase, english, expected in (
            ("I get rid of rats in homes", "get rid of rats in homes", "rodent extermination in homes", False),
            ("I fit pipes at a steel factory", "fit pipes at a steel factory", "pipe fitting at a steel factory", False),
            ("I get rid of rats", "get rid of rats", "rodent extermination in homes", True),  # Not stated
            ("I get rid of rats, not in homes", "get rid of rats", "rodent extermination in homes", True),
            ("I do wiring in a house", "wiring in a house", "house wiring", True),  # A speciality
            ("I weld frames in a steel factory", "weld frames", "steel frame welding", True),
        ):
            with self.subTest(text=text, english=english):
                self.assertIs(is_unsupported_specialization(text, phrase, english), expected)


class LivePipelineTests(PipelineCase, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        area = cls.ironing.subcategory
        cls.rodent, cls.carpet, cls.blouse = (
            SkillTag.objects.create(subcategory=area, name=n) for n in ("Rodent Control", "Carpet Cleaning", "Blouse Stitching"))

    def test_silk_ironing_is_not_confirmable_as_ironing(self):
        text = "म silk ironing गर्छु"
        claim = self.claim("silk ironing गर्छु", "silk ironing")
        for skills in ([claim], []):  # With and without a claim of the provider
            result = self.analyze(text, choose="Ironing", found=SkillCandidates([self.ironing]), skills=skills)
            self.assertEqual(self.confirmable(result), [])
        result = self.analyze(text, choose="Ironing", found=SkillCandidates([self.ironing]), skills=[claim])
        self.assertEqual([(i["name"], i["relation"]) for i in result["local_skill_review_suggestions"]], [("Ironing", "broader")])
        self.assertEqual(self.confirmable(self.analyze("I do ironing", skills=[self.claim("ironing", "ironing")])), ["Ironing"])

    def test_a_fuzzy_match_must_be_equivalent(self):
        match = SkillMatchResult(self.ironing, "fuzzy", 90.0, "", candidate=self.ironing)
        for english, expected in (("silk ironing", []), ("ironing clothing", ["Ironing"])):
            with self.subTest(english=english), patch("taxonomy.nlp_services.normalize_skill_phrase", return_value=match):
                self.assertEqual(self.confirmable(self.analyze("Ma kaam garchu", skills=[self.claim("kaam", english)])), expected)

    def test_rodent_control_in_homes_reaches_the_provider_and_the_user(self):
        text = "I get rid of rats and mice in homes"
        result = self.analyze(text, choose="Rodent Control", found=SkillCandidates([self.rodent]),
                              skills=[self.claim("get rid of rats and mice in homes", "rodent extermination in homes")])
        self.assertEqual(self.confirmable(result), ["Rodent Control"])
        self.assertEqual((self.provider.extract.call_count, self.provider.disambiguate_batch.call_count), (1, 1))

    def test_blouse_stitching_survives_a_denial_of_leather_jackets(self):
        denied = self.claim("leather jacket सिलाउन", "leather jacket sewing").model_copy(update={"negated": True})
        with patch("taxonomy.nlp_services._review_open_denials", side_effect=lambda text, kept, denied, known: (kept, [], "complete")):
            result = self.analyze("६ वर्ष blouse सिलाएको छु, तर leather jacket सिलाउन आउँदैन।", choose="Blouse Stitching",
                                  found=SkillCandidates([self.blouse]), skills=[self.claim("blouse सिलाएको", "blouse sewing"), denied])
        self.assertEqual(self.confirmable(result), ["Blouse Stitching"])
