from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APITestCase

from taxonomy.models import (
    Category, EscoDatasetRelease, EscoSkill, SkillTag, Subcategory,
)
from taxonomy.nlp_schemas import (
    BoundedCandidateSelection, CandidateSelectionBatch, ExperienceStatement,
    ExtractedOccupation, ExtractedSkill, MultilingualExtraction,
    QualificationStatement,
)
from taxonomy.nlp_services import analyze_occupational_text


class FakeProvider:
    provider_name = "mock"
    model_id = "mock"

    def __init__(self, extraction, selections=None):
        self.extraction = extraction
        self.selections = selections or []

    def extract(self, text, *, context):
        return self.extraction

    def disambiguate_batch(self, requests, *, context):
        return CandidateSelectionBatch(selections=self.selections)


def skill(phrase, normalized, *, requirement="claimed", negated=False):
    return ExtractedSkill(
        phrase=phrase, normalized_english=normalized, requirement=requirement,
        evidence="explicit", negated=negated,
    )


class ContextualValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        category = Category.objects.create(name="Construction contextual")
        subcategory = Subcategory.objects.create(category=category, name="Safety validation")
        cls.wiring = SkillTag.objects.create(subcategory=subcategory, name="House Wiring")
        cls.pipe = SkillTag.objects.create(subcategory=subcategory, name="Pipe Fitting")
        cls.paint = SkillTag.objects.create(subcategory=subcategory, name="Wall Painting")
        cls.first_aid = SkillTag.objects.create(subcategory=subcategory, name="First Aid")
        release = EscoDatasetRelease.objects.create(version="context-test", source_name="test")
        cls.esco_one = EscoSkill.objects.create(
            release=release, concept_uri="http://example.test/skill/wiring-one",
            preferred_label="wiring one", status="released",
        )
        cls.esco_two = EscoSkill.objects.create(
            release=release, concept_uri="http://example.test/skill/wiring-two",
            preferred_label="wiring two", status="released",
        )

    def analyze(self, text, extraction, *, context="worker", selections=None):
        return analyze_occupational_text(
            text, context=context, provider=FakeProvider(extraction, selections),
        )

    def test_positive_and_negated_skills_are_scoped_to_their_clauses(self):
        extraction = MultilingualExtraction(language="en", skills=[
            skill("house wiring", "house wiring"), skill("pipe fitting", "pipe fitting"),
        ])
        result = self.analyze("I do not know house wiring; I can do pipe fitting.", extraction)
        self.assertEqual([x["id"] for x in result["local_skill_suggestions"]], [self.pipe.id])
        self.assertEqual(result["contextual_skills"][0]["assertion_type"], "negated_worker_ability")

    def test_negated_occupation_does_not_remove_valid_romanized_skill(self):
        extraction = MultilingualExtraction(
            language="ne-romanized",
            occupations=[ExtractedOccupation(phrase="plumber", normalized_english="plumber", explicit=True)],
            skills=[skill("pipe fitting garna", "pipe fitting")],
        )
        result = self.analyze("Ma plumber hoina tara pipe fitting garna aauxa.", extraction)
        self.assertEqual(result["occupation_suggestions"], [])
        self.assertEqual(result["occupation_evidence"][0]["assertion_type"], "negated_occupation")
        self.assertEqual(result["local_skill_suggestions"][0]["id"], self.pipe.id)

    def test_former_occupation_and_learning_aspiration_are_review_only(self):
        extraction = MultilingualExtraction(
            language="mixed",
            occupations=[ExtractedOccupation(phrase="carpenter", normalized_english="carpenter", explicit=True)],
            skills=[skill("house wiring", "house wiring")],
        )
        result = self.analyze("I was formerly a carpenter and want to learn house wiring.", extraction)
        self.assertEqual(result["occupation_suggestions"], [])
        self.assertEqual(result["occupation_evidence"][0]["assertion_type"], "former_occupation")
        self.assertEqual(result["local_skill_suggestions"], [])
        self.assertEqual(result["contextual_skills"][0]["assertion_type"], "learning_interest")

    def test_ambiguous_machine_work_does_not_establish_occupation(self):
        extraction = MultilingualExtraction(
            language="ne-romanized",
            occupations=[ExtractedOccupation(phrase="machine ko kaam", normalized_english="machine work", explicit=False)],
        )
        result = self.analyze("Ma machine ko kaam garchu.", extraction)
        self.assertEqual(result["occupation_suggestions"], [])
        self.assertIn("machine ko kaam", result["unresolved_terms"])

    def test_job_target_and_required_preferred_excluded_skills_are_distinct(self):
        extraction = MultilingualExtraction(
            language="en",
            occupations=[ExtractedOccupation(phrase="plumber", normalized_english="plumber", explicit=True)],
            skills=[
                skill("pipe fitting", "pipe fitting", requirement="required"),
                skill("first aid", "first aid", requirement="preferred"),
                skill("wall painting", "wall painting", requirement="unspecified"),
            ],
        )
        result = self.analyze(
            "Plumber needed. Pipe fitting required; first aid preferred; wall painting not required.",
            extraction, context="job",
        )
        self.assertEqual(result["occupation_suggestions"][0]["assertion_type"], "target_occupation")
        self.assertEqual([x["assertion_type"] for x in result["contextual_skills"]],
                         ["required_job_skill", "preferred_job_skill", "excluded_job_requirement"])
        self.assertNotIn(self.paint.id, [x["id"] for x in result["local_skill_suggestions"]])

    def test_driving_licence_becomes_unverified_qualification_not_skill(self):
        extraction = MultilingualExtraction(language="mixed", skills=[
            skill("Driving licence अनिवार्य", "driving licence", requirement="required"),
        ])
        result = self.analyze("Driving licence अनिवार्य.", extraction, context="job")
        self.assertEqual(result["local_skill_suggestions"], [])
        self.assertEqual(result["validated_qualifications"][0]["assertion_type"], "required_qualification")
        self.assertEqual(result["validated_qualifications"][0]["verification_status"], "job_requirement_unverified")

    def test_translated_qualification_evidence_is_preserved(self):
        extraction = MultilingualExtraction(
            language="ne", qualifications=[QualificationStatement(phrase="कक्षा दस पास", explicit=True)],
        )
        result = self.analyze("मैले कक्षा दस पास गरेको छु।", extraction)
        validated = result["validated_qualifications"][0]
        self.assertTrue(validated["source_evidence_literal"])
        self.assertEqual(validated["verification_status"], "self_reported_unverified")

    def test_normalized_english_qualification_can_use_multilingual_source_evidence(self):
        extraction = MultilingualExtraction(
            language="ne", qualifications=[QualificationStatement(phrase="grade ten", explicit=True)],
        )
        result = self.analyze("मैले कक्षा दस पास गरेको छु।", extraction)
        validated = result["validated_qualifications"][0]
        self.assertFalse(validated["source_evidence_literal"])
        self.assertTrue(validated["translation_supported"])
        self.assertEqual(validated["assertion_type"], "explicit_qualification")

    def test_unsupported_experience_duration_is_not_accepted(self):
        extraction = MultilingualExtraction(
            language="en", experience=[ExperienceStatement(phrase="electrician", years=5, explicit=True)],
        )
        result = self.analyze("I am an electrician.", extraction)
        validated = result["validated_experience"][0]
        self.assertIsNone(validated["validated_years"])
        self.assertFalse(validated["duration_supported"])

    def test_related_esco_mapping_is_review_only_and_allowlist_is_preserved(self):
        extraction = MultilingualExtraction(language="en", skills=[skill("wiring work", "wiring")])
        selection = BoundedCandidateSelection(
            request_key="skill-0", selected_identifier=self.esco_one.concept_uri,
            relation="related", rationale="related only",
        )
        result = self.analyze("wiring work", extraction, selections=[selection])
        suggestion = result["esco_skill_suggestions"][0]
        self.assertFalse(suggestion["confirmation_eligible"])
        self.assertFalse(suggestion["exact_requirement_eligible"])
        self.assertIn("wiring work", result["unresolved_terms"])

    def test_generic_source_cannot_be_upgraded_to_specific_skill(self):
        extraction = MultilingualExtraction(language="mixed", skills=[
            skill("wiring चाहिन्छ", "house wiring", requirement="required"),
        ])
        result = self.analyze("wiring चाहिन्छ।", extraction, context="job")
        self.assertEqual(result["local_skill_suggestions"], [])
        self.assertEqual(result["contextual_skills"][0]["reason"], "normalized_concept_more_specific_than_source")


class AssignabilityAPITests(APITestCase):
    """The response fields a client can act on, checked through the endpoint."""

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            username="assignability", phone_number="9800000098", role="EMPLOYER",
        )
        category = Category.objects.create(name="Assignability")
        subcategory = Subcategory.objects.create(category=category, name="Assignability")
        for name in ("Zeta Wiring", "Zeta Painting", "Zeta First Aid", "Zeta Alcohol Handling"):
            SkillTag.objects.create(subcategory=subcategory, name=name)

    def post(self, text, extraction, context="job"):
        self.client.force_authenticate(self.user)
        with patch("taxonomy.nlp_services.get_nlp_provider", return_value=FakeProvider(extraction)):
            response = self.client.post(
                "/api/taxonomy/analyze-occupational-text/",
                {"text": text, "context": context, "privacy_confirmed": True}, format="json",
            )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_negated_evidence_is_reported_but_never_suggested(self):
        data = self.post(
            "Zeta painting not required. Must not do zeta alcohol handling. Experience not required. "
            "Cooking experience hudaina. Zeta wiring required.",
            MultilingualExtraction(
                language="en",
                skills=[skill(name, name, requirement="required")
                        for name in ("zeta painting", "zeta alcohol handling", "zeta wiring")],
                experience=[ExperienceStatement(phrase=phrase, years=None, explicit=True)
                            for phrase in ("Experience not required", "Cooking experience")],
            ),
        )
        self.assertEqual([x["name"] for x in data["local_skill_suggestions"]], ["Zeta Wiring"])
        self.assertEqual(data["esco_skill_suggestions"], [])
        self.assertEqual([x.get("negation_type") for x in data["contextual_skills"]], ["not_mandatory", "excluded", None])
        self.assertEqual([x["assertion_type"] for x in data["validated_experience"]],
                         ["experience_not_mandatory", "negated_experience"])
        self.assertTrue(data["requires_confirmation"])

    def test_suggestion_carries_the_validated_requirement(self):
        for raw in ("unspecified", "required"):
            data = self.post(
                "Driving licence chaincha, zeta first aid jane ramro.",
                MultilingualExtraction(language="mixed", skills=[skill("zeta first aid jane ramro", "zeta first aid", requirement=raw)]),
            )
            with self.subTest(raw=raw):
                self.assertEqual(data["contextual_skills"][0]["assertion_type"], "preferred_job_skill")
                self.assertEqual(data["contextual_skills"][0]["requirement"], raw)
                self.assertEqual(data["local_skill_suggestions"][0]["requirement"], "preferred")
