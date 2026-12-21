"""Offline, human-annotation-driven quality-v6 scoring.

This module deliberately has no provider imports. Semantic equivalence comes
only from reviewed annotation expressions and stable identifiers; it never
uses fuzzy matching or an evaluated model as a judge.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path


CONTRACT_VERSION = "quality-v6-annotation-v1"
REVIEWED = "human_reviewed"


def load_annotation_document(path, samples):
    """Load a complete v1 document or an immutable-base revision overlay."""
    path = Path(path).resolve()
    document = json.loads(path.read_text(encoding="utf-8"))
    if not document.get("base_artifact"):
        return document
    base_path = (path.parent / document["base_artifact"]).resolve()
    payload = base_path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != document.get("base_artifact_sha256"):
        raise ValueError("Quality-v6 revision base artifact checksum mismatch.")
    base = json.loads(payload)
    revised = deepcopy(base)
    revised.update({key: value for key, value in document.items() if key not in {"base_artifact", "base_artifact_sha256", "corrections"}})
    by_id = {item["id"]: item for item in revised["samples"]}
    for correction in document.get("corrections", []):
        sample = by_id[correction["id"]]
        sample.update({key: value for key, value in correction.items() if key not in {"id", "fields", "reason"}})
        sample.setdefault("revision_history", []).append({"revision": document.get("revision"), "reason": correction["reason"]})
        sample.setdefault("fields", {}).update(deepcopy(correction.get("fields", {})))
    source = {item["id"]: item for item in samples}
    for sample_id, annotation in by_id.items():
        annotation["source_context"] = source[sample_id].get("context")
        if document.get("evidence_completion_policy") == "full_source_sentence_pending_span_review":
            sentence = source[sample_id]["input"]
            for field_name in ("skills", "occupations"):
                for concept in annotation.get("fields", {}).get(field_name, {}).get("concepts", []):
                    concept.setdefault("evidence_spans", [sentence])
        context = source[sample_id].get("context", "worker")
        for concept in annotation.get("fields", {}).get("skills", {}).get("concepts", []):
            if "assertion_type" not in concept:
                if concept.get("polarity") == "negated":
                    concept["assertion_type"] = "excluded_job_requirement" if context == "job" else "negated_worker_ability"
                elif concept.get("requirement") == "required":
                    concept["assertion_type"] = "required_job_skill"
                elif concept.get("requirement") == "preferred":
                    concept["assertion_type"] = "preferred_job_skill"
                else:
                    concept["assertion_type"] = "positive_worker_ability" if context == "worker" else "job_skill_unspecified"
        for name in ("experience", "qualifications"):
            annotation.setdefault("fields", {}).setdefault(name, {"annotation_status": "annotated", "assertions": []})
    return revised


def norm(value):
    return " ".join(str(value).strip().casefold().split())


def prf(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(2 * precision * recall / (precision + recall), 4)
        if precision + recall else 0,
        "tp": tp, "fp": fp, "fn": fn,
    }


def _metric(correct, denominator):
    return round(correct / denominator, 4) if denominator else None


def validate_contract(document, sample_ids):
    if document.get("contract_version") != CONTRACT_VERSION:
        raise ValueError("Unsupported quality-v6 annotation contract.")
    annotations = document.get("samples")
    if not isinstance(annotations, list):
        raise ValueError("annotations.samples must be a list.")
    ids = [item.get("id") for item in annotations]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate quality-v6 annotation sample IDs.")
    if set(ids) != set(sample_ids):
        raise ValueError("Quality-v6 annotations must match the selected dataset IDs exactly.")
    for item in annotations:
        if item.get("review_status") not in {"pending_human_review", REVIEWED}:
            raise ValueError(f"Invalid review_status for {item.get('id')}.")
        fields = item.get("fields", {})
        for name in (
            "skills", "learning_interests", "occupations", "experience", "qualifications",
            "expected_abstention", "taxonomy_coverage",
        ):
            # Omitted is an explicit missing annotation. An annotated empty
            # value is represented by {"annotation_status": "annotated"}.
            if fields.get(name, {"annotation_status": "missing"}).get("annotation_status") not in {
                "annotated", "missing",
            }:
                raise ValueError(f"{item.get('id')}.{name} must distinguish annotated from missing.")
    return {item["id"]: item for item in annotations}


def _predicted(record):
    prediction = record.get("prediction", {})
    positive = [x for x in prediction.get("extracted_skills", []) if not x.get("negated")]
    negative = [x for x in prediction.get("extracted_skills", []) if x.get("negated")]
    return prediction, positive, negative


def _concept_for_expression(expression, concepts):
    value = norm(expression)
    for concept in concepts:
        if value in {norm(x) for x in concept.get("accepted_expressions", [])}:
            return concept["concept_id"]
    return None


def score_quality_v6(samples, records, annotation_document):
    """Score persisted predictions without initializing a provider client."""
    by_id = validate_contract(annotation_document, [sample["id"] for sample in samples])
    partitions = {"verified": [s for s in samples if by_id[s["id"]]["review_status"] == REVIEWED],
                  "provisional": [s for s in samples if by_id[s["id"]]["review_status"] != REVIEWED]}
    result = {}
    for partition, selected in partitions.items():
        counts = Counter()
        raw = Counter(); semantic = Counter(); canonical = Counter()
        applicable = Counter()
        for sample in selected:
            record = records.get(sample["id"], {})
            if record.get("status") != "completed":
                counts["provider_failures"] += 1
                continue
            counts["completed"] += 1
            annotation = by_id[sample["id"]]["fields"]
            prediction, positive, negative = _predicted(record)
            expected_raw = {norm(x) for x in sample.get("expected", {}).get("skills", [])}
            actual_raw = {norm(x.get("normalized_english", "")) for x in positive if norm(x.get("normalized_english", ""))}
            raw["tp"] += len(expected_raw & actual_raw); raw["fp"] += len(actual_raw - expected_raw); raw["fn"] += len(expected_raw - actual_raw)

            skill_field = annotation.get("skills", {"annotation_status": "missing"})
            if skill_field["annotation_status"] == "annotated":
                concepts = skill_field.get("concepts", [])
                expected_positive = {x["concept_id"] for x in concepts if x.get("polarity") == "positive"}
                expected_negative = {x["concept_id"] for x in concepts if x.get("polarity") == "negated"}
                mapped_positive = [_concept_for_expression(x.get("normalized_english", ""), concepts) for x in positive]
                actual_positive = {value for value in mapped_positive if value is not None}
                unmatched_positive_count = sum(value is None for value in mapped_positive)
                actual_negative = {_concept_for_expression(x.get("normalized_english", ""), concepts) for x in negative}
                actual_negative.discard(None)
                semantic["tp"] += len(expected_positive & actual_positive)
                semantic["fp"] += len(actual_positive - expected_positive) + unmatched_positive_count
                semantic["fn"] += len(expected_positive - actual_positive)
                applicable["semantic_samples"] += 1
                if expected_negative:
                    applicable["negation_samples"] += 1
                    counts["negation_correct"] += int(expected_negative <= actual_negative)
                    counts["unsafe_positive_leakage"] += len(expected_negative & actual_positive)

                expected_ids = {
                    x["local_skill"]["id"] for x in concepts
                    if x.get("polarity") == "positive"
                    and x.get("local_skill", {}).get("relationship") == "equivalent"
                    and x.get("local_skill", {}).get("id") is not None
                }
                actual_ids = {x.get("id") for x in prediction.get("local_skill_suggestions", []) if x.get("id") is not None}
                canonical["tp"] += len(expected_ids & actual_ids)
                canonical["fp"] += len(actual_ids - expected_ids)
                canonical["fn"] += len(expected_ids - actual_ids)
                applicable["canonical_samples"] += int(bool(expected_ids))
                counts["mappable_concepts"] += len(expected_ids)
                counts["mapped_concepts"] += len(expected_ids & actual_ids)
                counts["incorrect_mappings"] += len(actual_ids - expected_ids)
                counts["taxonomy_gaps"] += sum(
                    x.get("local_skill", {}).get("coverage_status") == "missing"
                    for x in concepts if x.get("polarity") == "positive"
                )
                expected_esco = {
                    x["esco"]["uri"]: set(x["esco"].get("allowed_relationships", []))
                    for x in concepts if x.get("esco", {}).get("uri")
                }
                if expected_esco:
                    suggestions = prediction.get("esco_skill_suggestions", [])
                    for uri, relationships in expected_esco.items():
                        applicable["esco_concepts"] += 1
                        matching = [x for x in suggestions if x.get("concept_uri") == uri]
                        counts["esco_concepts_correct"] += int(bool(matching))
                        applicable["esco_relationships"] += int(bool(matching))
                        counts["esco_relationships_correct"] += int(any(x.get("relation") in relationships for x in matching))

                requirements = {norm(x.get("normalized_english", "")): x.get("requirement") for x in positive}
                for concept in concepts:
                    expected_requirement = concept.get("requirement")
                    if expected_requirement not in {"required", "preferred"}:
                        continue
                    applicable["requirements"] += 1
                    expressions = concept.get("accepted_expressions", [])
                    counts["requirements_correct"] += int(any(requirements.get(norm(x)) == expected_requirement for x in expressions))

            occupation_field = annotation.get("occupations", {"annotation_status": "missing"})
            if occupation_field["annotation_status"] == "annotated":
                concepts = occupation_field.get("concepts", [])
                predicted = prediction.get("extracted_occupations", [])
                for expected in concepts:
                    assertion = expected.get("assertion_type")
                    matches = [x for x in predicted if _concept_for_expression(x.get("normalized_english", ""), [expected])]
                    if assertion == "explicit":
                        applicable["explicit_occupations"] += 1
                        counts["explicit_occupations_correct"] += int(any(x.get("explicit") is True for x in matches))
                    elif assertion == "inferred_allowed":
                        applicable["inferred_occupation_opportunities"] += 1
                        if matches:
                            applicable["inferred_occupations"] += len(matches)
                            counts["inferred_occupations_correct"] += len(matches)
                            counts["inferred_occupation_suggestions"] += 1
                    elif assertion == "target_occupation":
                        applicable["target_occupations"] += 1
                        counts["target_occupations_correct"] += int(bool(matches))
                    elif assertion == "target_occupation_inferred_allowed":
                        applicable["target_occupation_inference_opportunities"] += 1
                        if matches:
                            applicable["target_occupation_inferences"] += len(matches)
                            counts["target_occupation_inferences_correct"] += len(matches)
                            counts["target_occupation_inference_suggestions"] += 1
                    elif assertion == "career_aspiration":
                        applicable["career_aspirations"] += 1
                        counts["career_aspirations_correct"] += int(bool(matches))
                    elif assertion == "negated":
                        applicable["negated_occupations"] += 1
                        counts["negated_occupation_leakage"] += int(bool(matches))
                    elif assertion == "former":
                        applicable["former_occupations"] += 1
                        counts["former_occupations_recognized"] += int(bool(matches))
                    elif assertion == "unsupported":
                        applicable["unsupported_occupations"] += 1
                        counts["unsupported_occupation_inference"] += int(bool(matches))

            for field_name, output_name in (("experience", "experience"), ("qualifications", "qualifications")):
                field = annotation.get(field_name, {"annotation_status": "missing"})
                if field["annotation_status"] != "annotated":
                    continue
                expected = field.get("assertions", [])
                actual = prediction.get(output_name, [])
                applicable[f"{field_name}_assertions"] += len(expected)
                for assertion in expected:
                    spans = {norm(x) for x in assertion.get("accepted_evidence", [])}
                    matching = [x for x in actual if any(span in norm(x.get("phrase", "")) or norm(x.get("phrase", "")) in span for span in spans)]
                    counts[f"{field_name}_evidence_correct"] += int(bool(matching))
                    if field_name == "experience" and assertion.get("years") is not None:
                        applicable["numeric_experience"] += 1
                        counts["numeric_experience_correct"] += int(any(x.get("years") == assertion["years"] for x in matching))

            abstention = annotation.get("expected_abstention", {"annotation_status": "missing"})
            if abstention["annotation_status"] == "annotated" and (abstention.get("value") is True or abstention.get("scopes")):
                applicable["expected_abstention"] += 1
                scopes = abstention.get("scopes", ["positive_skills", "skill_mappings"])
                checks = []
                if "positive_skills" in scopes:
                    checks.append(not positive)
                if "occupations" in scopes:
                    checks.append(not prediction.get("extracted_occupations", []))
                if "skill_mappings" in scopes:
                    checks.append(not prediction.get("local_skill_suggestions", []) and not prediction.get("esco_skill_suggestions", []))
                counts["correct_abstention"] += int(bool(checks) and all(checks))

        quality_available = bool(counts["completed"])
        result[partition] = {
            "review_status": "final" if partition == "verified" else "draft_not_for_final_accuracy_claims",
            "annotated_samples": len(selected), "completed_samples": counts["completed"],
            "raw_exact_extraction": prf(raw["tp"], raw["fp"], raw["fn"]) if quality_available else None,
            "semantic_extraction": prf(semantic["tp"], semantic["fp"], semantic["fn"]) if applicable["semantic_samples"] else None,
            "canonical_id_mapping": prf(canonical["tp"], canonical["fp"], canonical["fn"]) if applicable["canonical_samples"] else None,
            "mapping_coverage": _metric(counts["mapped_concepts"], counts["mappable_concepts"]),
            "incorrect_mapping_count": counts["incorrect_mappings"],
            "taxonomy_coverage_gap_count": counts["taxonomy_gaps"],
            "correct_abstention_accuracy": _metric(counts["correct_abstention"], applicable["expected_abstention"]),
            "explicit_occupation_accuracy": _metric(counts["explicit_occupations_correct"], applicable["explicit_occupations"]),
            "inferred_occupation_correctness": _metric(counts["inferred_occupations_correct"], applicable["inferred_occupations"]),
            "inferred_occupation_suggestion_coverage": _metric(counts["inferred_occupation_suggestions"], applicable["inferred_occupation_opportunities"]),
            "target_occupation_accuracy": _metric(counts["target_occupations_correct"], applicable["target_occupations"]),
            "target_occupation_inference_correctness": _metric(counts["target_occupation_inferences_correct"], applicable["target_occupation_inferences"]),
            "target_occupation_inference_coverage": _metric(counts["target_occupation_inference_suggestions"], applicable["target_occupation_inference_opportunities"]),
            "career_aspiration_accuracy": _metric(counts["career_aspirations_correct"], applicable["career_aspirations"]),
            "unsupported_occupation_inference_rate": _metric(counts["unsupported_occupation_inference"], applicable["unsupported_occupations"]),
            "semantic_negation_accuracy": _metric(counts["negation_correct"], applicable["negation_samples"]),
            "unsafe_positive_skill_leakage_count": counts["unsafe_positive_leakage"],
            "negated_occupation_leakage_rate": _metric(counts["negated_occupation_leakage"], applicable["negated_occupations"]),
            "former_occupation_recognition": _metric(counts["former_occupations_recognized"], applicable["former_occupations"]),
            "requirement_accuracy": _metric(counts["requirements_correct"], applicable["requirements"]),
            "experience_evidence_accuracy": _metric(counts["experience_evidence_correct"], applicable["experience_assertions"]),
            "numeric_experience_accuracy": _metric(counts["numeric_experience_correct"], applicable["numeric_experience"]),
            "qualification_evidence_accuracy": _metric(counts["qualifications_evidence_correct"], applicable["qualifications_assertions"]),
            "esco_concept_accuracy": _metric(counts["esco_concepts_correct"], applicable["esco_concepts"]),
            "esco_relationship_accuracy": _metric(counts["esco_relationships_correct"], applicable["esco_relationships"]),
            "applicable_denominators": dict(applicable),
            "provider_failure_count": counts["provider_failures"],
        }
    return result
