from django.test import SimpleTestCase, TestCase

from taxonomy.management.commands.evaluate_groq_retrieval import (
    ReplayProvider, align, rank_of, rrf, stored_extraction, summarize,
)
from taxonomy.nlp_services import analyze_occupational_text


def skill(phrase, english, negated=False):
    return {"phrase": phrase, "normalized_english": english, "requirement": "claimed",
            "evidence": "explicit", "negated": negated}


class GroqRetrievalScoringTests(SimpleTestCase):
    concept = {"concept_id": "skill:x", "accepted_expressions": ["Wall Painting"]}

    def test_alignment_uses_predictions_and_reports_omissions(self):
        item = skill("bhitta", "wall painting")
        self.assertEqual(align("s", self.concept, [item]), (item, "accepted_expression"))
        self.assertEqual(align("s", self.concept, [skill("mix", "mix wall paint")]), (None, None))
        self.assertEqual(align("s", self.concept, [skill("x", "wall painting", True)]), (None, None))

    def test_declared_alignment_keeps_the_wrong_prediction(self):
        item = skill("लुगा मिलाउँछु", "assembles clothing")
        concept = {"concept_id": "skill:clothing-alteration", "accepted_expressions": ["alter clothes"]}
        self.assertEqual(align("ne-09", concept, [item]), (item, "source_phrase_normalization_error"))
        self.assertEqual(align("en-09", concept, [item]), (None, None))

    def test_metrics_count_misses_and_cutoff_boundaries(self):
        result = summarize([1, 3, 4, None])
        self.assertEqual((result["recall@1"], result["recall@3"], result["recall@5"]), (0.25, 0.5, 0.75))
        self.assertAlmostEqual(result["mrr"], (1 + 1 / 3 + 1 / 4) / 4, places=4)
        self.assertIsNone(summarize([])["recall@1"])
        self.assertIsNone(rank_of("k", list("abcdefghijk")))

    def test_rrf_rewards_agreement_and_breaks_ties_by_id(self):
        self.assertEqual(rrf(["b", "a"], ["c", "a"]), ["a", "b", "c"])


class ReplayTests(TestCase):
    def test_replay_applies_current_validation_without_a_live_provider(self):
        prediction = {
            "language": "en", "extracted_occupations": [], "experience": [], "qualifications": [],
            "extracted_skills": [skill("house wiring", "house wiring"), skill("driving licence", "driving licence")],
            "unresolved_terms": ["pipeline-added"],
        }
        extraction = stored_extraction(prediction)
        self.assertEqual(extraction.unresolved_terms, [])
        result = analyze_occupational_text(
            "I do not know house wiring. I have a driving licence.", provider=ReplayProvider(extraction)
        )
        self.assertEqual(
            [s["reason"] for s in result["contextual_skills"]], ["negated_clause", "authorization_is_not_skill"]
        )
