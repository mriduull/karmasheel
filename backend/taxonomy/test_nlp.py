import io
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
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
    PersistentEvaluationQuota,
    GeminiResponseError,
    GeminiTimeoutError,
    GeminiUnavailableError,
    PersistentCircuitBreaker,
)
from taxonomy.management.commands.evaluate_nlp import (
    DEFAULT_DATASET,
    build_report,
    select_samples,
    validate_or_upgrade_state,
)
from taxonomy.management.commands.diagnose_gemini import PromptJsonExtraction
from taxonomy.management.commands.progress_gemini_schema import (
    ClassifiedExtraction,
    ExperienceExtraction,
    PhraseArrays,
    SAMPLES,
    STAGES,
    digest,
    semantic_assertions,
)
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
    CandidateSelectionBatch,
    BoundedCandidateSelection,
    ExtractedOccupation,
    ExtractedSkill,
    MultilingualExtraction,
    PROVIDER_EXTRACTION_SCHEMA,
)
from taxonomy.nlp_services import analyze_occupational_text


ENABLED_CONFIG = {
    "ENABLED": True,
    "API_KEY": "test-only-key",
    "MODEL": "gemini-4-hydrogen",
    "THINKING_LEVEL": "low",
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

    def disambiguate_batch(self, requests, *, context):
        return CandidateSelectionBatch(selections=[
            BoundedCandidateSelection(
                request_key=request["request_key"],
                selected_identifier=self.selection.selected_identifier,
                relation=self.selection.relation,
                rationale=self.selection.rationale,
            ) for request in requests
        ])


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

    def test_transient_failure_is_not_retried_when_default_is_zero(self):
        class Unavailable(Exception):
            code = 503

        interactions = FakeInteractions(error=Unavailable())
        provider = GeminiProvider(
            config={**ENABLED_CONFIG, "MAX_RETRIES": 0}, client=FakeClient(interactions)
        )
        with self.assertRaises(Exception):
            provider.extract("synthetic", context="worker")
        self.assertEqual(interactions.calls, 1)

    def test_shared_quota_ledger_is_used_across_provider_instances(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                **ENABLED_CONFIG, "MAX_RETRIES": 0, "REQUESTS_PER_DAY": 1,
                "QUOTA_LEDGER_PATH": str(Path(directory) / "quota.json"),
                "MINIMUM_ATTEMPT_INTERVAL_SECONDS": 0,
            }
            output = MultilingualExtraction(language="en").model_dump_json()
            GeminiProvider(config=config, client=FakeClient(FakeInteractions(output=output))).extract("one", context="worker")
            with self.assertRaises(GeminiQuotaError):
                GeminiProvider(config=config, client=FakeClient(FakeInteractions(output=output))).extract("two", context="worker")

    def test_circuit_breaker_opens_half_opens_once_and_resets(self):
        with tempfile.TemporaryDirectory() as directory:
            clock = [100.0]
            breaker = PersistentCircuitBreaker(
                Path(directory) / "breaker.json", failure_threshold=2,
                cooldown_seconds=180, now=lambda: clock[0],
            )
            breaker.transient_failure()
            breaker.transient_failure()
            with self.assertRaises(GeminiUnavailableError):
                breaker.acquire()
            clock[0] = 281.0
            probe = breaker.acquire()
            self.assertEqual(probe.state, "half_open")
            with self.assertRaises(GeminiUnavailableError):
                breaker.acquire()
            breaker.success(probe.probe_id)
            self.assertEqual(breaker.acquire().state, "closed")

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
        self.assertEqual(
            interactions.kwargs[0]["generation_config"], {"thinking_level": "low"}
        )
        self.assertEqual(provider.telemetry()["attempts"], 1)
        self.assertEqual(provider.telemetry()["total_tokens"], 25)
        sent = interactions.kwargs[0]["response_format"]["schema"]
        self.assertEqual(sent, PROVIDER_EXTRACTION_SCHEMA)
        self.assertNotIn("$defs", sent)
        self.assertEqual(
            sent["properties"]["skills"]["items"]["required"],
            ["phrase", "normalized_english", "requirement", "evidence", "negated"],
        )

    def test_compact_provider_schema_still_passes_strict_internal_validation(self):
        payload = {
            "language": "en",
            "occupations": [{"phrase": "electrician", "normalized_english": "electrician", "explicit": True}],
            "skills": [{"phrase": "not wiring", "normalized_english": "house wiring", "requirement": "preferred", "evidence": "explicit", "negated": True}],
            "experience": [], "qualifications": [], "unresolved_terms": [],
        }
        interactions = FakeInteractions(output=json.dumps(payload))
        result = GeminiProvider(config=ENABLED_CONFIG, client=FakeClient(interactions)).extract("synthetic", context="worker")
        self.assertTrue(result.skills[0].negated)
        self.assertEqual(result.skills[0].requirement, "preferred")

    def test_http_error_details_are_preserved_without_prompt_or_secret(self):
        class BadRequest(Exception):
            code = 400
            status = "INVALID_ARGUMENT"
            message = "Invalid API key=secret-key for private synthetic prompt"
            details = [{"fieldViolations": [{"field": "response_format.schema", "description": "private synthetic prompt is too complex"}]}]

        interactions = FakeInteractions(error=BadRequest())
        provider = GeminiProvider(config={**ENABLED_CONFIG, "MAX_RETRIES": 0}, client=FakeClient(interactions))
        with self.assertRaises(Exception):
            provider.extract("private synthetic prompt", context="worker")
        diagnostic = provider.telemetry()["attempt_log"][0]["provider_error"]
        rendered = json.dumps(diagnostic)
        self.assertEqual(diagnostic["code"], 400)
        self.assertEqual(diagnostic["status"], "INVALID_ARGUMENT")
        self.assertEqual(diagnostic["field_violations"][0]["field"], "response_format.schema")
        self.assertNotIn("secret-key", rendered)
        self.assertNotIn("private synthetic prompt", rendered)

    def test_current_run_budget_stops_before_second_outbound(self):
        output = MultilingualExtraction(language="en").model_dump_json()
        interactions = FakeInteractions(output=output)
        budget = GeminiRequestBudget(15, initial_attempts=7, max_run_attempts=1)
        provider = GeminiProvider(config=ENABLED_CONFIG, client=FakeClient(interactions), request_budget=budget)
        provider.extract("synthetic", context="worker")
        with self.assertRaises(GeminiRequestBudgetError):
            provider.extract("synthetic", context="worker")
        self.assertEqual(interactions.calls, 1)
        self.assertEqual(budget.attempts, 8)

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

    def test_lifetime_budget_can_span_multiple_daily_windows(self):
        budget = GeminiRequestBudget(150, initial_attempts=15)
        self.assertEqual(budget.max_attempts, 150)
        self.assertEqual(budget.attempts, 15)

    def test_persistent_daily_quota_is_shared_and_resets_at_pacific_midnight(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "quota.json"
            before_reset = datetime(2026, 12, 17, 7, 59, tzinfo=timezone.utc)
            first = PersistentEvaluationQuota(
                path, daily_limit=1, rpm_limit=4, minimum_interval_seconds=0,
                now=lambda: before_reset,
            )
            first.claim_attempt()
            second = PersistentEvaluationQuota(
                path, daily_limit=1, rpm_limit=4, minimum_interval_seconds=0,
                now=lambda: before_reset + timedelta(seconds=1),
            )
            with self.assertRaises(GeminiQuotaError):
                second.claim_attempt()
            after_reset = PersistentEvaluationQuota(
                path, daily_limit=1, rpm_limit=4, minimum_interval_seconds=0,
                now=lambda: datetime(2026, 12, 17, 8, 1, tzinfo=timezone.utc),
            )
            snapshot = after_reset.claim_attempt()
        self.assertEqual(snapshot["daily_consumed"], 1)

    def test_http_503_retries_are_counted_and_bounded(self):
        class Unavailable(Exception):
            status_code = 503

        interactions = FakeInteractions(error=Unavailable())
        budget = GeminiRequestBudget(3)
        provider = GeminiProvider(
            config={**ENABLED_CONFIG, "MAX_RETRIES": 2},
            client=FakeClient(interactions), request_budget=budget,
        )
        with patch("taxonomy.gemini_provider.time.sleep"):
            with self.assertRaisesRegex(Exception, "failed"):
                provider.extract("I cook", context="worker")
        self.assertEqual(interactions.calls, 3)
        self.assertEqual(budget.attempts, 3)

    def test_legacy_attempts_keep_their_historical_daily_window(self):
        with tempfile.TemporaryDirectory() as directory:
            now = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)
            quota = PersistentEvaluationQuota(
                Path(directory) / "quota.json", daily_limit=15, rpm_limit=4,
                minimum_interval_seconds=15.1, now=lambda: now,
            )
            quota.import_legacy_attempts(
                3, occurred_at=datetime(2026, 12, 17, 5, 54, tzinfo=timezone.utc)
            )
            snapshot = quota.snapshot()
        self.assertEqual(snapshot["daily_consumed"], 0)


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

    def test_actual_diagnostic_action_phrase_maps_to_canonical_house_wiring(self):
        extraction = self.extraction(
            "en", phrase="install house wiring", normalized="install house wiring"
        )
        result = analyze_occupational_text(
            "I work as an electrician and install house wiring.",
            provider=FakeProvider(extraction),
        )
        match = result["local_skill_suggestions"][0]
        self.assertEqual(match["name"], "House wiring")
        self.assertEqual(match["method"], "exact_action_phrase")

    def test_negated_diagnostic_action_phrase_is_not_canonically_selected(self):
        extraction = self.extraction(
            "en", phrase="install house wiring", normalized="install house wiring",
            negated=True,
        )
        result = analyze_occupational_text(
            "I do not install house wiring.", provider=FakeProvider(extraction)
        )
        self.assertEqual(result["local_skill_suggestions"], [])

    def test_required_and_preferred_distinctions_survive(self):
        extraction = MultilingualExtraction(language="en", skills=[
            ExtractedSkill(phrase="house wiring", normalized_english="house wiring", requirement="required", evidence="explicit"),
            ExtractedSkill(phrase="wire homes", normalized_english="wire homes", requirement="preferred", evidence="explicit"),
        ])
        result = analyze_occupational_text("Required house wiring; wire homes preferred", provider=FakeProvider(extraction))
        self.assertEqual(result["local_skill_suggestions"][0]["requirement"], "required")
        self.assertEqual(result["esco_skill_suggestions"][0]["requirement"], "preferred")

    def test_fabricated_identifier_is_rejected(self):
        EscoSkill.objects.create(
            release=self.esco_skill.release,
            concept_uri="http://example.test/skill/other-wiring",
            preferred_label="wiring systems", skill_type="skill/competence", status="released",
        )
        extraction = self.extraction("en", phrase="wiring buildings", normalized="wiring")
        selection = CandidateSelection(
            selected_identifier="http://fabricated.invalid/skill", relation="equivalent", rationale="bad"
        )
        result = analyze_occupational_text(
            "wiring buildings", provider=FakeProvider(extraction, selection)
        )
        self.assertEqual(result["esco_skill_suggestions"], [])
        self.assertEqual(result["unresolved_terms"], ["wiring buildings"])

    def test_ambiguous_terms_are_bundled_into_one_call(self):
        other_skill = EscoSkill.objects.create(
            release=self.esco_skill.release,
            concept_uri="http://example.test/skill/other-wiring-2",
            preferred_label="wiring maintenance", skill_type="skill/competence", status="released",
        )
        extraction = MultilingualExtraction(
            language="en",
            skills=[ExtractedSkill(
                phrase="wiring work", normalized_english="wiring",
                requirement="claimed", evidence="explicit",
            )],
            occupations=[ExtractedOccupation(
                phrase="electric work", normalized_english="electric", explicit=True,
            )],
        )

        class CountingProvider(FakeProvider):
            batch_calls = 0

            def disambiguate_batch(self, requests, *, context):
                self.batch_calls += 1
                return CandidateSelectionBatch(selections=[
                    BoundedCandidateSelection(
                        request_key=request["request_key"],
                        selected_identifier=(
                            self_outer.esco_skill.concept_uri
                            if request["kind"] == "skill" else self_outer.occupation.concept_uri
                        ),
                        relation="equivalent", rationale="bounded",
                    ) for request in requests
                ])

        self_outer = self
        provider = CountingProvider(extraction)
        result = analyze_occupational_text("synthetic wiring and electric work", provider=provider)
        self.assertEqual(provider.batch_calls, 1)
        self.assertLessEqual(provider.batch_calls + 1, 2)
        self.assertEqual(result["esco_skill_suggestions"][0]["concept_uri"], self.esco_skill.concept_uri)
        self.assertNotEqual(other_skill.concept_uri, result["esco_skill_suggestions"][0]["concept_uri"])

    def test_exact_local_match_avoids_disambiguation(self):
        class CountingProvider(FakeProvider):
            batch_calls = 0

            def disambiguate_batch(self, requests, *, context):
                self.batch_calls += 1
                return CandidateSelectionBatch(selections=[])

        provider = CountingProvider(self.extraction("en"))
        analyze_occupational_text("house wiring", provider=provider)
        self.assertEqual(provider.batch_calls, 0)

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

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "MAX_RETRIES": 0})
    def test_progression_requires_explicit_budget_and_completed_predecessor(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "progression.json"
            quota = Path(directory) / "quota.json"
            with self.assertRaisesRegex(CommandError, "explicitly authorized"):
                call_command(
                    "progress_gemini_schema", stage="B_arrays", state=str(state),
                    quota_state=str(quota), authorize_progression_budget=8,
                    stdout=io.StringIO(),
                )
            with self.assertRaisesRegex(CommandError, "Predecessor B_arrays"):
                call_command(
                    "progress_gemini_schema", stage="C_phrases_language", state=str(state),
                    quota_state=str(quota), authorize_progression_budget=9,
                    stdout=io.StringIO(),
                )
            persisted = json.loads(state.read_text())
            self.assertEqual(persisted["request_attempts_total"], 0)
            self.assertEqual(persisted["stages"]["A_verified_scalar"]["status"], "externally_verified")

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "MAX_RETRIES": 0})
    def test_budget_extension_requires_authorization_and_preserves_all_evidence(self):
        stage_c = {
            "stage": "C_phrases_language", "predecessor": "B_arrays",
            "prompt_hash": digest(STAGES["C_phrases_language"]["prompt"]),
            "schema_hash": digest(STAGES["C_phrases_language"]["schema"]),
            "status": "inconclusive", "http_status": 503,
            "synthetic_input": SAMPLES["C_phrases_language"]["text"],
            "reserved_attempt_number": 4,
        }
        payload = {
            "version": 1, "model": "gemini-4-hydrogen", "thinking_level": "low",
            "lifetime_request_ceiling": 9, "request_attempts_total": 4,
            "stages": {"A_verified_scalar": {"status": "externally_verified"},
                       "B_arrays": {"status": "completed", "proof": "unchanged"},
                       "C_phrases_language": stage_c},
            "stage_attempt_history": {"C_phrases_language": [{"status": "inconclusive", "attempt": 2}]},
            "stage_definition_transitions": [{"stage": "C_phrases_language", "preserved_request_attempts": 2}],
            "recovery_events": [{"action": "explicit_uncertain_retry", "preserved_request_attempts": 3}],
        }
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"; state.write_text(json.dumps(payload))
            original = state.read_bytes()
            quota = Path(directory) / "quota.json"
            with self.assertRaisesRegex(CommandError, "--authorize-budget-extension"):
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=15,
                             stdout=io.StringIO())
            self.assertEqual(state.read_bytes(), original)
            with patch("taxonomy.management.commands.progress_gemini_schema.GeminiProvider._request") as request:
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=15,
                             authorize_budget_extension=True,
                             budget_extension_reason="Controlled high-demand retries",
                             stdout=io.StringIO())
                request.assert_not_called()
            extended = json.loads(state.read_text())
        self.assertEqual(extended["lifetime_request_ceiling"], 15)
        self.assertEqual(extended["request_attempts_total"], 4)
        self.assertEqual(extended["stages"], payload["stages"])
        self.assertEqual(extended["stage_attempt_history"], payload["stage_attempt_history"])
        self.assertEqual(extended["stage_definition_transitions"], payload["stage_definition_transitions"])
        self.assertEqual(extended["recovery_events"], payload["recovery_events"])
        extension = extended["budget_extensions"][0]
        self.assertEqual(extension["previous_ceiling"], 9)
        self.assertEqual(extension["new_ceiling"], 15)
        self.assertEqual(extension["preserved_request_attempts"], 4)
        self.assertEqual(extension["reason"], "Controlled high-demand retries")
        self.assertIn("extended_at", extension)

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "MAX_RETRIES": 0})
    def test_terminal_retry_is_explicit_and_consumes_exactly_one_extended_attempt(self):
        terminal = {
            "stage": "C_phrases_language", "predecessor": "B_arrays",
            "prompt_hash": digest(STAGES["C_phrases_language"]["prompt"]),
            "schema_hash": digest(STAGES["C_phrases_language"]["schema"]),
            "status": "inconclusive", "http_status": 503,
            "synthetic_input": SAMPLES["C_phrases_language"]["text"],
            "reserved_attempt_number": 4,
        }
        payload = {
            "version": 1, "model": "gemini-4-hydrogen", "thinking_level": "low",
            "lifetime_request_ceiling": 15, "request_attempts_total": 4,
            "budget_extensions": [{"previous_ceiling": 9, "new_ceiling": 15,
                                    "reason": "test", "preserved_request_attempts": 4}],
            "stages": {"A_verified_scalar": {"status": "externally_verified"},
                       "B_arrays": {"status": "completed"}, "C_phrases_language": terminal},
        }
        result = PhraseArrays.model_validate({
            "language": "ne-romanized",
            "occupations": [{"phrase": "plumber", "normalized_english": "plumber", "explicit": True}],
            "skills": [
                {"phrase": "pipe fitting", "normalized_english": "pipe fitting"},
                {"phrase": "leakage", "normalized_english": "repair faucet leakage"},
                {"phrase": "sanitary fitting", "normalized_english": "sanitary fitting"},
            ],
        })
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"; state.write_text(json.dumps(payload))
            quota = Path(directory) / "quota.json"
            with patch("taxonomy.management.commands.progress_gemini_schema.GeminiProvider._request") as request:
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=15,
                             stdout=io.StringIO())
                request.assert_not_called()
            interactions = FakeInteractions(output=result.model_dump_json())
            with patch("taxonomy.gemini_provider.GeminiProvider._get_client", return_value=FakeClient(interactions)):
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=15,
                             authorize_terminal_retry=True, stdout=io.StringIO())
            retried = json.loads(state.read_text())
            quota_data = json.loads(quota.read_text())
        self.assertEqual(interactions.calls, 1)
        self.assertEqual(retried["request_attempts_total"], 5)
        self.assertEqual(retried["lifetime_request_ceiling"], 15)
        self.assertEqual(retried["stages"]["C_phrases_language"]["status"], "completed")
        self.assertEqual(retried["stage_attempt_history"]["C_phrases_language"][0], terminal)
        self.assertEqual(retried["recovery_events"][0]["action"], "explicit_terminal_retry")
        self.assertEqual(len(quota_data["attempts"]), 1)

    def test_revised_progression_uses_distinct_multilingual_occupations(self):
        expected = {
            "C_phrases_language": "plumber",
            "D_classification_negation": "mason",
            "E_experience_nullable": "carpenter",
            "F_complete_compact": "motorcycle mechanic",
            "G_production_prompt": "cook",
            "H_production_disambiguation": "welder",
        }
        prompts = []
        for stage, occupation in expected.items():
            self.assertIn(occupation, SAMPLES[stage]["occupation"])
            self.assertIn(SAMPLES[stage]["text"], STAGES[stage]["prompt"])
            prompts.append(STAGES[stage]["prompt"])
        self.assertEqual(len(prompts), len(set(prompts)))

    def test_multilingual_stage_semantics_cover_negation_experience_and_classification(self):
        c = PhraseArrays.model_validate({
            "language": "ne-romanized",
            "occupations": [{"phrase": "plumber", "normalized_english": "plumber", "explicit": True}],
            "skills": [
                {"phrase": "pipe fitting", "normalized_english": "pipe fitting"},
                {"phrase": "dhara leakage", "normalized_english": "repair faucet leakage"},
                {"phrase": "sanitary fitting", "normalized_english": "sanitary fitting"},
            ],
        })
        self.assertTrue(semantic_assertions("C_phrases_language", c)["passed"])
        d = ClassifiedExtraction.model_validate({
            "language": "mixed",
            "occupations": [{"phrase": "काम", "normalized_english": "mason", "explicit": False}],
            "skills": [
                {"phrase": "इँटा लगाउने", "normalized_english": "bricklaying", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "plaster", "normalized_english": "plastering", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "Tile fitting आउँदैन", "normalized_english": "tile fitting", "requirement": "claimed", "evidence": "explicit", "negated": True},
            ],
        })
        assertions = semantic_assertions("D_classification_negation", d)
        self.assertTrue(assertions["negated_skills_preserved"])
        self.assertTrue(assertions["negated_skills_not_positive"])
        self.assertTrue(assertions["passed"])
        e = ExperienceExtraction.model_validate({
            "language": "mixed",
            "occupations": [{"phrase": "furniture banaudai", "normalized_english": "carpenter", "explicit": False}],
            "skills": [
                {"phrase": "furniture", "normalized_english": "make furniture", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "काठ काट्ने", "normalized_english": "cut wood", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "door fitting", "normalized_english": "door fitting", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "polishing", "normalized_english": "polishing", "requirement": "claimed", "evidence": "explicit", "negated": False},
            ],
            "experience": [{"phrase": "4 barsa", "years": 4, "explicit": True}],
        })
        self.assertTrue(semantic_assertions("E_experience_nullable", e)["passed"])

    def test_complete_stage_semantics_cover_qualification_and_job_requirements(self):
        f = MultilingualExtraction.model_validate({
            "language": "mixed",
            "occupations": [{"phrase": "bike servicing", "normalized_english": "motorcycle mechanic", "explicit": False}],
            "skills": [
                {"phrase": "engine kholna", "normalized_english": "repair motorcycle engine", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "carburetor clean", "normalized_english": "clean carburetor", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "brake shoe change", "normalized_english": "replace brake shoe", "requirement": "claimed", "evidence": "explicit", "negated": False},
                {"phrase": "EFI tuning aaudaina", "normalized_english": "EFI tuning", "requirement": "claimed", "evidence": "explicit", "negated": True},
            ],
            "experience": [],
            "qualifications": [{"phrase": "CTEVT motorcycle servicing training", "explicit": True}],
            "unresolved_terms": [],
        })
        self.assertTrue(semantic_assertions("F_complete_compact", f)["passed"])
        g = MultilingualExtraction.model_validate({
            "language": "mixed",
            "occupations": [{"phrase": "cook चाहियो", "normalized_english": "cook", "explicit": True}],
            "skills": [
                {"phrase": "Momo banauna", "normalized_english": "make momo", "requirement": "required", "evidence": "explicit", "negated": False},
                {"phrase": "Nepali khana pakauna", "normalized_english": "cook Nepali cuisine", "requirement": "required", "evidence": "explicit", "negated": False},
                {"phrase": "Tandoor experience", "normalized_english": "tandoor cooking", "requirement": "preferred", "evidence": "explicit", "negated": False},
            ],
            "experience": [{"phrase": "कम्तीमा २ वर्ष", "years": 2, "explicit": True}],
            "qualifications": [], "unresolved_terms": [],
        })
        assertions = semantic_assertions("G_production_prompt", g)
        self.assertTrue(assertions["required_skills_correct"])
        self.assertTrue(assertions["preferred_skills_correct"])
        self.assertTrue(assertions["passed"])
        h = CandidateSelectionBatch.model_validate({"selections": [
            {"request_key": "skill-arc-welding", "selected_identifier": "local-skill:49", "relation": "equivalent", "rationale": "exact local skill"},
            {"request_key": "occupation-welder", "selected_identifier": "http://data.europa.eu/esco/occupation/7aedaa07-3884-4c5b-88f9-80997b2aa54b", "relation": "equivalent", "rationale": "best occupation"},
        ]})
        self.assertTrue(semantic_assertions("H_production_disambiguation", h)["passed"])

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "MAX_RETRIES": 0})
    def test_stage_transition_archives_inconclusive_evidence_and_preserves_budget(self):
        old = {
            "stage": "C_phrases_language", "predecessor": "B_arrays",
            "prompt_hash": "old-prompt", "schema_hash": "old-schema",
            "serialized_request": {"input": "old exact input"},
            "status": "inconclusive", "http_status": 503,
        }
        state_payload = {
            "version": 1, "model": "gemini-4-hydrogen", "thinking_level": "low",
            "lifetime_request_ceiling": 9, "request_attempts_total": 2,
            "stages": {
                "A_verified_scalar": {"status": "externally_verified"},
                "B_arrays": {"status": "completed"},
                "C_phrases_language": old,
            },
        }
        result = PhraseArrays.model_validate({
            "language": "ne-romanized",
            "occupations": [{"phrase": "plumber", "normalized_english": "plumber", "explicit": True}],
            "skills": [
                {"phrase": "pipe fitting", "normalized_english": "pipe fitting"},
                {"phrase": "leakage", "normalized_english": "repair faucet leakage"},
                {"phrase": "sanitary fitting", "normalized_english": "sanitary fitting"},
            ],
        })
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"
            state.write_text(json.dumps(state_payload), encoding="utf-8")
            with patch("taxonomy.management.commands.progress_gemini_schema.GeminiProvider._request", return_value=result) as request:
                call_command(
                    "progress_gemini_schema", stage="C_phrases_language",
                    state=str(state), quota_state=str(Path(directory) / "quota.json"),
                    authorize_progression_budget=9, authorize_stage_transition=True,
                    stdout=io.StringIO(),
                )
            request.assert_called_once()
            persisted = json.loads(state.read_text())
        self.assertEqual(persisted["stage_attempt_history"]["C_phrases_language"][0], old)
        self.assertEqual(persisted["request_attempts_total"], 2)
        self.assertEqual(persisted["stage_definition_transitions"][0]["preserved_request_attempts"], 2)
        self.assertEqual(persisted["stages"]["A_verified_scalar"], state_payload["stages"]["A_verified_scalar"])
        self.assertEqual(persisted["stages"]["B_arrays"], state_payload["stages"]["B_arrays"])

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "MAX_RETRIES": 0})
    def test_unstarted_running_stage_requires_explicit_resume_and_invokes_once(self):
        result = PhraseArrays.model_validate({
            "language": "ne-romanized",
            "occupations": [{"phrase": "plumber", "normalized_english": "plumber", "explicit": True}],
            "skills": [
                {"phrase": "pipe fitting", "normalized_english": "pipe fitting"},
                {"phrase": "leakage", "normalized_english": "repair faucet leakage"},
                {"phrase": "sanitary fitting", "normalized_english": "sanitary fitting"},
            ],
        })
        record = {
            "stage": "C_phrases_language", "predecessor": "B_arrays",
            "prompt_hash": digest(STAGES["C_phrases_language"]["prompt"]),
            "schema_hash": digest(STAGES["C_phrases_language"]["schema"]),
            "status": "running", "attempts_at_start": 2,
            "reservation_state": "unreserved", "transmission_state": "not_started",
        }
        state_payload = {
            "version": 1, "model": "gemini-4-hydrogen", "thinking_level": "low",
            "lifetime_request_ceiling": 9, "request_attempts_total": 2,
            "stages": {"A_verified_scalar": {"status": "externally_verified"},
                       "B_arrays": {"status": "completed"}, "C_phrases_language": record},
        }
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"; state.write_text(json.dumps(state_payload))
            quota = Path(directory) / "quota.json"
            with self.assertRaisesRegex(CommandError, "--resume-unstarted"):
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=9, stdout=io.StringIO())
            interactions = FakeInteractions(output=result.model_dump_json())
            with patch("taxonomy.gemini_provider.GeminiProvider._get_client", return_value=FakeClient(interactions)):
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=9,
                             resume_unstarted=True, stdout=io.StringIO())
            persisted = json.loads(state.read_text())
            quota_data = json.loads(quota.read_text())
        self.assertEqual(interactions.calls, 1)
        self.assertEqual(persisted["stages"]["C_phrases_language"]["status"], "completed")
        self.assertEqual(persisted["request_attempts_total"], 3)
        self.assertEqual(len(quota_data["attempts"]), 1)

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "MAX_RETRIES": 0})
    def test_uncertain_running_stage_never_resends_without_explicit_authorization(self):
        record = {
            "stage": "C_phrases_language", "predecessor": "B_arrays",
            "prompt_hash": digest(STAGES["C_phrases_language"]["prompt"]),
            "schema_hash": digest(STAGES["C_phrases_language"]["schema"]),
            "status": "running", "attempts_at_start": 2,
            "reservation_state": "reserved", "transmission_state": "started",
            "reserved_attempt_number": 3,
        }
        payload = {
            "version": 1, "model": "gemini-4-hydrogen", "thinking_level": "low",
            "lifetime_request_ceiling": 9, "request_attempts_total": 3,
            "stages": {"A_verified_scalar": {"status": "externally_verified"},
                       "B_arrays": {"status": "completed"}, "C_phrases_language": record},
        }
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"; state.write_text(json.dumps(payload))
            quota = Path(directory) / "quota.json"
            with patch("taxonomy.management.commands.progress_gemini_schema.GeminiProvider._request") as request:
                with self.assertRaisesRegex(CommandError, "will not be resent automatically"):
                    call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                                 quota_state=str(quota), authorize_progression_budget=9, stdout=io.StringIO())
                request.assert_not_called()
            self.assertEqual(json.loads(state.read_text())["request_attempts_total"], 3)
            result = PhraseArrays.model_validate({
                "language": "ne-romanized",
                "occupations": [{"phrase": "plumber", "normalized_english": "plumber", "explicit": True}],
                "skills": [
                    {"phrase": "pipe fitting", "normalized_english": "pipe fitting"},
                    {"phrase": "leakage", "normalized_english": "repair faucet leakage"},
                    {"phrase": "sanitary fitting", "normalized_english": "sanitary fitting"},
                ],
            })
            interactions = FakeInteractions(output=result.model_dump_json())
            with patch("taxonomy.gemini_provider.GeminiProvider._get_client", return_value=FakeClient(interactions)):
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=9,
                             authorize_uncertain_retry=True, stdout=io.StringIO())
            recovered = json.loads(state.read_text())
        self.assertEqual(interactions.calls, 1)
        self.assertEqual(recovered["request_attempts_total"], 4)
        self.assertEqual(recovered["stages"]["C_phrases_language"]["status"], "completed")
        self.assertEqual(recovered["stage_attempt_history"]["C_phrases_language"][0], record)
        self.assertEqual(recovered["recovery_events"][0]["preserved_request_attempts"], 3)

    @override_settings(GEMINI_NLP={**ENABLED_CONFIG, "MAX_RETRIES": 0})
    def test_http_503_is_terminally_persisted_after_one_reserved_attempt(self):
        class Unavailable(Exception):
            code = 503
            message = "synthetic high demand"

        payload = {
            "version": 1, "model": "gemini-4-hydrogen", "thinking_level": "low",
            "lifetime_request_ceiling": 9, "request_attempts_total": 0,
            "stages": {"A_verified_scalar": {"status": "externally_verified"},
                       "B_arrays": {"status": "completed"}},
        }
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"; state.write_text(json.dumps(payload))
            quota = Path(directory) / "quota.json"
            interactions = FakeInteractions(error=Unavailable())
            with patch("taxonomy.gemini_provider.GeminiProvider._get_client", return_value=FakeClient(interactions)):
                call_command("progress_gemini_schema", stage="C_phrases_language", state=str(state),
                             quota_state=str(quota), authorize_progression_budget=9, stdout=io.StringIO())
            persisted = json.loads(state.read_text())
        record = persisted["stages"]["C_phrases_language"]
        self.assertEqual(interactions.calls, 1)
        self.assertEqual(record["status"], "inconclusive")
        self.assertEqual(record["http_status"], 503)
        self.assertEqual(record["reserved_attempt_number"], 1)
        self.assertEqual(record["transmission_state"], "started")
        self.assertEqual(persisted["request_attempts_total"], 1)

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

    def test_duplicate_explicit_sample_is_rejected(self):
        samples = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
        with self.assertRaises(CommandError):
            select_samples(samples, sample_ids=["en-01", "en-01"], representative=False, limit=None)

    @override_settings(NLP_PROVIDER="gemini")
    def test_state_is_bound_to_dataset_hash(self):
        dataset = [{"id": "one", "input": "cook", "expected": {"skills": []}}]
        with tempfile.TemporaryDirectory() as directory:
            dataset_path = Path(directory) / "dataset.json"
            predictions_path = Path(directory) / "predictions.json"
            state_path = Path(directory) / "state.json"
            dataset_path.write_text(json.dumps(dataset), encoding="utf-8")
            predictions_path.write_text("{}", encoding="utf-8")
            state_path.write_text(json.dumps({
                "version": 2, "dataset": str(dataset_path.resolve()), "dataset_hash": "wrong",
                "model_id": ENABLED_CONFIG["MODEL"], "evaluation_config_hash": "wrong",
                "lifetime_request_ceiling": 15, "request_attempts_total": 0, "records": {},
            }), encoding="utf-8")
            with self.assertRaisesRegex(CommandError, "dataset_hash"):
                call_command("evaluate_nlp", dataset=str(dataset_path), predictions=str(predictions_path),
                             state=str(state_path), stdout=io.StringIO())

    def test_config_transition_is_explicit_auditable_and_preserves_attempts(self):
        state = {
            "version": 2, "dataset": str(DEFAULT_DATASET.resolve()), "dataset_hash": "dataset",
            "model_id": "gemini-4-hydrogen", "evaluation_config_hash": "old-hash",
            "lifetime_request_ceiling": 15, "request_attempts_total": 6,
            "records": {"en-01": {"status": "completed", "prediction": {}}},
        }
        kwargs = {
            "dataset_path": DEFAULT_DATASET.resolve(), "dataset_hash": "dataset",
            "model_id": "gemini-4-hydrogen", "config_hash": "new-hash",
            "lifetime_budget": 15, "thinking_level": "low",
        }
        with self.assertRaisesRegex(CommandError, "evaluation_config_hash"):
            validate_or_upgrade_state(dict(state), **kwargs)
        transitioned = validate_or_upgrade_state(
            json.loads(json.dumps(state)), allow_config_transition=True, **kwargs
        )
        self.assertEqual(transitioned["request_attempts_total"], 6)
        self.assertEqual(transitioned["evaluation_config_hash"], "new-hash")
        self.assertEqual(transitioned["configuration_history"][0]["from_hash"], "old-hash")
        self.assertTrue(transitioned["records"]["en-01"]["excluded_from_current_metrics"])

    def test_legacy_smoke_state_upgrade_preserves_attempts_and_records(self):
        state = {
            "version": 1, "dataset": str(DEFAULT_DATASET.resolve()), "request_budget": 15,
            "request_attempts_total": 3,
            "records": {"en-01": {"status": "error", "telemetry": {"attempts": 3}}},
        }
        upgraded = validate_or_upgrade_state(
            state, dataset_path=DEFAULT_DATASET.resolve(), dataset_hash="dataset-hash",
            model_id="gemini-4-hydrogen", config_hash="config-hash", lifetime_budget=15,
        )
        self.assertEqual(upgraded["request_attempts_total"], 3)
        self.assertEqual(upgraded["records"]["en-01"]["telemetry"]["attempts"], 3)

    def test_provider_failures_are_excluded_from_accuracy_and_missing_tokens_stay_unavailable(self):
        samples = [
            {"id": "ok", "language": "en", "expected": {"skills": ["cooking"], "occupations": ["cook"]}},
            {"id": "failed", "language": "ne", "expected": {"skills": ["wiring"], "occupations": ["electrician"]}},
        ]
        records = {
            "ok": {"status": "completed", "latency_ms": 1, "telemetry": {"attempts": 1, "token_metadata_available": False},
                   "prediction": {"skills": ["cooking"], "occupations": ["cook"]}},
            "failed": {"status": "error", "error": "provider_error", "latency_ms": 2},
        }
        report = build_report(samples, records, mode="live")
        self.assertEqual(report["extraction_f1"], 1.0)
        self.assertEqual(report["occupation_accuracy"], 1.0)
        self.assertEqual(report["provider_failure_count"], 1)
        self.assertFalse(report["token_usage_available"])
        self.assertIsNone(report["token_usage"])

    def test_report_separates_current_and_historical_telemetry(self):
        samples = [{"id": "en-01", "language": "en", "expected": {"skills": [], "occupations": []}}]
        records = {"en-01": {
            "status": "completed", "latency_ms": 1200,
            "historical_cumulative_latency_ms": 134000,
            "cumulative_sample_latency_ms": 135200,
            "telemetry": {"attempts": 7, "historical_attempts": 6, "current_run_attempts": 1,
                          "token_metadata_available": False},
            "prediction": {"skills": [], "occupations": []},
        }}
        detail = build_report(samples, records, mode="live")["details"][0]
        self.assertEqual(detail["latency_ms"], 1200)
        self.assertEqual(detail["current_run_provider_attempts"], 1)
        self.assertEqual(detail["historical_provider_attempts"], 6)
        self.assertEqual(detail["cumulative_provider_attempts"], 7)
        self.assertEqual(detail["cumulative_sample_latency_ms"], 135200)

    def test_quality_metrics_are_unavailable_without_completed_predictions(self):
        samples = [{"id": "failed", "language": "en", "expected": {"skills": ["wiring"], "occupations": []}}]
        report = build_report(
            samples,
            {"failed": {"status": "error", "error": "provider_error", "latency_ms": 1}},
            mode="live",
        )
        self.assertIsNone(report["raw_extraction_f1"])
        self.assertIsNone(report["canonical_local_mapping_f1"])
        self.assertIsNone(report["occupation_accuracy"])
        self.assertIsNone(report["json_validity"])

    def test_raw_and_canonical_mapping_metrics_are_distinct(self):
        samples = [{"id": "one", "language": "en", "expected": {
            "skills": ["house wiring"], "occupations": ["electrician"],
        }}]
        records = {"one": {
            "status": "completed", "latency_ms": 1,
            "telemetry": {"attempts": 1, "token_metadata_available": False},
            "prediction": {
                "extracted_skills": [{"normalized_english": "install house wiring", "negated": False}],
                "extracted_occupations": [{"normalized_english": "electrician"}],
                "local_skill_suggestions": [{"name": "House Wiring"}],
            },
        }}
        report = build_report(samples, records, mode="live")
        self.assertEqual(report["raw_extraction_f1"], 0)
        self.assertEqual(report["canonical_local_mapping_f1"], 1.0)


class GeminiDiagnosticCommandTests(TestCase):
    def test_diagnostic_is_offline_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(CommandError, "offline by default"):
                call_command(
                    "diagnose_gemini",
                    state=str(Path(directory) / "state.json"),
                    quota_state=str(Path(directory) / "quota.json"),
                    stdout=io.StringIO(),
                )

    def test_diagnostic_refuses_more_than_four_outbound_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(CommandError, "between 1 and 4"):
                call_command(
                    "diagnose_gemini", execute_live=True, max_outbound_attempts=5,
                    state=str(Path(directory) / "state.json"),
                    quota_state=str(Path(directory) / "quota.json"),
                    stdout=io.StringIO(),
                )

    def test_prompt_json_schema_is_strict(self):
        valid = PromptJsonExtraction.model_validate({
            "occupations": ["electrician"], "skills": ["house wiring"],
        })
        self.assertEqual(valid.skills, ["house wiring"])
        with self.assertRaises(Exception):
            PromptJsonExtraction.model_validate({
                "occupations": ["electrician"], "skills": ["house wiring"], "extra": True,
            })

    @override_settings(GEMINI_NLP=ENABLED_CONFIG)
    def test_structured_isolation_rejects_incompatible_state_before_client(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            state_path.write_text(json.dumps({
                "version": 1, "model": "gemini-4-hydrogen", "manual_attempts_accounted": 1,
                "outbound_attempts": 1, "stages": {},
            }), encoding="utf-8")
            with self.assertRaisesRegex(CommandError, "two-attempt diagnostic lineage"):
                call_command(
                    "diagnose_gemini", execute_live=True, structured_isolation=True,
                    manual_attempts=1, state=str(state_path),
                    quota_state=str(Path(directory) / "quota.json"), stdout=io.StringIO(),
                )

    @override_settings(GEMINI_NLP=ENABLED_CONFIG)
    def test_structured_isolation_appends_two_stages_and_preserves_original_records(self):
        class SequenceInteractions:
            def __init__(self):
                self.outputs = [
                    '{"occupations":["electrician"],"skills":["house wiring"]}',
                    '{"occupation":"electrician","skill":"house wiring"}',
                ]

            def create(self, **kwargs):
                return SimpleNamespace(output_text=self.outputs.pop(0), usage=None)

        class FakeQuota:
            def __init__(self, *args, **kwargs): pass
            def claim_attempt(self): return None
            def seconds_until_interval(self): return 0
            def snapshot(self): return {"daily_consumed": 4, "daily_remaining": 11}

        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            original = {
                "version": 1, "model": "gemini-4-hydrogen", "manual_attempts_accounted": 1,
                "outbound_attempts": 2,
                "stages": {
                    "plain_low_thinking": {"status": "completed", "output": "original"},
                    "simple_schema_low_thinking": {"status": "failed", "status_code": 503},
                },
            }
            state_path.write_text(json.dumps(original), encoding="utf-8")
            with patch("google.genai.Client", return_value=FakeClient(SequenceInteractions())), patch(
                "taxonomy.management.commands.diagnose_gemini.PersistentEvaluationQuota", FakeQuota
            ):
                call_command(
                    "diagnose_gemini", execute_live=True, structured_isolation=True,
                    manual_attempts=1, state=str(state_path),
                    quota_state=str(Path(directory) / "quota.json"), stdout=io.StringIO(),
                )
            updated = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(updated["outbound_attempts"], 4)
        self.assertEqual(updated["stages"]["plain_low_thinking"]["output"], "original")
        self.assertEqual(updated["stages"]["prompt_json_low_thinking"]["validation"], "valid_strict_prompt_json")
        self.assertEqual(updated["stages"]["simple_schema_low_thinking_repeat"]["validation"], "valid_native_simple_schema")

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

    @override_settings(NLP_PROVIDER="gemini", GEMINI_NLP={**ENABLED_CONFIG, "ENABLED": False})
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
                progress = io.StringIO()
                call_command(
                    "evaluate_nlp", live=True, dataset=str(dataset_path),
                    state=str(state_path), quota_state=str(Path(directory) / "quota.json"),
                    request_budget=2, minimum_attempt_interval=0,
                    verbose_progress=True, stdout=progress,
                )
                self.assertIn("[1/2] one", progress.getvalue())
                self.assertIn("Daily:", progress.getvalue())
                self.assertIn("provider failure", progress.getvalue())
                state = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(state["records"]["one"]["status"], "completed")
                self.assertEqual(state["records"]["two"]["status"], "error")
                FakeLiveProvider.calls = 0
                call_command(
                    "evaluate_nlp", live=True, dataset=str(dataset_path),
                    state=str(state_path), sample_ids=["one"],
                    quota_state=str(Path(directory) / "quota.json"), request_budget=2,
                    minimum_attempt_interval=0, stdout=io.StringIO(),
                )
        self.assertEqual(FakeLiveProvider.calls, 0)


class OccupationalTextAPITests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="nlp-user", phone_number="9800000099", role="WORKER"
        )
        self.client.force_authenticate(self.user)

    def test_disabled_provider_returns_graceful_manual_result(self):
        for provider in ("gemini", "groq"):
            with (
                self.subTest(provider=provider),
                override_settings(
                    NLP_PROVIDER=provider,
                    GEMINI_NLP={**ENABLED_CONFIG, "ENABLED": False, "API_KEY": ""},
                    GROQ_NLP={
                        **settings.GROQ_NLP, "ENABLED": False, "API_KEY": "",
                        "QUOTA_LEDGER_PATH": "", "CIRCUIT_BREAKER_PATH": "",
                    },
                ),
                patch("taxonomy.gemini_provider.GeminiProvider._get_client") as gemini,
                patch("taxonomy.groq_provider.GroqProvider._get_client") as groq,
            ):
                response = self.client.post(
                    "/api/taxonomy/analyze-occupational-text/",
                    {"text": "unknown occupational phrase", "context": "worker", "privacy_confirmed": True},
                    format="json",
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["provider"], provider)
                self.assertEqual(response.data["provider_error"], "feature_disabled")
                self.assertTrue(response.data["requires_confirmation"])
                gemini.assert_not_called()
                groq.assert_not_called()

    def test_personal_contact_data_is_rejected_before_provider(self):
        response = self.client.post(
            "/api/taxonomy/analyze-occupational-text/",
            {"text": "Call me at 9812345678, I am a cook", "context": "worker", "privacy_confirmed": True},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("contact", str(response.data).lower())

    def test_privacy_confirmation_is_required(self):
        response = self.client.post(
            "/api/taxonomy/analyze-occupational-text/",
            {"text": "I am a cook", "context": "worker", "privacy_confirmed": False},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("confirm", str(response.data).lower())

    def test_authentication_is_required(self):
        self.client.force_authenticate(user=None)
        response = self.client.post(
            "/api/taxonomy/analyze-occupational-text/",
            {"text": "I am a cook", "context": "worker"}, format="json",
        )
        self.assertEqual(response.status_code, 401)
