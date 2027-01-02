"""Clause-scope regression tests: negated identity and qualification scope."""

import time

from django.test import SimpleTestCase

from taxonomy.contextual_validation import (
    classify_occupation, classify_skill, predicate_scope, validate_qualification,
)
from taxonomy.nlp_schemas import ExtractedOccupation, ExtractedSkill, QualificationStatement
from taxonomy.nlp_services import _claim_status


def classify(text, phrase, *, context="worker", requirement="unspecified", normalized=None):
    item = ExtractedSkill(phrase=phrase, normalized_english=normalized or "some skill",
                          requirement=requirement, evidence="explicit", negated=False)
    return classify_skill(text, item, context=context)


def occupation(text, phrase, *, context="worker", explicit=True):
    item = ExtractedOccupation(phrase=phrase, normalized_english=phrase, explicit=explicit)
    return classify_occupation(text, item, context=context)


class NegatedOccupationScopeTests(SimpleTestCase):
    # (text, negated occupation, independently positive skill)
    CONTRASTIVE = [
        ("Ma plumber hoina ra pipe fitting garchu.", "plumber", "pipe fitting"),
        ("Ma plumber hoina, wiring garchu", "plumber", "wiring"),
        ("Ma plumber hoina wiring garchu", "plumber", "wiring"),
        ("Ma plumber hoina tara pipe fitting garna aauxa", "plumber", "pipe fitting"),
        ("Ma wiring garchu ra plumber hoina", "plumber", "wiring"),
        ("Ma wiring garchu plumber hoina", "plumber", "wiring"),
        ("म प्लम्बर होइन र पाइप जडान गर्छु।", "प्लम्बर", "पाइप जडान"),
        ("म प्लम्बर होइन पाइप जडान गर्छु", "प्लम्बर", "पाइप जडान"),
        ("म प्लम्बर होइन तर पाइप जडान गर्छु", "प्लम्बर", "पाइप जडान"),
        ("म plumber होइन र house wiring गर्छु", "plumber", "house wiring"),
        ("Ma plumber hoina but I repair pipes", "plumber", "repair pipes"),
        ("I am not a plumber, but I repair pipes.", "plumber", "repair pipes"),
        ("I am not a plumber, I repair pipes.", "plumber", "repair pipes"),
        ("I am not a plumber and I repair pipes", "plumber", "repair pipes"),
        ("I am not a plumber I repair pipes", "plumber", "repair pipes"),
    ]

    def test_negated_identity_is_rejected_and_positive_skill_survives(self):
        for text, job, ability in self.CONTRASTIVE:
            with self.subTest(text=text):
                self.assertEqual(occupation(text, job)["assertion_type"], "negated_occupation")
                self.assertFalse(occupation(text, job)["suggestion_eligible"])
                self.assertTrue(classify(text, ability)["assignment_eligible"])

    def test_both_clauses_negated(self):
        for text, job, ability in (
            ("Ma plumber hoina ra pipe fit garna aaudaina.", "plumber", "pipe fit garna"),
            ("म प्लम्बर होइन र पाइप जडान गर्न आउँदैन", "प्लम्बर", "पाइप जडान"),
            ("I am not a plumber and I cannot fit pipes", "plumber", "fit pipes"),
        ):
            with self.subTest(text=text):
                self.assertEqual(occupation(text, job)["assertion_type"], "negated_occupation")
                self.assertEqual(classify(text, ability)["assertion_type"], "negated_worker_ability")

    def test_affirmed_identity_next_to_a_negated_one(self):
        for text in ("Ma electrician hu plumber hoina", "Ma plumber hoina ra electrician hu",
                     "Ma electrician ho tara plumber hoina"):
            with self.subTest(text=text):
                self.assertEqual(occupation(text, "electrician")["assertion_type"], "explicit_self_reported_occupation")
                self.assertEqual(occupation(text, "plumber")["assertion_type"], "negated_occupation")

    def test_positive_controls_and_explicit_versus_inferred(self):
        for text in ("Ma plumber ho ra pipe fitting garchu", "I am a plumber and repair pipes", "म plumber हुँ"):
            with self.subTest(text=text):
                self.assertEqual(occupation(text, "plumber")["assertion_type"], "explicit_self_reported_occupation")
                self.assertEqual(occupation(text, "plumber", explicit=False)["assertion_type"], "inferred_occupation_suggestion")

    def test_ambiguous_negation_scope_stays_negated(self):
        for text, phrase in (
            ("Wiring aaudaina ra painting pani", "painting"),
            ("Ma plumber hoina ra wiring", "wiring"),
            ("Wiring ra painting aaudaina", "wiring"),
            ("I do not cook and clean", "clean"),
            ("Must not handle alcohol, cooking preferred", "alcohol"),
            ("Must not handle alcohol, cooking preferred", "cooking"),
        ):
            with self.subTest(text=text):
                self.assertFalse(classify(text, phrase)["assignment_eligible"])

    def test_uncertainty_and_learning_keep_the_wider_clause(self):
        self.assertEqual(classify("I am not sure, I can weld", "weld")["assertion_type"], "uncertain_ability")
        self.assertEqual(classify("Ma plumber hoina ra wiring sikna chahanchu", "wiring")["assertion_type"], "learning_interest")

    def test_deterministic_matcher_uses_the_same_scope(self):
        def status(text, phrase):
            start = text.index(phrase)
            return _claim_status(text, start, start + len(phrase))

        text = "ma plumber hoina ra pipe fitting garchu"
        self.assertEqual(status(text, "plumber"), "negated")
        self.assertEqual(status(text, "pipe fitting"), "positive")


class LongConjunctionListTests(SimpleTestCase):
    """Every conjunction once rescanned the whole text: 5,000 characters took seconds."""

    def test_long_lists_are_scoped_quickly(self):
        for start, unit, end in (
            ("", "a ra ", "lock repair garchu"), ("", "wiring, ", "lock repair garchu"),
            ("", "wiring and ", "lock repair required"), ("You must not do ", "wiring and ", "lock repair preferred"),
            ("na welding na tiling garchu ra ", "a ra ", "lock repair garchu"),
        ):
            text = start + unit * ((4900 - len(start)) // len(unit)) + end
            position = text.index("lock repair")
            with self.subTest(start=start, unit=unit):
                started = time.perf_counter()
                predicate_scope(text, position, position + len("lock repair"))
                self.assertLess(time.perf_counter() - started, 1)

    def test_scopes_at_requirement_markers(self):
        for text, phrase, scope in (
            ("wiring required and tiling preferred", "tiling", " tiling preferred"),
            ("wiring required, tiling, painting preferred", "painting", " tiling, painting preferred"),
            ("must not do wiring, tiling preferred", "tiling", "must not do wiring, tiling preferred"),
            ("wiring and tiling and painting required", "tiling", "wiring and tiling and painting required"),
            ("wiring bhaye ramro ra tiling chahincha", "tiling", " tiling chahincha"),
            # The marker begins exactly where the text is cut
            ("wiring required,preferred tiling", "tiling", "preferred tiling"),
            ("wiring required रpreferred tiling", "tiling", "preferred tiling"),
            ("na wiring na tiling garchu ra painting garchu", "painting", " ra painting garchu"),
        ):
            with self.subTest(text=text):
                position = text.index(phrase)
                low, high = predicate_scope(text, position, position + len(phrase))
                self.assertEqual(text[low:high], scope)


class QualificationScopeTests(SimpleTestCase):
    # (text, licence phrase, independent skill phrase)
    INDEPENDENT = [
        ("Driving licence required, first aid preferred.", "Driving licence", "first aid"),
        ("Driving licence required first aid preferred", "Driving licence", "first aid"),
        ("Driving licence required and first aid preferred", "Driving licence", "first aid"),
        ("First aid preferred, driving licence required", "driving licence", "First aid"),
        ("Required: driving licence, first aid preferred", "driving licence", "first aid"),
        ("Driving licence chaincha, first aid jane ramro.", "Driving licence", "first aid jane ramro"),
        ("Driving licence chaincha first aid jane ramro", "Driving licence", "first aid jane ramro"),
        ("Driving licence chaincha ra first aid bhaye ramro", "Driving licence", "first aid"),
        ("अनुमतिपत्र अनिवार्य छ, प्राथमिक उपचार जाने राम्रो।", "अनुमतिपत्र", "प्राथमिक उपचार"),
        ("अनुमतिपत्र अनिवार्य छ र प्राथमिक उपचार जाने राम्रो", "अनुमतिपत्र", "प्राथमिक उपचार"),
        ("Driving licence अनिवार्य, first aid preferred.", "Driving licence", "first aid"),
        ("Driving licence अनिवार्य first aid भए राम्रो", "Driving licence", "first aid"),
    ]

    def test_independent_skill_survives_and_each_side_keeps_its_requirement(self):
        for text, licence, ability in self.INDEPENDENT:
            with self.subTest(text=text):
                result = classify(text, ability, context="job")
                self.assertTrue(result["assignment_eligible"])
                self.assertEqual(result["assertion_type"], "preferred_job_skill")
                blocked = classify(text, licence, context="job")
                self.assertEqual(blocked["assertion_type"], "required_qualification")
                self.assertEqual(blocked["reason"], "authorization_is_not_skill")
                statement = QualificationStatement(phrase=licence, explicit=True)
                self.assertEqual(validate_qualification(text, statement, context="job")["assertion_type"], "required_qualification")

    def test_reversed_requirements_are_not_swapped(self):
        text = "Driving licence preferred, first aid required"
        self.assertEqual(classify(text, "first aid", context="job")["assertion_type"], "required_job_skill")
        statement = QualificationStatement(phrase="Driving licence", explicit=True)
        self.assertEqual(validate_qualification(text, statement, context="job")["assertion_type"], "preferred_qualification")

    def test_coordinated_and_worker_skills_after_a_licence(self):
        for text, phrase in (
            ("Driving licence and first aid required", "first aid"),
            ("I have a driving licence and cook food", "cook food"),
            ("I cook food and have a driving licence", "cook food"),
            ("Licence cha ra wiring garchu", "wiring"),
            ("Licence cha wiring garchu", "wiring"),
            ("अनुमतिपत्र छ र खाना पकाउँछु", "खाना"),
        ):
            with self.subTest(text=text):
                self.assertTrue(classify(text, phrase)["assignment_eligible"])

    def test_dependent_or_ambiguous_licence_scope_stays_blocked(self):
        for text, phrase in (
            ("Licence for truck driving required", "truck driving"),
            ("Licence to drive cars, trucks and buses required", "trucks"),
            ("Licence required for truck driving, bus driving", "bus driving"),
            ("Licence required: truck driving", "truck driving"),
            ("Electrical and plumbing licence required", "Electrical"),
            ("Truck driving ko licence chaincha", "Truck driving"),
            ("Driving licence, truck", "truck"),
            ("Licence required first aid", "first aid"),
        ):
            with self.subTest(text=text):
                self.assertEqual(classify(text, phrase, context="job")["reason"], "authorization_is_not_skill")

    def test_licence_in_the_prediction_itself_is_never_a_skill(self):
        result = classify("Can drive, first aid preferred", "drive", normalized="driving licence", context="job")
        self.assertEqual(result["reason"], "authorization_is_not_skill")

    def test_negated_requirement_does_not_suppress_an_independent_one(self):
        for text in ("Painting not required, wiring required", "Painting not required wiring required",
                     "Painting chaidaina wiring chaincha", "Painting चाहिँदैन र wiring चाहिन्छ"):
            with self.subTest(text=text):
                self.assertEqual(classify(text, "Painting", context="job")["assertion_type"], "excluded_job_requirement")
                self.assertEqual(classify(text, "wiring", context="job")["assertion_type"], "required_job_skill")

    def test_shared_requirement_still_applies_to_a_whole_list(self):
        self.assertEqual(classify("Cooking, cleaning required", "Cooking", context="job")["assertion_type"], "required_job_skill")
