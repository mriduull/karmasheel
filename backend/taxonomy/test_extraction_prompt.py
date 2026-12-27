"""Offline checks of the extraction instruction and the synthetic smoke dataset.

These show the prompt and dataset are consistent with the schema and safety
rules. They cannot show how a real provider follows the prompt.
"""

import hashlib
import json
from collections import Counter
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from taxonomy.contextual_validation import classify_occupation, classify_skill, validate_qualification
from taxonomy.extraction_prompt import DISAMBIGUATION_INSTRUCTION, EXTRACTION_EXAMPLES, EXTRACTION_INSTRUCTION
from taxonomy.gemini_provider import GeminiProvider
from taxonomy.groq_provider import GroqProvider
from taxonomy.nlp_schemas import MultilingualExtraction
from taxonomy.nlp_services import MAX_ALL_DEFINITION_CHARS, MAX_DISAMBIGUATION_CHARS, analyze_occupational_text
from taxonomy.semantic_candidates import SkillCandidates
from taxonomy.services import preprocess_skill_phrase
from taxonomy.test_groq_provider import CONFIG as GROQ_CONFIG
from taxonomy.test_nlp import ENABLED_CONFIG

DATA = Path(__file__).parent / "data"
DECISIONS = json.loads((DATA / "nlp_disambiguation_v1.json").read_text(encoding="utf-8"))
SMOKE = json.loads((DATA / "nlp_smoke_v1.json").read_text(encoding="utf-8"))
FIDELITY = json.loads((DATA / "nlp_fidelity_v1.json").read_text(encoding="utf-8"))
EVALUATION = json.loads((DATA / "nlp_evaluation_v1.json").read_text(encoding="utf-8"))
# Recorded in docs/EXTRACTION_PROMPT.md. A prompt change needs a new version, hash and evaluation.
EXTRACTION_SHA256 = "c2ff3ca2806396152fc2394cae26b210a0efccfe8209f4ddaab7b65de86b0474"
DISAMBIGUATION_SHA256 = "92e3c0c83172d19e73fa73ddff49fd8048cea78746e81bce929cbdc63aa2b777"


def words(text):
    return preprocess_skill_phrase(text)


class InstructionTests(SimpleTestCase):
    def test_recorded_hashes(self):
        for text, expected in ((EXTRACTION_INSTRUCTION, EXTRACTION_SHA256), (DISAMBIGUATION_INSTRUCTION, DISAMBIGUATION_SHA256)):
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), expected)

    def test_examples_are_literal_and_agree_with_contextual_validation(self):
        for context, text, extraction in EXTRACTION_EXAMPLES:
            for item in extraction.skills:
                with self.subTest(phrase=item.phrase):
                    self.assertIn(item.phrase, text)
                    result = classify_skill(text, item, context=context)
                    self.assertEqual(result["assignment_eligible"], not item.negated)
                    if context == "job":
                        self.assertEqual(result["assertion_type"], {
                            "required": "required_job_skill", "preferred": "preferred_job_skill",
                            "unspecified": "job_skill_unspecified"}[item.requirement])
            for item in extraction.occupations:
                self.assertTrue(classify_occupation(text, item, context=context)["suggestion_eligible"])
            for item in (*extraction.experience, *extraction.qualifications):
                self.assertIn(item.phrase, text)

    def test_no_evaluation_or_smoke_content_is_in_the_examples(self):
        examples = {words(text) for _, text, _ in EXTRACTION_EXAMPLES}
        tasks = {words(value) for _, _, e in EXTRACTION_EXAMPLES for item in (*e.skills, *e.occupations)
                 for value in (item.phrase, item.normalized_english)}
        for sample in (*EVALUATION, *SMOKE, *FIDELITY):
            expected = sample["expected"]
            labels = {words(v) for key in ("skills", "occupations", "negated_skills") for v in expected.get(key, [])}
            with self.subTest(sample=sample["id"]):
                self.assertNotIn(words(sample["input"]), examples)
                self.assertFalse(tasks & labels)
                self.assertFalse([task for task in tasks if task in words(sample["input"])])

    def test_only_extraction_uses_the_longer_instruction(self):
        prompts = {}
        for name, provider in (("groq", GroqProvider(config=GROQ_CONFIG)), ("gemini", GeminiProvider(config=ENABLED_CONFIG))):
            provider._request = Mock()
            provider.extract("x" * 5000, context="worker")
            prompts[name, "extract"] = provider._request.call_args.kwargs["prompt"]
            provider.disambiguate_batch([], context="worker")
            prompts[name, "batch"] = provider._request.call_args.kwargs["prompt"]
        for (_, operation), prompt in prompts.items():
            self.assertTrue(prompt.startswith(EXTRACTION_INSTRUCTION if operation == "extract" else DISAMBIGUATION_INSTRUCTION))
        # Gemini refuses prompts over MAX_INPUT_CHARS + 8000.
        limit = settings.GEMINI_NLP["MAX_INPUT_CHARS"] + 8000
        self.assertLess(len(prompts["gemini", "extract"]), limit)
        self.assertLess(len(prompts["gemini", "batch"]) + MAX_DISAMBIGUATION_CHARS, limit)

    def test_groq_reservation_leaves_room_for_disambiguation_in_the_same_minute(self):
        extraction = len(EXTRACTION_INSTRUCTION) // 4 + 200 + GROQ_CONFIG["EXTRACTION_MAX_COMPLETION_TOKENS"]
        disambiguation = (len(DISAMBIGUATION_INSTRUCTION) + 2800 + MAX_ALL_DEFINITION_CHARS) // 4 + GROQ_CONFIG["DISAMBIGUATION_MAX_COMPLETION_TOKENS"]
        self.assertLess(extraction + disambiguation, GROQ_CONFIG["TOKENS_PER_MINUTE"])


class SmokeDatasetTests(TestCase):
    """``reference_extraction`` is the ideal provider answer, not a prediction."""

    def test_shape_and_coverage(self):
        self.assertEqual(len({s["id"] for s in SMOKE}), 10)
        self.assertEqual(Counter(s["language"] for s in SMOKE), {"en": 3, "ne": 2, "ne-romanized": 3, "mixed": 2})
        self.assertEqual({s["context"] for s in SMOKE}, {"worker", "job"})
        self.assertFalse({words(s["input"]) for s in SMOKE} & {words(s["input"]) for s in EVALUATION})
        for sample in SMOKE:
            reference = MultilingualExtraction(**sample["reference_extraction"])
            for item in (*reference.skills, *reference.occupations, *reference.experience, *reference.qualifications):
                self.assertIn(item.phrase, sample["input"])

    def test_ideal_answers_pass_the_pipeline_as_expected(self):
        for sample in SMOKE:
            expected = sample["expected"]
            provider = Mock(spec=["extract", "disambiguate_batch"])
            provider.extract.return_value = MultilingualExtraction(**sample["reference_extraction"])
            result = analyze_occupational_text(sample["input"], context=sample["context"], provider=provider)
            by_type = {}
            for item in result["contextual_skills"]:
                by_type.setdefault(item["assertion_type"], []).append(item["normalized_english"])
            eligible = [i["normalized_english"] for i in result["contextual_skills"] if i["assignment_eligible"]]
            with self.subTest(sample=sample["id"]):
                self.assertEqual(eligible, expected["skills"])
                self.assertEqual([i["normalized_english"] for i in result["negated_skills"]], expected["negated_skills"])
                self.assertEqual([i["normalized_english"] for i in result["occupation_suggestions"]], expected["occupations"])
                self.assertEqual(by_type.get("uncertain_ability", []), expected.get("uncertain_skills", []))
                for key, assertion in (("required_skills", "required_job_skill"), ("preferred_skills", "preferred_job_skill"),
                                       ("unspecified_skills", "job_skill_unspecified")):
                    self.assertEqual(by_type.get(assertion, []), expected.get(key, []))
                for item in provider.extract.return_value.qualifications:
                    self.assertEqual(validate_qualification(sample["input"], item, context="worker")["assertion_type"],
                                     "explicit_qualification")


class DisambiguationPromptTests(TestCase):
    def rows(self):
        lines = DISAMBIGUATION_INSTRUCTION.split("relation):\n")[1].strip().splitlines()
        return [[cell.strip() for cell in line.split("|")] for line in lines]

    def test_every_relation_is_defined_and_shown(self):
        relations = {"equivalent", "broader", "narrower", "related", "none"}
        for relation in relations:
            self.assertIn(f"\n- {relation}: ", DISAMBIGUATION_INSTRUCTION)
        self.assertEqual({row[2] for row in self.rows()}, relations)

    def test_examples_share_nothing_with_the_datasets(self):
        for sample in (*EVALUATION, *SMOKE, *DECISIONS):
            expected = sample["expected"]
            texts = [words(sample["input"]), *(words(v) for key in ("skills", "occupations", "negated_skills")
                                               for v in expected.get(key, []))]
            texts += [words(a["label"]) for d in sample.get("expected_decisions", []) for a in d["accept"] if a["label"]]
            for phrase, candidate, _ in self.rows():
                with self.subTest(sample=sample["id"], phrase=phrase):
                    padded = [f" {text} " for text in texts]
                    self.assertFalse([t for t in padded if f" {words(phrase)} " in t or f" {words(candidate)} " in t])


class DisambiguationDatasetTests(TestCase):
    """The expected decisions are a review aid, not predictions."""

    def test_shape(self):
        self.assertEqual(len({s["id"] for s in DECISIONS}), 6)
        self.assertFalse({words(s["input"]) for s in DECISIONS} & {words(s["input"]) for s in (*SMOKE, *EVALUATION)})
        for sample in DECISIONS:
            reference = MultilingualExtraction(**sample["reference_extraction"])
            phrases = [item.phrase for item in (*reference.skills, *reference.occupations)]
            self.assertEqual([d["phrase"] for d in sample["expected_decisions"]], phrases)
            for decision in sample["expected_decisions"]:
                self.assertIn(decision["phrase"], sample["input"])
                for accepted in decision["accept"]:
                    self.assertEqual(accepted["label"] is None, accepted["relation"] == "none")
                    if accepted["relation"] == "equivalent":
                        self.assertNotIn(accepted["label"], decision["never_equivalent"])

    @patch("taxonomy.nlp_services.semantic_candidates.retrieve_skill_candidates")
    def test_local_samples_reach_semantic_retrieval_instead_of_exact_matching(self, retrieve):
        call_command("seed_taxonomy", stdout=StringIO())
        retrieve.side_effect = lambda phrases: ("used", [SkillCandidates() for _ in phrases])
        for sample in DECISIONS[:3]:
            retrieve.reset_mock()
            provider = Mock(spec=["extract", "disambiguate_batch"])
            provider.extract.return_value = MultilingualExtraction(**sample["reference_extraction"])
            result = analyze_occupational_text(sample["input"], context="worker", provider=provider)
            with self.subTest(sample=sample["id"]):
                self.assertEqual(result["local_skill_suggestions"], [])
                self.assertEqual(retrieve.call_count, 1)
                self.assertEqual(len(retrieve.call_args.args[0]), len(sample["reference_extraction"]["skills"]))
