import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from rest_framework.test import APITestCase

from taxonomy.gemini_provider import (
    GeminiDisabledError,
    GeminiProvider,
    GeminiQuotaError,
    GeminiRequestBudget,
    GeminiRequestBudgetError,
    GeminiResponseError,
    GeminiTimeoutError,
)
from taxonomy.management.commands.evaluate_nlp import DEFAULT_DATASET, select_samples
from taxonomy.models import (
    Category,
    EscoDatasetRelease,
    EscoISCOGroup,
    EscoOccupation,
    EscoSkill,
    EscoSkillLabel,
    LocalSkillEscoMapping,
    SkillAlias,
    SkillTag,
    Subcategory,
)
from taxonomy.nlp_schemas import (
    CandidateSelection,
    ExtractedOccupation,
    ExtractedSkill,
    MultilingualExtraction,
)
from taxonomy.nlp_services import analyze_occupational_text


ENABLED_CONFIG = {
    "ENABLED": True,
    "API_KEY": "test-only-key",
    "MODEL": "gemini-4-hydrogen",
    "REQUEST_TIMEOUT_SECONDS": 1,
    "MAX_RETRIES": 1,
    "MAX_INPUT_CHARS": 5000,
    "MAX_OUTPUT_CHARS": 20000,
    "REQUESTS_PER_MINUTE": 50,
    "REQUESTS_PER_DAY": 50,
}


class FakeProvider:
    def __init__(self, extraction, selection=None):
        self.extraction = extraction
        self.selection = selection or CandidateSelection(
            selected_identifier=None, relation="none", rationale="unclear"
        )

    def extract(self, text, *, context):
        return self.extraction

    def disambiguate(self, phrase, candidates, *, context):
        return self.selection


class FakeInteractions:
    def __init__(self, output=None, error=None, usage=None):
        self.output = output
        self.error = error
        self.usage = usage
        self.calls = 0
        self.kwargs = []

    def create(self, **kwargs):
        self.calls += 1
        self.kwargs.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(output_text=self.output, usage=self.usage)


class FakeClient:
    def __init__(self, interactions):
        self.interactions = interactions


class ProviderTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_feature_disabled_never_initializes_client(self):
        provider = GeminiProvider(config={**ENABLED_CONFIG, "ENABLED": False})
        with self.assertRaises(GeminiDisabledError):
            provider.extract("I am a cook", context="worker")

    def test_invalid_json_is_rejected(self):
        provider = GeminiProvider(
            config=ENABLED_CONFIG,
            client=FakeClient(FakeInteractions(output="not-json")),
        )
        with self.assertRaises(GeminiResponseError):
            provider.extract("I am a cook", context="worker")

    def test_timeout_is_bounded_and_classified(self):
        class TimeoutFailure(Exception):
            status_code = 504

        interactions = FakeInteractions(error=TimeoutFailure())
        provider = GeminiProvider(config=ENABLED_CONFIG, client=FakeClient(interactions))
        with patch("taxonomy.gemini_provider.time.sleep"):
            with self.assertRaises(GeminiTimeoutError):
                provider.extract("I am a cook", context="worker")
        self.assertEqual(interactions.calls, 2)

    def test_remote_quota_exhaustion_is_never_retried(self):
        class QuotaFailure(Exception):
            status_code = 429

        interactions = FakeInteractions(error=QuotaFailure())
        provider = GeminiProvider(
            config={**ENABLED_CONFIG, "MAX_RETRIES": 2},
            client=FakeClient(interactions),
        )
        with self.assertRaises(GeminiQuotaError):
            provider.extract("I am a cook", context="worker")
        self.assertEqual(interactions.calls, 1)

    def test_local_quota_blocks_excess_requests(self):
        output = MultilingualExtraction(language="en").model_dump_json()
        config = {**ENABLED_CONFIG, "REQUESTS_PER_MINUTE": 1}
        provider = GeminiProvider(config=config, client=FakeClient(FakeInteractions(output=output)))
        provider.extract("I am a cook", context="worker")
        with self.assertRaises(GeminiQuotaError):
            provider.extract("I am a cook", context="worker")

    def test_sdk_continuation_is_explicitly_disabled_and_usage_is_recorded(self):
        output = MultilingualExtraction(language="en").model_dump_json()
        interactions = FakeInteractions(
            output=output,
            usage=SimpleNamespace(
                initial_input_tokens=20,
                total_input_tokens=20,
                total_output_tokens=5,
                total_token_count=25,
            ),
        )
        provider = GeminiProvider(config=ENABLED_CONFIG, client=FakeClient(interactions))
        provider.extract("I am a cook", context="worker")
        self.assertIs(interactions.kwargs[0]["automatic_continuation"], False)
        self.assertEqual(provider.telemetry()["attempts"], 1)
        self.assertEqual(provider.telemetry()["total_tokens"], 25)

    def test_sdk_retries_are_disabled_at_client_level(self):
        provider = GeminiProvider(config=ENABLED_CONFIG)
        with patch("google.genai.Client") as client_class:
            provider._get_client()
        retry_options = client_class.call_args.kwargs["http_options"].retry_options
        self.assertEqual(retry_options.attempts, 1)

    def test_evaluation_budget_counts_retries_and_blocks_before_outbound(self):
        class TimeoutFailure(Exception):
            status_code = 504

        interactions = FakeInteractions(error=TimeoutFailure())
        budget = GeminiRequestBudget(2)
        provider = GeminiProvider(
            config={**ENABLED_CONFIG, "MAX_RETRIES": 2},
            client=FakeClient(interactions),
            request_budget=budget,
        )
        with patch("taxonomy.gemini_provider.time.sleep"):
            with self.assertRaises(GeminiRequestBudgetError):
                provider.extract("I am a cook", context="worker")
        self.assertEqual(interactions.calls, 2)
        self.assertEqual(budget.attempts, 2)

    def test_extraction_and_disambiguation_share_one_budget(self):
        extraction = MultilingualExtraction(language="en").model_dump_json()
        interactions = FakeInteractions(output=extraction)
        budget = GeminiRequestBudget(1)
        provider = GeminiProvider(
            config=ENABLED_CONFIG, client=FakeClient(interactions), request_budget=budget
        )
        provider.extract("I work", context="worker")
        with self.assertRaises(GeminiRequestBudgetError):
            provider.disambiguate("work", [], context="worker")
        self.assertEqual(interactions.calls, 1)

    def test_budget_paces_and_persists_each_attempt(self):
        recorded = []
        budget = GeminiRequestBudget(
            3, minimum_interval_seconds=15.1, on_record=recorded.append
        )
        with patch(
            "taxonomy.gemini_provider.time.monotonic", side_effect=[100.0, 105.0, 115.1]
        ), patch("taxonomy.gemini_provider.time.sleep") as sleep:
            budget.ensure_available()
            budget.record_attempt()
            budget.ensure_available()
            budget.record_attempt()
        sleep.assert_called_once()
        self.assertAlmostEqual(sleep.call_args.args[0], 10.1)
        self.assertEqual(recorded, [1, 2])


class HybridNLPTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        category = Category.objects.create(name="Construction")
        subcategory = Subcategory.objects.create(category=category, name="Electrical")
        cls.local_skill = SkillTag.objects.create(subcategory=subcategory, name="House wiring")
        SkillAlias.objects.create(skill=cls.local_skill, phrase="ghar wiring", language="NE_ROMANIZED")
        release = EscoDatasetRelease.objects.create(version="test", source_name="test")
        group = EscoISCOGroup.objects.create(
            release=release, concept_uri="http://example.test/isco/7411", code="7411",
            preferred_label="Building electricians", status="released",
        )
        cls.occupation = EscoOccupation.objects.create(
            release=release, concept_uri="http://example.test/occupation/electrician",
            isco_group=group, preferred_label="electrician", status="released",
        )
        cls.esco_skill = EscoSkill.objects.create(
            release=release, concept_uri="http://example.test/skill/wiring",
            preferred_label="install electrical wiring", skill_type="skill/competence", status="released",
        )
        EscoSkillLabel.objects.create(
            skill=cls.esco_skill, language="en", kind="alternative",
            label="wire homes", normalized_label="wire homes",
        )

    def extraction(self, language, phrase="ghar wiring", normalized="house wiring", **kwargs):
        return MultilingualExtraction(
            language=language,
            skills=[ExtractedSkill(
                phrase=phrase, normalized_english=normalized,
                requirement=kwargs.get("requirement", "claimed"),
                evidence="explicit", negated=kwargs.get("negated", False),
            )],
        )

    def test_four_language_categories_resolve_known_local_skill(self):
        cases = [
            ("en", "I do house wiring"),
            ("ne", "म घरको तार जडान गर्छु"),
            ("ne-romanized", "ma ghar wiring garchu"),
            ("mixed", "म house wiring गर्छु"),
        ]
        for language, text in cases:
            with self.subTest(language=language):
                result = analyze_occupational_text(
                    text, provider=FakeProvider(self.extraction(language))
                )
                self.assertEqual(result["local_skill_suggestions"][0]["id"], self.local_skill.pk)

    def test_negated_skill_is_not_selected(self):
        result = analyze_occupational_text(
            "I do not know house wiring",
            provider=FakeProvider(self.extraction("en", negated=True)),
        )
        self.assertEqual(result["local_skill_suggestions"], [])
        self.assertTrue(result["negated_skills"][0]["negated"])

    def test_required_and_preferred_distinctions_survive(self):
        extraction = MultilingualExtraction(language="en", skills=[
            ExtractedSkill(phrase="house wiring", normalized_english="house wiring", requirement="required", evidence="explicit"),
            ExtractedSkill(phrase="wire homes", normalized_english="wire homes", requirement="preferred", evidence="explicit"),
        ])
        result = analyze_occupational_text("Required house wiring; wire homes preferred", provider=FakeProvider(extraction))
        self.assertEqual(result["local_skill_suggestions"][0]["requirement"], "required")
        self.assertEqual(result["esco_skill_suggestions"][0]["requirement"], "preferred")

    def test_fabricated_identifier_is_rejected(self):
        extraction = self.extraction("en", phrase="wiring buildings", normalized="wiring")
        selection = CandidateSelection(
            selected_identifier="http://fabricated.invalid/skill", relation="equivalent", rationale="bad"
        )
        result = analyze_occupational_text(
            "wiring buildings", provider=FakeProvider(extraction, selection)
        )
        self.assertEqual(result["esco_skill_suggestions"], [])
        self.assertEqual(result["unresolved_terms"], ["wiring buildings"])

    def test_provider_failure_keeps_deterministic_manual_fallback(self):
        class FailingProvider:
            def extract(self, *args, **kwargs):
                from taxonomy.gemini_provider import GeminiTimeoutError
                raise GeminiTimeoutError()

        result = analyze_occupational_text("I know ghar wiring", provider=FailingProvider())
        self.assertFalse(result["provider_used"])
        self.assertEqual(result["provider_error"], "timeout")
        self.assertEqual(result["local_skill_suggestions"][0]["id"], self.local_skill.pk)

    def test_empty_input_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            analyze_occupational_text("", provider=FakeProvider(MultilingualExtraction(language="unknown")))


class MappingSuggestionCommandTests(TestCase):
    def setUp(self):
        category = Category.objects.create(name="Construction")
        subcategory = Subcategory.objects.create(category=category, name="Electrical")
        self.local = SkillTag.objects.create(subcategory=subcategory, name="House wiring")
        release = EscoDatasetRelease.objects.create(version="test", source_name="test")
        self.esco = EscoSkill.objects.create(
            release=release, concept_uri="http://example.test/skill/wiring",
            preferred_label="House wiring", status="released",
        )

    def test_preview_makes_no_mapping_and_is_resumable(self):
        output = io.StringIO()
        call_command("suggest_esco_mappings", limit=1, stdout=output)
        self.assertIn('"mode": "preview"', output.getvalue())
        self.assertFalse(LocalSkillEscoMapping.objects.exists())

    def test_existing_approval_is_preserved_and_skipped(self):
        mapping = LocalSkillEscoMapping.objects.create(
            local_skill=self.local, esco_skill=self.esco,
            status=LocalSkillEscoMapping.Status.APPROVED, match_method="reviewed",
        )
        call_command("suggest_esco_mappings", limit=1, stdout=io.StringIO())
        mapping.refresh_from_db()
        self.assertEqual(mapping.status, LocalSkillEscoMapping.Status.APPROVED)


class EvaluationCommandTests(TestCase):
    def test_default_dataset_exists(self):
        self.assertTrue(DEFAULT_DATASET.is_file())

    def test_fixture_contains_fifty_balanced_samples(self):
        path = Path(__file__).parent / "data" / "nlp_evaluation_v1.json"
        samples = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(samples), 50)
        counts = {}
        for sample in samples:
            group = sample["id"].split("-", 1)[0]
            counts[group] = counts.get(group, 0) + 1
            self.assertIn("expected", sample)
        self.assertEqual(counts, {"en": 10, "ne": 10, "rn": 10, "mx": 10, "an": 10})

    def test_evaluation_is_offline_by_default(self):
        with self.assertRaises(CommandError):
            call_command("evaluate_nlp", stdout=io.StringIO())

    def test_representative_and_explicit_sample_selection(self):
        samples = json.loads(
            (Path(__file__).parent / "data" / "nlp_evaluation_v1.json").read_text(encoding="utf-8")
        )
        representative = select_samples(
            samples, sample_ids=None, representative=True, limit=None
        )
        self.assertEqual([sample["id"] for sample in representative], [
            "en-01", "ne-01", "rn-01", "mx-01", "an-01",
        ])
        explicit = select_samples(
            samples, sample_ids=["an-09", "en-03"], representative=False, limit=None
        )
        self.assertEqual([sample["id"] for sample in explicit], ["an-09", "en-03"])

    def test_offline_predictions_report_metrics_without_provider_requests(self):
        dataset = [{
            "id": "one", "language": "en", "context": "worker", "input": "I cook",
            "expected": {"skills": ["cooking"], "occupations": ["cook"]},
        }]
        predictions = {"one": {"skills": ["cooking"], "occupations": ["cook"]}}
        with tempfile.TemporaryDirectory() as directory:
            dataset_path = Path(directory) / "dataset.json"
            predictions_path = Path(directory) / "predictions.json"
            dataset_path.write_text(json.dumps(dataset), encoding="utf-8")
            predictions_path.write_text(json.dumps(predictions), encoding="utf-8")
            output = io.StringIO()
            call_command(
                "evaluate_nlp", dataset=str(dataset_path),
                predictions=str(predictions_path), stdout=output,
            )
        report = json.loads(output.getvalue())
        self.assertEqual(report["extraction_f1"], 1.0)
        self.assertEqual(report["provider_requests"], 0)

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "ENABLED": False})
    def test_live_state_preserves_partial_failure_and_resume_skips_completed(self):
        dataset = [
            {"id": "one", "input": "one", "context": "worker", "expected": {"skills": []}},
            {"id": "two", "input": "two", "context": "worker", "expected": {"skills": []}},
        ]
        successful = {
            "provider_error": None,
            "extracted_skills": [], "extracted_occupations": [],
            "local_skill_suggestions": [], "esco_skill_suggestions": [],
            "negated_skills": [], "unresolved_terms": [],
        }

        class FakeLiveProvider:
            calls = 0

            def __init__(self, *, request_budget, **kwargs):
                self.request_budget = request_budget
                self.logs = []

            def telemetry(self):
                return {"attempts": len(self.logs), "attempt_log": self.logs}

        def fake_analyze(text, *, provider, **kwargs):
            FakeLiveProvider.calls += 1
            provider.request_budget.record_attempt()
            provider.logs.append({
                "operation": "extraction", "retry_index": 0, "success": text == "one",
                "latency_ms": 1, "usage": {"input_tokens": 2, "output_tokens": 1, "total_tokens": 3},
            })
            if text == "two":
                return {"provider_error": "quota_exhausted"}
            return successful

        with tempfile.TemporaryDirectory() as directory:
            dataset_path = Path(directory) / "dataset.json"
            state_path = Path(directory) / "state.json"
            dataset_path.write_text(json.dumps(dataset), encoding="utf-8")
            with patch(
                "taxonomy.management.commands.evaluate_nlp.GeminiProvider", FakeLiveProvider
            ), patch(
                "taxonomy.management.commands.evaluate_nlp.analyze_occupational_text", fake_analyze
            ):
                call_command(
                    "evaluate_nlp", live=True, dataset=str(dataset_path),
                    state=str(state_path), request_budget=2, stdout=io.StringIO(),
                )
                state = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(state["records"]["one"]["status"], "completed")
                self.assertEqual(state["records"]["two"]["status"], "error")
                FakeLiveProvider.calls = 0
                call_command(
                    "evaluate_nlp", live=True, dataset=str(dataset_path),
                    state=str(state_path), sample_ids=["one"],
                    request_budget=2, stdout=io.StringIO(),
                )
        self.assertEqual(FakeLiveProvider.calls, 0)


class OccupationalTextAPITests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="nlp-user", phone_number="9800000099", role="WORKER"
        )
        self.client.force_authenticate(self.user)

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "ENABLED": False, "API_KEY": ""})
    def test_disabled_provider_returns_graceful_manual_result(self):
        response = self.client.post(
            "/api/taxonomy/analyze-occupational-text/",
            {"text": "unknown occupational phrase", "context": "worker"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["provider_error"], "feature_disabled")
        self.assertTrue(response.data["requires_confirmation"])

    def test_personal_contact_data_is_rejected_before_provider(self):
        response = self.client.post(
            "/api/taxonomy/analyze-occupational-text/",
            {"text": "Call me at 9812345678, I am a cook", "context": "worker"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("phone", str(response.data).lower())

    def test_authentication_is_required(self):
        self.client.force_authenticate(user=None)
        response = self.client.post(
            "/api/taxonomy/analyze-occupational-text/",
            {"text": "I am a cook", "context": "worker"}, format="json",
        )
        self.assertEqual(response.status_code, 401)
