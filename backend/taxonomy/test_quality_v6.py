import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase

from taxonomy.quality_v6 import CONTRACT_VERSION, load_annotation_document, score_quality_v6
from taxonomy.management.commands.evaluate_nlp import build_report


def annotations(sample_id="one", *, status="human_reviewed", concepts=None, occupations=None, qualifications=None):
    fields = {
        "skills": {"annotation_status": "annotated", "concepts": concepts or []},
        "occupations": {"annotation_status": "annotated", "concepts": occupations or []},
    }
    if qualifications is not None:
        fields["qualifications"] = {"annotation_status": "annotated", "assertions": qualifications}
    return {"contract_version": CONTRACT_VERSION, "samples": [
        {"id": sample_id, "review_status": status, "fields": fields}
    ]}


def record(*, skills=None, local=None, occupations=None, qualifications=None, esco=None):
    return {"status": "completed", "prediction": {
        "extracted_skills": skills or [], "local_skill_suggestions": local or [],
        "extracted_occupations": occupations or [], "qualifications": qualifications or [],
        "esco_skill_suggestions": esco or [],
    }, "telemetry": {}}


class QualityV6ScoringTests(SimpleTestCase):
    def test_reviewed_semantic_equivalent_and_canonical_id_receive_credit(self):
        concept = {"concept_id": "pipe-fitting", "polarity": "positive",
                   "accepted_expressions": ["fit water pipes", "pipe fitting"],
                   "local_skill": {"id": 6, "relationship": "equivalent", "coverage_status": "existing"}}
        samples = [{"id": "one", "expected": {"skills": ["fit water pipes"]}}]
        records = {"one": record(
            skills=[{"normalized_english": "pipe fitting", "negated": False}],
            local=[{"id": 6, "name": "Pipe Fitting"}],
        )}
        score = score_quality_v6(samples, records, annotations(concepts=[concept]))["verified"]
        self.assertEqual(score["raw_exact_extraction"]["f1"], 0)
        self.assertEqual(score["semantic_extraction"]["f1"], 1)
        self.assertEqual(score["canonical_id_mapping"]["f1"], 1)

    def test_unreviewed_output_expression_is_a_false_positive_not_ignored(self):
        concept = {"concept_id": "pipe-fitting", "polarity": "positive",
                   "accepted_expressions": ["pipe fitting"],
                   "local_skill": {"id": 6, "relationship": "equivalent", "coverage_status": "existing"}}
        score = score_quality_v6(
            [{"id": "one", "expected": {"skills": ["pipe fitting"]}}],
            {"one": record(skills=[{"normalized_english": "invented unrelated skill"}])},
            annotations(concepts=[concept]),
        )["verified"]["semantic_extraction"]
        self.assertEqual((score["tp"], score["fp"], score["fn"]), (0, 1, 1))

    def test_related_local_concept_is_not_automatically_equivalent(self):
        concept = {"concept_id": "wiring", "polarity": "positive", "accepted_expressions": ["wiring"],
                   "local_skill": {"id": 2, "relationship": "related", "coverage_status": "existing"}}
        score = score_quality_v6(
            [{"id": "one", "expected": {"skills": ["wiring"]}}],
            {"one": record(skills=[{"normalized_english": "wiring"}], local=[{"id": 2}])},
            annotations(concepts=[concept]),
        )["verified"]
        self.assertIsNone(score["canonical_id_mapping"])
        self.assertEqual(score["incorrect_mapping_count"], 1)

    def test_negated_and_unsupported_occupations_are_penalized(self):
        occupations = [
            {"concept_id": "plumber", "accepted_expressions": ["plumber"], "assertion_type": "negated"},
            {"concept_id": "machine", "accepted_expressions": ["machine work"], "assertion_type": "unsupported"},
        ]
        result = score_quality_v6(
            [{"id": "one", "expected": {"skills": []}}],
            {"one": record(occupations=[{"normalized_english": "plumber"}, {"normalized_english": "machine work"}])},
            annotations(occupations=occupations),
        )["verified"]
        self.assertEqual(result["negated_occupation_leakage_rate"], 1)
        self.assertEqual(result["unsupported_occupation_inference_rate"], 1)

    def test_allowed_inference_is_not_a_mandatory_extraction(self):
        occupations = [{"concept_id": "cook", "accepted_expressions": ["cook"],
                        "assertion_type": "inferred_allowed"}]
        result = score_quality_v6(
            [{"id": "one", "expected": {"skills": []}}], {"one": record()},
            annotations(occupations=occupations),
        )["verified"]
        self.assertIsNone(result["inferred_occupation_correctness"])
        self.assertEqual(result["inferred_occupation_suggestion_coverage"], 0)

    def test_target_occupation_is_distinct_from_worker_identity(self):
        occupations = [{"concept_id": "carpenter", "accepted_expressions": ["carpenter"],
                        "assertion_type": "target_occupation"}]
        result = score_quality_v6(
            [{"id": "one", "context": "job", "expected": {"skills": []}}],
            {"one": record(occupations=[{"normalized_english": "carpenter", "explicit": True}])},
            annotations(occupations=occupations),
        )["verified"]
        self.assertEqual(result["target_occupation_accuracy"], 1)
        self.assertIsNone(result["explicit_occupation_accuracy"])

    def test_missing_annotation_has_null_metric_and_supported_translation_is_correct(self):
        doc = annotations(qualifications=[{"accepted_evidence": ["grade ten", "class ten pass"]}])
        result = score_quality_v6(
            [{"id": "one", "expected": {"skills": []}}],
            {"one": record(qualifications=[{"phrase": "Class ten pass"}])}, doc,
        )["verified"]
        self.assertEqual(result["qualification_evidence_accuracy"], 1)
        self.assertIsNone(result["experience_evidence_accuracy"])
        self.assertIsNone(result["semantic_negation_accuracy"])

    def test_draft_annotations_are_separated_from_verified_metrics(self):
        result = score_quality_v6(
            [{"id": "one", "expected": {"skills": []}}], {"one": record()},
            annotations(status="pending_human_review"),
        )
        self.assertEqual(result["verified"]["annotated_samples"], 0)
        self.assertEqual(result["provisional"]["review_status"], "draft_not_for_final_accuracy_claims")

    def test_revision_overlay_preserves_base_and_completes_literal_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); base = root / "base.json"; revised = root / "revised.json"
            base_document = annotations(); base.write_text(json.dumps(base_document))
            import hashlib
            revised.write_text(json.dumps({
                "contract_version": CONTRACT_VERSION, "revision": "r2",
                "base_artifact": "base.json", "base_artifact_sha256": hashlib.sha256(base.read_bytes()).hexdigest(),
                "evidence_completion_policy": "full_source_sentence_pending_span_review",
                "corrections": [{"id": "one", "reason": "correction", "fields": {
                    "skills": {"annotation_status": "annotated", "concepts": [{
                        "concept_id": "skill:test", "polarity": "positive", "accepted_expressions": ["test"],
                        "local_skill": {"id": None, "relationship": "missing", "coverage_status": "missing"},
                    }]}
                }}],
            }))
            loaded = load_annotation_document(revised, [{"id": "one", "context": "worker", "input": "literal test", "expected": {}}])
        self.assertEqual(base_document["samples"][0]["fields"]["skills"]["concepts"], [])
        concept = loaded["samples"][0]["fields"]["skills"]["concepts"][0]
        self.assertEqual(concept["evidence_spans"], ["literal test"])
        self.assertEqual(concept["assertion_type"], "positive_worker_ability")

    def test_esco_relationship_must_be_explicitly_allowed(self):
        concept = {"concept_id": "engine", "polarity": "positive", "accepted_expressions": ["diagnose engines"],
                   "local_skill": {"id": None, "relationship": "missing", "coverage_status": "missing"},
                   "esco": {"uri": "verified:uri", "allowed_relationships": ["equivalent"]}}
        result = score_quality_v6(
            [{"id": "one", "expected": {"skills": ["diagnose engines"]}}],
            {"one": record(skills=[{"normalized_english": "diagnose engines"}],
                           esco=[{"concept_uri": "verified:uri", "relation": "related"}])},
            annotations(concepts=[concept]),
        )["verified"]
        self.assertEqual(result["esco_concept_accuracy"], 1)
        self.assertEqual(result["esco_relationship_accuracy"], 0)

    def test_offline_command_never_initializes_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); dataset = root / "dataset.json"; state = root / "state.json"; ann = root / "ann.json"
            payload = [{"id": "one", "expected": {"skills": []}}]
            dataset.write_text(json.dumps(payload))
            import hashlib
            digest = hashlib.sha256(dataset.read_bytes()).hexdigest()
            state.write_text(json.dumps({"dataset_hash": digest, "records": {"one": record()}, "request_attempts_total": 0}))
            document = annotations(); document["dataset_hash"] = digest; ann.write_text(json.dumps(document))
            with patch("taxonomy.nlp_services.get_nlp_provider") as provider:
                call_command("rescore_nlp_v6", dataset=str(dataset), state=str(state), annotations=str(ann), stdout=io.StringIO())
            provider.assert_not_called()

    def test_quality_v5_report_contract_remains_unchanged(self):
        report = build_report(
            [{"id": "one", "language": "en", "expected": {"skills": ["house wiring"], "occupations": []}}],
            {"one": {"status": "completed", "latency_ms": 1, "telemetry": {},
                     "prediction": {"skills": ["house wiring"], "occupations": []}}},
            mode="offline_predictions",
        )
        self.assertEqual(report["evaluation_methodology_version"], "quality-v5")
        self.assertEqual(report["raw_extraction_f1"], 1)
