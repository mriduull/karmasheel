"""Paired negation, chahidaina spellings and false-negation controls."""

from django.test import SimpleTestCase

from taxonomy.contextual_validation import normalize_negation, validate_experience, validate_qualification
from taxonomy.nlp_schemas import ExperienceStatement, QualificationStatement
from taxonomy.nlp_services import _claim_status
from taxonomy.test_validation_scope import classify, occupation

NOT_NEEDED = ("chaidaina", "chahidaina", "chahindaina", "chaindaina", "chaahidaina", "chahinna",
              "चाहिँदैन", "चाहिंदैन", "चाहिदैन", "चाहिन्न")


class PairedNegationTests(SimpleTestCase):
    def test_both_identities_are_negated(self):
        for text, first, second in (
            ("I am neither a plumber nor an electrician.", "plumber", "electrician"),
            ("Neither plumber nor electrician", "plumber", "electrician"),
            ("Ma na plumber hu na electrician", "plumber", "electrician"),
            ("Ma na plumber hu, na electrician hu.", "plumber", "electrician"),
            ("Ma na ta plumber na ta electrician hu", "plumber", "electrician"),
            ("म न प्लम्बर हुँ न इलेक्ट्रिसियन", "प्लम्बर", "इलेक्ट्रिसियन"),
            ("म न plumber हुँ न electrician हुँ।", "plumber", "electrician"),
        ):
            for name in (first, second):
                with self.subTest(text=text, name=name):
                    result = occupation(text, name)
                    self.assertEqual(result["assertion_type"], "negated_occupation")
                    self.assertEqual(result["negation_type"], "identity")

    def test_both_abilities_are_negated(self):
        for text, first, second in (
            ("I can neither weld nor paint", "weld", "paint"),
            ("Malai na wiring aaucha na painting", "wiring", "painting"),
            ("मलाई न वायरिङ आउँछ न पेन्टिङ", "वायरिङ", "पेन्टिङ"),
            ("मलाई न wiring आउँछ न painting आउँछ", "wiring", "painting"),
        ):
            for name in (first, second):
                with self.subTest(text=text, name=name):
                    result = classify(text, name)
                    self.assertEqual(result["assertion_type"], "negated_worker_ability")
                    self.assertEqual(result["negation_type"], "ability")

    def test_positive_skill_outside_the_pair_survives(self):
        for text, negated, positive in (
            ("I am neither a plumber nor an electrician, but I paint walls", "electrician", "paint walls"),
            ("I am neither a plumber nor an electrician, I paint walls", "electrician", "paint walls"),
            ("I am neither a plumber nor an electrician I paint walls", "electrician", "paint walls"),
            ("I cook, and neither weld nor paint", "weld", "cook"),
            ("Ma na plumber hu na electrician, wiring garchu", "electrician", "wiring"),
            ("Ma na plumber hu na electrician hu wiring garchu", "plumber", "wiring"),
            ("Ma na plumber hu na electrician tara wiring garchu", "electrician", "wiring"),
            ("Ma wiring garchu, na plumber hu na electrician", "plumber", "wiring"),
            ("म न प्लम्बर हुँ न इलेक्ट्रिसियन हुँ, वायरिङ गर्छु", "इलेक्ट्रिसियन", "वायरिङ"),
            ("म न plumber हुँ न electrician हुँ तर house wiring गर्छु", "electrician", "house wiring"),
        ):
            with self.subTest(text=text):
                self.assertFalse(classify(text, negated)["assignment_eligible"])
                self.assertTrue(classify(text, positive)["assignment_eligible"])

    def test_a_particle_or_substring_na_is_not_negation(self):
        for text, phrase in (
            ("Malai wiring aaucha na", "wiring"),
            ("Wiring garna aaucha na, painting pani aaucha na", "painting"),
            ("Nayaa ghar ma wiring garna sakchu", "wiring"),
            ("Na malai wiring aaucha", "wiring"),
            ("नयाँ घरमा वायरिङ गर्न सक्छु", "वायरिङ"),
        ):
            with self.subTest(text=text):
                self.assertTrue(classify(text, phrase)["assignment_eligible"])


class RequirementNegationTests(SimpleTestCase):
    def test_not_needed_spellings_leave_the_next_requirement_positive(self):
        for word in NOT_NEEDED:
            for text in (f"Painting {word}, wiring chahincha", f"Painting {word} wiring chaincha",
                         f"Painting {word} तर wiring चाहिन्छ"):
                with self.subTest(text=text):
                    skipped = classify(text, "Painting", context="job")
                    self.assertEqual(skipped["assertion_type"], "excluded_job_requirement")
                    self.assertEqual(skipped["negation_type"], "not_mandatory")
                    self.assertEqual(classify(text, "wiring", context="job")["assertion_type"], "required_job_skill")

    def test_occupation_not_sought_by_an_employer(self):
        text = "Plumber chahidaina electrician chahincha"
        self.assertEqual(occupation(text, "Plumber", context="job")["negation_type"], "not_sought")
        self.assertEqual(occupation(text, "electrician", context="job")["assertion_type"], "target_occupation")

    def test_exclusion_is_distinguished_from_not_mandatory(self):
        for text, phrase, expected in (
            ("Must not handle alcohol", "handle alcohol", "excluded"),
            ("Alcohol not allowed, cooking required", "Alcohol", "excluded"),
            ("Raksi bechna hudaina", "Raksi bechna", "excluded"),
            ("Painting not required", "Painting", "not_mandatory"),
            ("Neither painting nor welding is required", "painting", "not_mandatory"),
            ("Neither painting nor welding is required", "welding", "not_mandatory"),
            ("Na painting na welding chahincha", "welding", "not_mandatory"),
            ("Painting अनिवार्य छैन", "Painting", "not_mandatory"),
        ):
            with self.subTest(text=text, phrase=phrase):
                result = classify(text, phrase, context="job")
                self.assertFalse(result["assignment_eligible"])
                self.assertEqual(result["negation_type"], expected)

    def test_pair_followed_by_an_independent_requirement(self):
        text = "Neither painting nor welding is required, wiring preferred"
        self.assertEqual(classify(text, "wiring", context="job")["assertion_type"], "preferred_job_skill")
        self.assertFalse(classify(text, "welding", context="job")["assignment_eligible"])

    def test_positive_requirement_controls(self):
        for word in ("chaincha", "chahincha", "chahinchha", "chahiyo", "चाहिन्छ"):
            with self.subTest(word=word):
                self.assertEqual(classify(f"Wiring {word}", "Wiring", context="job")["assertion_type"], "required_job_skill")

    def test_experience_and_qualification_not_mandatory(self):
        def experience(text, phrase):
            item = ExperienceStatement(phrase=phrase, years=None, explicit=True)
            return validate_experience(text, item, context="job")["assertion_type"]

        self.assertEqual(experience("Experience not required, wiring required", "Experience"), "experience_not_mandatory")
        self.assertEqual(experience("Anubhav chahidaina", "Anubhav"), "experience_not_mandatory")
        self.assertEqual(experience("Experience not required but preferred", "Experience"), "preferred_experience")
        self.assertEqual(experience("Two years experience required", "Two years experience"), "minimum_experience_requirement")
        licence = QualificationStatement(phrase="Licence", explicit=True)
        self.assertEqual(validate_qualification("Licence chahidaina", licence, context="job")["assertion_type"],
                         "unknown_qualification_requirement")


class FalseNegationTests(SimpleTestCase):
    def test_not_only_but_also_is_positive(self):
        for text, first, second in (
            ("I am not only a plumber but also an electrician", "plumber", "electrician"),
            ("Ma plumber matra hoina, electrician pani hu", "plumber", "electrician"),
            ("म प्लम्बर मात्र होइन इलेक्ट्रिसियन पनि हुँ", "प्लम्बर", "इलेक्ट्रिसियन"),
        ):
            for name in (first, second):
                with self.subTest(text=text, name=name):
                    self.assertEqual(occupation(text, name)["assertion_type"], "explicit_self_reported_occupation")
        for name in ("plumbing", "wiring"):
            result = classify("Not only plumbing but also wiring required", name, context="job")
            self.assertEqual(result["assertion_type"], "required_job_skill")

    def test_not_only_does_not_hide_a_real_negation(self):
        text = "Not only do I cook but I also clean; I do not drive"
        self.assertTrue(classify(text, "cook")["assignment_eligible"])
        self.assertFalse(classify(text, "drive")["assignment_eligible"])

    def test_not_required_but_preferred_is_preferred(self):
        for text in ("Cooking not required but preferred", "Cooking is not strictly necessary, but still preferred.",
                     "Cooking not required but preferred, cleaning required", "Cooking chahidaina tara bhaye ramro",
                     "Cooking अनिवार्य छैन तर भए राम्रो", "Cooking anivarya chaina tara bhaye ramro"):
            with self.subTest(text=text):
                self.assertEqual(classify(text, "Cooking", context="job")["assertion_type"], "preferred_job_skill")

    def test_not_required_with_a_different_preferred_skill(self):
        text = "Cooking not required but cleaning preferred"
        self.assertEqual(classify(text, "Cooking", context="job")["negation_type"], "not_mandatory")
        self.assertEqual(classify(text, "cleaning", context="job")["assertion_type"], "preferred_job_skill")


class SharedImplementationTests(SimpleTestCase):
    def test_offsets_and_evidence_come_from_the_original_text(self):
        for text in ("Ma na plumber hu na electrician", "म न प्लम्बर हुँ न इलेक्ट्रिसियन", "Not only A but also B"):
            self.assertEqual(len(normalize_negation(text)), len(text))
        self.assertEqual(occupation("Ma na plumber hu na electrician", "plumber")["source_evidence"],
                         "Ma na plumber hu na electrician")

    def test_deterministic_matcher_shares_the_same_rules(self):
        def status(text, phrase):
            return _claim_status(text, text.index(phrase), text.index(phrase) + len(phrase))

        self.assertEqual(status("i can neither do wiring nor painting", "painting"), "negated")
        self.assertEqual(status("na wiring aaucha na painting", "wiring"), "negated")
        self.assertEqual(status("painting chahidaina wiring chahincha", "painting"), "negated")
        self.assertEqual(status("painting chahidaina wiring chahincha", "wiring"), "positive")
        self.assertEqual(status("not only wiring but also painting", "wiring"), "positive")
