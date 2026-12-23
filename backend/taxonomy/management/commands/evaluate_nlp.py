"""Resumable multilingual NLP evaluation with durable provider accounting."""

import hashlib
import json
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from taxonomy.extraction_prompt import DISAMBIGUATION_INSTRUCTION, EXTRACTION_INSTRUCTION
from taxonomy.gemini_provider import (
    GeminiProvider,
    GeminiRequestBudget,
    PersistentEvaluationQuota,
)
from taxonomy.nlp_schemas import (
    CandidateSelection,
    MultilingualExtraction,
    PROVIDER_EXTRACTION_SCHEMA,
    PROVIDER_SELECTION_SCHEMA,
)
from taxonomy.nlp_services import analyze_occupational_text
from taxonomy.groq_provider import GroqProvider

DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "data" / "nlp_evaluation_v1.json"
REPRESENTATIVE_PREFIXES = ("en-", "ne-", "rn-", "mx-", "an-")
STATE_VERSION = 2
PIPELINE_REVISION = "negation-safe-v1"


def normalized(values):
    return {str(value).strip().casefold() for value in values if str(value).strip()}


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def evaluation_config_hash(model_id, thinking_level=None, max_retries=None, *, provider_name="gemini", temperature=None):
    provider_config = settings.GEMINI_NLP if provider_name == "gemini" else settings.GROQ_NLP
    thinking_level = thinking_level or provider_config.get("THINKING_LEVEL", provider_config.get("REASONING_EFFORT"))
    max_retries = provider_config["MAX_RETRIES"] if max_retries is None else max_retries
    material = {
        "model": model_id,
        "thinking_level": thinking_level,
        "instruction": EXTRACTION_INSTRUCTION,
        "disambiguation_instruction": DISAMBIGUATION_INSTRUCTION,
        "extraction_schema": MultilingualExtraction.model_json_schema(),
        "selection_schema": CandidateSelection.model_json_schema(),
        "provider_extraction_schema": PROVIDER_EXTRACTION_SCHEMA,
        "provider_selection_schema": PROVIDER_SELECTION_SCHEMA,
        "max_adapter_retries": max_retries,
        "methodology": "raw-and-canonical-label-v4",
    }
    # Preserve every historical Gemini configuration hash. Provider identity
    # is added only for the new Groq provenance namespace.
    if provider_name != "gemini":
        material.update({"provider": provider_name, "temperature": temperature})
    return hashlib.sha256(json.dumps(material, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def atomic_json_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def select_samples(samples, *, sample_ids, representative, limit):
    by_id = {sample["id"]: sample for sample in samples}
    if len(by_id) != len(samples):
        raise CommandError("Evaluation dataset contains duplicate sample IDs.")
    if sample_ids:
        if len(set(sample_ids)) != len(sample_ids):
            raise CommandError("Duplicate --sample-id values are not allowed.")
        missing = [value for value in sample_ids if value not in by_id]
        if missing:
            raise CommandError(f"Unknown sample id(s): {', '.join(missing)}")
        samples = [by_id[value] for value in sample_ids]
    elif representative:
        samples = [next(sample for sample in samples if sample["id"].startswith(prefix)) for prefix in REPRESENTATIVE_PREFIXES]
    if limit is not None:
        if limit < 1:
            raise CommandError("--limit must be at least 1.")
        samples = samples[:limit]
    return samples


def actual_extraction(prediction):
    extracted = prediction.get("extracted_skills", [])
    skills = [item.get("normalized_english", "") for item in extracted if not item.get("negated", False)] or prediction.get("skills", [])
    occupations = [item.get("normalized_english", "") for item in prediction.get("extracted_occupations", [])] or prediction.get("occupations", [])
    uris = [item.get("concept_uri", "") for item in prediction.get("esco_skill_suggestions", [])] + prediction.get("esco_concept_uris", [])
    negated = [item.get("normalized_english", "") for item in extracted if item.get("negated", False)]
    requirements = {item.get("normalized_english", "").strip().casefold(): item.get("requirement") for item in extracted if item.get("normalized_english") and not item.get("negated", False)}
    return normalized(skills), normalized(occupations), normalized(uris), normalized(negated), requirements


def sample_outcome(sample, prediction):
    skills, occupations, _, negated, _ = actual_extraction(prediction)
    expected = sample["expected"]
    checks = [
        skills == normalized(expected.get("skills", [])),
        occupations == normalized(expected.get("occupations", [])),
    ]
    if "negated_skills" in expected:
        checks.append(negated == normalized(expected["negated_skills"]))
    return "correct" if all(checks) else "partially correct" if any(checks) else "incorrect"


def quota_progress(snapshot, *, lifetime_consumed, lifetime_limit, run_attempts):
    """Render the shared quota-report contract without changing enforcement."""
    if not snapshot:
        request_text = "provider request window unavailable"
        minute_text = "rolling minute unavailable"
        token_text = "tokens unavailable"
    else:
        window = snapshot["request_window"]
        if window["kind"] == "calendar_day":
            request_text = (
                f"Daily: {window['consumed']}/{window['limit']} ({window['remaining']} remaining; "
                f"{window.get('timezone', 'provider timezone')})"
            )
        else:
            request_text = (
                f"{window['kind']} requests: {window['consumed']}/{window['limit']} "
                f"({window['remaining']} remaining)"
            )
        minute = snapshot["rolling_minute"]
        minute_text = (
            f"rolling minute requests: {minute['requests_consumed']}/{minute['request_limit']} "
            f"({minute['requests_remaining']} remaining)"
        )
        token_text = (
            f"rolling minute tokens: {minute['tokens_consumed']}/{minute['token_limit']} "
            f"({minute['tokens_remaining']} remaining)"
            if "tokens_consumed" in minute else "tokens: provider metadata only"
        )
    return (
        f"{request_text} | {minute_text} | {token_text} | "
        f"lifetime: {lifetime_consumed}/{lifetime_limit} | current run: {run_attempts}"
    )


def _score(samples, records):
    totals = {"tp": 0, "fp": 0, "fn": 0, "occupation_correct": 0, "occupation_total": 0,
              "negation_correct": 0, "negation_total": 0, "requirement_correct": 0,
              "requirement_total": 0, "mapping_correct": 0, "mapping_total": 0,
              "canonical_tp": 0, "canonical_fp": 0, "canonical_fn": 0,
              "phrase_fidelity_correct": 0, "phrase_fidelity_total": 0,
              "explicit_evidence_correct": 0, "explicit_evidence_total": 0,
              "unsupported_experience": 0, "experience_assertions": 0,
              "qualification_hallucinations": 0, "qualification_assertions": 0,
              "esco_occupation_selected": 0, "esco_occupation_ambiguous": 0}
    languages = {}
    for sample in samples:
        record = records.get(sample["id"])
        if not record or record.get("status") != "completed" or record.get("excluded_from_current_metrics"):
            continue
        skills, occupations, uris, negated, requirements = actual_extraction(record["prediction"])
        expected = sample["expected"]
        input_folded = sample.get("input", "").casefold()
        prediction = record["prediction"]
        extracted_items = prediction.get("extracted_skills", []) + prediction.get("extracted_occupations", [])
        for item in extracted_items:
            phrase = item.get("phrase", "").strip().casefold()
            if input_folded:
                totals["phrase_fidelity_total"] += 1
                totals["phrase_fidelity_correct"] += int(bool(phrase) and phrase in input_folded)
            if item.get("evidence") == "explicit" or item.get("explicit") is True:
                if input_folded:
                    totals["explicit_evidence_total"] += 1
                    totals["explicit_evidence_correct"] += int(bool(phrase) and phrase in input_folded)
        experience_markers = re.search(r"\b(?:experience|worked|years?|barsa|barsha)\b|वर्ष|अनुभव", input_folded)
        for _item in prediction.get("experience", []) if input_folded else []:
            totals["experience_assertions"] += 1
            totals["unsupported_experience"] += int(not experience_markers)
        expected_qualifications = normalized(expected.get("qualifications", []))
        for item in prediction.get("qualifications", []):
            totals["qualification_assertions"] += 1
            label = item.get("phrase", "").strip().casefold()
            totals["qualification_hallucinations"] += int(
                not expected_qualifications or not any(value in label or label in value for value in expected_qualifications)
            )
        expected_skills = normalized(expected.get("skills", []))
        canonical_skills = normalized(
            item.get("name", "")
            for item in record["prediction"].get("local_skill_suggestions", [])
        )
        expected_occupations = normalized(expected.get("occupations", []))
        group = languages.setdefault(sample.get("language", "unknown"), {"completed": 0, "tp": 0, "fp": 0, "fn": 0})
        group["completed"] += 1
        for target in (totals, group):
            target["tp"] += len(skills & expected_skills)
            target["fp"] += len(skills - expected_skills)
            target["fn"] += len(expected_skills - skills)
        totals["canonical_tp"] += len(canonical_skills & expected_skills)
        totals["canonical_fp"] += len(canonical_skills - expected_skills)
        totals["canonical_fn"] += len(expected_skills - canonical_skills)
        totals["occupation_total"] += 1
        totals["occupation_correct"] += int(bool(expected_occupations & occupations) or (not expected_occupations and not occupations))
        if expected.get("negated_skills"):
            totals["negation_total"] += 1
            totals["negation_correct"] += int(normalized(expected["negated_skills"]) == negated)
        expected_requirements = {
            **{skill: "required" for skill in expected.get("required_skills", [])},
            **{skill: "preferred" for skill in expected.get("preferred_skills", [])},
        }
        for skill, requirement in expected_requirements.items():
            totals["requirement_total"] += 1
            totals["requirement_correct"] += int(requirements.get(skill.casefold()) == requirement)
        expected_uris = normalized(expected.get("esco_concept_uris", []))
        if expected_uris:
            totals["mapping_total"] += 1
            totals["mapping_correct"] += int(bool(expected_uris & uris))
        for suggestion in prediction.get("occupation_suggestions", []):
            if len(suggestion.get("candidates", [])) > 1:
                totals["esco_occupation_ambiguous"] += 1
                totals["esco_occupation_selected"] += int(suggestion.get("concept") is not None)
    return totals, languages


def _prf(values):
    precision = values["tp"] / (values["tp"] + values["fp"]) if values["tp"] + values["fp"] else 0
    recall = values["tp"] / (values["tp"] + values["fn"]) if values["tp"] + values["fn"] else 0
    return {"precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0}


def build_report(samples, records, *, mode, run_attempts=0, budget=None):
    totals, language_raw = _score(samples, records)
    completed = sum(
        records.get(sample["id"], {}).get("status") == "completed"
        and not records.get(sample["id"], {}).get("excluded_from_current_metrics")
        for sample in samples
    )
    def is_internal_deferral(record):
        return (
            record.get("status") in {"error", "deferred"}
            and record.get("error") in {"quota_deferred", "quota_exhausted"}
            and record.get("telemetry", {}).get("attempts", 0) == 0
        )

    current_deferrals = sum(is_internal_deferral(records.get(sample["id"], {})) for sample in samples)
    historical_deferrals = sum(
        is_internal_deferral(history)
        for sample in samples
        for history in records.get(sample["id"], {}).get("history", [])
    )
    failures = sum(
        records.get(sample["id"], {}).get("status") == "error"
        and not is_internal_deferral(records.get(sample["id"], {}))
        for sample in samples
    )
    latencies = [records[sample["id"]]["latency_ms"] for sample in samples if records.get(sample["id"], {}).get("status") == "completed"]
    token_totals = {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "total_tokens": 0}
    token_available = False
    details = []
    for sample in samples:
        record = records.get(sample["id"])
        if record and record.get("excluded_from_current_metrics"):
            details.append({"id": sample["id"], "status": "excluded_incompatible_configuration",
                            "original_status": record.get("status"), "provenance": record.get("provenance")})
            continue
        if not record or record.get("status") != "completed":
            detail_status = "deferred_internal_quota" if record and is_internal_deferral(record) else record.get("status") if record else "pending"
            details.append({"id": sample["id"], "status": detail_status, "error": record.get("error") if record else None})
            continue
        telemetry = record.get("telemetry", {})
        token_available |= telemetry.get("token_metadata_available", False)
        for key in token_totals:
            token_totals[key] += telemetry.get(key, 0)
        skills, occupations, _, negated, requirements = actual_extraction(record["prediction"])
        details.append({"id": sample["id"], "status": "completed", "expected": sample["expected"],
                        "actual": {"skills": sorted(skills), "occupations": sorted(occupations),
                                   "negated_skills": sorted(negated), "requirements": requirements,
                                   "local_matches": record["prediction"].get("local_skill_suggestions", []),
                                   "esco_matches": record["prediction"].get("esco_skill_suggestions", []),
                                   "unresolved_terms": record["prediction"].get("unresolved_terms", [])},
                        "latency_ms": record["latency_ms"],
                        "current_run_provider_attempts": telemetry.get("current_run_attempts", telemetry.get("attempts", 0)),
                        "historical_provider_attempts": telemetry.get("historical_attempts", 0),
                        "cumulative_provider_attempts": telemetry.get("attempts", 0),
                        "historical_cumulative_latency_ms": record.get("historical_cumulative_latency_ms", 0),
                        "cumulative_sample_latency_ms": record.get("cumulative_sample_latency_ms", record["latency_ms"]),
                        "timing": record.get("timing"),
                        "usage": {key: telemetry.get(key, 0) for key in token_totals}, "provenance": record.get("provenance")})
    latency = None
    if latencies:
        ordered = sorted(latencies)
        latency = {"average_ms": round(statistics.mean(ordered), 2), "median_ms": round(statistics.median(ordered), 2),
                   "min_ms": ordered[0], "max_ms": ordered[-1]}
    prf = _prf(totals)
    canonical_prf = _prf({
        "tp": totals["canonical_tp"], "fp": totals["canonical_fp"],
        "fn": totals["canonical_fn"],
    })
    quality_available = completed > 0
    return {
        "mode": mode, "evaluation_methodology_version": "quality-v5",
        "selected_samples": len(samples), "completed_samples": completed,
        "provider_failure_count": failures,
        "current_internal_quota_deferral_count": current_deferrals,
        "historical_internal_quota_deferral_count": historical_deferrals,
        "internal_quota_deferral_count": current_deferrals + historical_deferrals,
        "completion_rate": round(completed / len(samples), 4) if samples else 0,
        "raw_extraction_precision": prf["precision"] if quality_available else None,
        "raw_extraction_recall": prf["recall"] if quality_available else None,
        "raw_extraction_f1": prf["f1"] if quality_available else None,
        "extraction_precision": prf["precision"] if quality_available else None,
        "extraction_recall": prf["recall"] if quality_available else None,
        "extraction_f1": prf["f1"] if quality_available else None,
        "canonical_local_mapping_precision": canonical_prf["precision"] if quality_available else None,
        "canonical_local_mapping_recall": canonical_prf["recall"] if quality_available else None,
        "canonical_local_mapping_f1": canonical_prf["f1"] if quality_available else None,
        "occupation_accuracy": round(totals["occupation_correct"] / totals["occupation_total"], 4) if totals["occupation_total"] else None,
        "negation_accuracy": round(totals["negation_correct"] / totals["negation_total"], 4) if totals["negation_total"] else None,
        "requirement_accuracy": round(totals["requirement_correct"] / totals["requirement_total"], 4) if totals["requirement_total"] else None,
        "original_phrase_fidelity": round(totals["phrase_fidelity_correct"] / totals["phrase_fidelity_total"], 4) if totals["phrase_fidelity_total"] else None,
        "explicit_evidence_accuracy": round(totals["explicit_evidence_correct"] / totals["explicit_evidence_total"], 4) if totals["explicit_evidence_total"] else None,
        "unsupported_experience_rate": round(totals["unsupported_experience"] / totals["experience_assertions"], 4) if totals["experience_assertions"] else None,
        "qualification_hallucination_rate": round(totals["qualification_hallucinations"] / totals["qualification_assertions"], 4) if totals["qualification_assertions"] else None,
        "esco_mapping_accuracy": round(totals["mapping_correct"] / totals["mapping_total"], 4) if totals["mapping_total"] else None,
        "esco_occupation_disambiguation_coverage": round(totals["esco_occupation_selected"] / totals["esco_occupation_ambiguous"], 4) if totals["esco_occupation_ambiguous"] else None,
        "json_validity": 1.0 if completed else None,
        "successful_response_json_validity": 1.0 if completed else None,
        "overall_valid_output_coverage": round(completed / len(samples), 4) if samples else None,
        "legacy_json_validity": round(completed / len(samples), 4) if quality_available else None,
        "zero_division_convention": (
            "Precision, recall, and F1 are 0 when their mathematical denominator is 0; "
            "applicability is reported separately through metric_counts."
        ),
        "metric_counts": {
            "raw_exact_skill": {"tp": totals["tp"], "fp": totals["fp"], "fn": totals["fn"], "applicable_samples": completed},
            "canonical_local_mapping": {"tp": totals["canonical_tp"], "fp": totals["canonical_fp"], "fn": totals["canonical_fn"], "applicable_samples": completed},
            "occupation_accuracy": {"correct": totals["occupation_correct"], "denominator": totals["occupation_total"]},
            "negation_accuracy": {"correct": totals["negation_correct"], "denominator": totals["negation_total"]},
            "requirement_accuracy": {"correct": totals["requirement_correct"], "denominator": totals["requirement_total"]},
            "original_phrase_fidelity": {"correct": totals["phrase_fidelity_correct"], "denominator": totals["phrase_fidelity_total"]},
            "explicit_evidence_accuracy": {"correct": totals["explicit_evidence_correct"], "denominator": totals["explicit_evidence_total"]},
            "unsupported_experience": {"unsupported": totals["unsupported_experience"], "denominator": totals["experience_assertions"]},
            "qualification_hallucination": {"hallucinated": totals["qualification_hallucinations"], "denominator": totals["qualification_assertions"]},
            "esco_skill_mapping": {"correct": totals["mapping_correct"], "denominator": totals["mapping_total"]},
            "esco_occupation_disambiguation": {"selected": totals["esco_occupation_selected"], "denominator": totals["esco_occupation_ambiguous"]},
            "successful_response_json": {"valid": completed, "denominator": completed},
            "overall_valid_output": {"valid": completed, "denominator": len(samples)},
        },
        "latency": latency,
        "provider_requests_this_run": run_attempts, "lifetime_requests_consumed": budget.attempts if budget else run_attempts,
        "provider_requests": run_attempts,
        "lifetime_requests_remaining": budget.max_attempts - budget.attempts if budget else None,
        "quota": budget.quota_snapshot() if budget else None, "token_usage_available": token_available,
        "token_usage": token_totals if token_available else None,
        "by_language": {language: {**_prf(values), "completed": values["completed"]} for language, values in language_raw.items()},
        "details": details,
    }


def validate_or_upgrade_state(
    state, *, dataset_path, dataset_hash, model_id, config_hash, lifetime_budget,
    allow_config_transition=False, thinking_level=None, max_adapter_retries=None, provider_name="gemini",
):
    state.setdefault("provider", "gemini")
    if state.get("version") == 1:
        if state.get("dataset") != str(dataset_path) or state.get("request_budget") != lifetime_budget:
            raise CommandError("Legacy state does not match this dataset or lifetime budget.")
        state.update({"version": STATE_VERSION, "dataset_hash": dataset_hash, "model_id": model_id,
                      "evaluation_config_hash": config_hash, "lifetime_request_ceiling": lifetime_budget,
                      "migration": {"from_version": 1, "preserved_attempts": state.get("request_attempts_total", 0)}})
    bindings = {"provider": provider_name, "dataset": str(dataset_path), "dataset_hash": dataset_hash, "model_id": model_id,
                "lifetime_request_ceiling": lifetime_budget}
    for key, expected in bindings.items():
        if state.get(key) != expected:
            raise CommandError(f"State binding mismatch: {key}.")
    state.setdefault("records", {})
    old_hash = state.get("evaluation_config_hash")
    if old_hash != config_hash:
        if not allow_config_transition:
            raise CommandError("State binding mismatch: evaluation_config_hash.")
        transitioned_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        state.setdefault("configuration_history", []).append({
            "from_hash": old_hash, "to_hash": config_hash,
            "reason": "Explicit transition to provider schema, retry policy, and scoring methodology.",
            "thinking_level": thinking_level, "max_adapter_retries": max_adapter_retries,
            "transitioned_at": transitioned_at,
            "preserved_request_attempts": state.get("request_attempts_total", 0),
        })
        for record in state["records"].values():
            record.setdefault("provenance", {})["evaluation_config_hash"] = old_hash
            record["provenance"]["compatible_with_current_configuration"] = False
            record["excluded_from_current_metrics"] = True
        state["evaluation_config_hash"] = config_hash
        state["active_configuration"] = {
            "model": model_id, "thinking_level": thinking_level,
            "max_adapter_retries": max_adapter_retries,
            "provider_schema": "compact-v1",
            "evaluation_config_hash": config_hash,
        }
    return state


class Command(BaseCommand):
    help = "Score NLP predictions against the versioned multilingual evaluation set."

    def add_arguments(self, parser):
        parser.add_argument("--provider", choices=["gemini", "groq"], default=None)
        parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
        parser.add_argument("--predictions")
        parser.add_argument("--report-from-state", action="store_true")
        parser.add_argument("--live", action="store_true")
        parser.add_argument("--sample-id", action="append", dest="sample_ids")
        parser.add_argument("--representative", action="store_true")
        parser.add_argument("--limit", type=int)
        parser.add_argument("--request-budget", type=int, default=15, help="Lifetime state-file request ceiling.")
        parser.add_argument("--daily-request-limit", type=int, default=15)
        parser.add_argument("--requests-per-minute", type=int, default=4)
        parser.add_argument("--minimum-attempt-interval", type=float, default=15.1)
        parser.add_argument("--state")
        parser.add_argument("--quota-state", help="Shared durable quota ledger required for live runs.")
        parser.add_argument("--reuse-state", action="append", default=[])
        parser.add_argument("--output")
        parser.add_argument("--verbose-progress", action="store_true")
        parser.add_argument("--allow-config-transition", action="store_true")
        parser.add_argument("--max-adapter-retries", type=int)
        parser.add_argument("--run-request-budget", type=int, help="Maximum outbound attempts in this invocation.")

    def progress(self, message):
        self.stdout.write(message)
        if hasattr(self.stdout, "flush"):
            self.stdout.flush()

    def handle(self, *args, **options):
        selected_modes = sum(bool(value) for value in (
            options["live"], options["predictions"], options["report_from_state"]
        ))
        if selected_modes == 0:
            raise CommandError("Offline by default: provide --predictions or --report-from-state, or explicitly use --live.")
        if selected_modes > 1:
            raise CommandError("Choose exactly one of --live, --predictions, or --report-from-state.")
        if options["report_from_state"] and not options["state"]:
            raise CommandError("--report-from-state requires --state.")
        if options["live"] and (not options["state"] or not options["quota_state"]):
            raise CommandError("Live evaluation requires --state and shared --quota-state paths.")
        if min(options["request_budget"], options["daily_request_limit"], options["requests_per_minute"]) < 1:
            raise CommandError("Request limits must be positive.")
        provider_name = options["provider"] or settings.NLP_PROVIDER
        provider_config = settings.GEMINI_NLP if provider_name == "gemini" else settings.GROQ_NLP
        if options["daily_request_limit"] > provider_config["REQUESTS_PER_DAY"]:
            raise CommandError("--daily-request-limit exceeds configured RPD.")
        if options["requests_per_minute"] > provider_config["REQUESTS_PER_MINUTE"]:
            raise CommandError("--requests-per-minute exceeds configured RPM.")
        if options["minimum_attempt_interval"] < 0:
            raise CommandError("--minimum-attempt-interval cannot be negative.")
        if options["max_adapter_retries"] is not None and options["max_adapter_retries"] < 0:
            raise CommandError("--max-adapter-retries cannot be negative.")
        if options["run_request_budget"] is not None and options["run_request_budget"] < 1:
            raise CommandError("--run-request-budget must be at least 1.")

        dataset_path = Path(options["dataset"]).resolve()
        dataset_hash = file_sha256(dataset_path)
        model_id = provider_config["MODEL"]
        max_retries = provider_config["MAX_RETRIES"] if options["max_adapter_retries"] is None else options["max_adapter_retries"]
        reasoning = provider_config.get("THINKING_LEVEL", provider_config.get("REASONING_EFFORT"))
        temperature = provider_config.get("TEMPERATURE")
        config_hash = evaluation_config_hash(model_id, thinking_level=reasoning, max_retries=max_retries,
                                             provider_name=provider_name, temperature=temperature)
        all_samples = json.loads(dataset_path.read_text(encoding="utf-8"))
        samples = select_samples(all_samples, sample_ids=options["sample_ids"], representative=options["representative"], limit=options["limit"])
        state_path = Path(options["state"]).resolve() if options["state"] else None
        state = {"version": STATE_VERSION, "provider": provider_name, "dataset": str(dataset_path), "dataset_hash": dataset_hash,
                 "model_id": model_id, "evaluation_config_hash": config_hash,
                 "active_configuration": {"provider": provider_name, "model": model_id, "thinking_level": reasoning,
                                          "temperature": temperature,
                                          "max_adapter_retries": max_retries,
                                          "evaluation_config_hash": config_hash},
                 "lifetime_request_ceiling": options["request_budget"], "request_attempts_total": 0, "records": {}}
        legacy_attempts = 0
        if state_path and state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            legacy_attempts = state.get("request_attempts_total", 0) if state.get("version") == 1 else 0
            state = validate_or_upgrade_state(state, dataset_path=dataset_path, dataset_hash=dataset_hash,
                                              model_id=model_id, config_hash=config_hash, lifetime_budget=options["request_budget"],
                                              allow_config_transition=options["allow_config_transition"],
                                              thinking_level=reasoning, max_adapter_retries=max_retries,
                                              provider_name=provider_name)
            if not options["report_from_state"]:
                atomic_json_write(state_path, state)
        records = state["records"]
        reused_legacy_attempts = []
        state.setdefault("reuse_imports", {})
        for reuse_path in options["reuse_state"]:
            resolved_reuse_path = Path(reuse_path).resolve()
            reused = json.loads(resolved_reuse_path.read_text(encoding="utf-8"))
            if reused.get("version") == 1 and reused.get("request_attempts_total", 0):
                reused_legacy_attempts.append((
                    reused["request_attempts_total"],
                    datetime.fromtimestamp(Path(reuse_path).stat().st_mtime, timezone.utc),
                ))
            reused_budget = reused.get("lifetime_request_ceiling", reused.get("request_budget"))
            reused = validate_or_upgrade_state(reused, dataset_path=dataset_path, dataset_hash=dataset_hash,
                                               model_id=model_id, config_hash=config_hash, lifetime_budget=reused_budget,
                                               provider_name=provider_name)
            if reused.get("provider", "gemini") != provider_name:
                raise CommandError("Cannot reuse predictions from a different provider.")
            reuse_key = f"{resolved_reuse_path}:{reused.get('dataset_hash')}:{reused.get('evaluation_config_hash')}"
            if reuse_key not in state["reuse_imports"]:
                reused_attempts = reused.get("request_attempts_total", 0)
                if state["request_attempts_total"] + reused_attempts > options["request_budget"]:
                    raise CommandError("Reused historical attempts exceed the target lifetime request budget.")
                state["request_attempts_total"] += reused_attempts
                state["reuse_imports"][reuse_key] = {
                    "source": str(resolved_reuse_path), "request_attempts": reused_attempts,
                    "imported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "shared_quota_accounting": "already_present_not_reimported",
                }
            for sample_id, record in reused["records"].items():
                if record.get("status") == "completed" and sample_id not in records:
                    original_provenance = record.get("provenance", {})
                    records[sample_id] = {**record, "provenance": {
                        **original_provenance, "reused_from": str(resolved_reuse_path),
                        "source_pipeline_revision": original_provenance.get("pipeline_revision", "unrecorded"),
                    }}

        if options["reuse_state"] and state_path:
            atomic_json_write(state_path, state)

        run_attempts = 0
        budget = None
        interrupted = False
        if options["live"]:
            quota = None if provider_name == "groq" else PersistentEvaluationQuota(
                Path(options["quota_state"]).resolve(), daily_limit=options["daily_request_limit"],
                rpm_limit=options["requests_per_minute"], minimum_interval_seconds=options["minimum_attempt_interval"])
            if quota is not None and legacy_attempts:
                quota.import_legacy_attempts(
                    legacy_attempts,
                    occurred_at=datetime.fromtimestamp(state_path.stat().st_mtime, timezone.utc),
                )
            if quota is not None:
                for count, occurred_at in reused_legacy_attempts:
                    quota.import_legacy_attempts(count, occurred_at=occurred_at)
            initial_attempts = state.get("request_attempts_total", 0)

            def persist(attempts):
                state["request_attempts_total"] = attempts
                atomic_json_write(state_path, state)

            def pause(seconds):
                if options["verbose_progress"]:
                    self.progress(f"Pacing: waiting {seconds:.1f}s before next outbound attempt.")

            budget = GeminiRequestBudget(options["request_budget"], initial_attempts=initial_attempts,
                                         minimum_interval_seconds=options["minimum_attempt_interval"], on_record=persist,
                                         quota_ledger=quota, on_pause=pause,
                                         max_run_attempts=options["run_request_budget"])
            if provider_name == "gemini":
                provider = GeminiProvider(config={**settings.GEMINI_NLP, "ENABLED": True,
                                                   "MAX_RETRIES": max_retries, "CIRCUIT_BREAKER_PATH": ""},
                                           request_budget=budget)
            else:
                provider = GroqProvider(config={**settings.GROQ_NLP, "ENABLED": True,
                                                 "MAX_RETRIES": 0,
                                                 "REQUESTS_PER_DAY": options["daily_request_limit"],
                                                 "REQUESTS_PER_MINUTE": options["requests_per_minute"],
                                                 "QUOTA_LEDGER_PATH": str(Path(options["quota_state"]).resolve()),
                                                 "CIRCUIT_BREAKER_PATH": ""},
                                        request_budget=budget, workload="evaluation")
                if getattr(provider, "shared_quota", None):
                    budget.external_quota_snapshot = provider.shared_quota.snapshot
            pending = [
                sample for sample in samples
                if records.get(sample["id"], {}).get("status") != "completed"
                or records.get(sample["id"], {}).get("excluded_from_current_metrics")
            ]
            try:
                for position, sample in enumerate(pending, 1):
                    previous_record = records.get(sample["id"], {})
                    if options["verbose_progress"]:
                        self.progress(f"\n[{position}/{len(pending)}] {sample['id']} ({sample.get('language', 'unknown')})")
                        self.progress(f"Input: {sample['input']}")
                        self.progress(f"Expected occupations: {sample['expected'].get('occupations', [])}")
                        self.progress(f"Expected skills: {sample['expected'].get('skills', [])}")
                        self.progress(f"Expected required: {sample['expected'].get('required_skills', [])} | preferred: {sample['expected'].get('preferred_skills', [])}")
                    before = provider.telemetry()["attempts"]
                    pacing_before = budget.pacing_wait_seconds
                    provider_quota_wait_before = provider.telemetry().get("quota_wait_seconds", 0)
                    started = time.perf_counter()
                    try:
                        prediction = analyze_occupational_text(sample["input"], context=sample.get("context", "worker"), provider=provider)
                        new_attempts = provider.telemetry()["attempt_log"][before:]
                        historical_attempts = previous_record.get("telemetry", {}).get("attempt_log", [])
                        attempts = historical_attempts + new_attempts
                        telemetry = {"attempts": len(attempts), "input_tokens": sum(x["usage"]["input_tokens"] or 0 for x in attempts),
                                     "output_tokens": sum(x["usage"]["output_tokens"] or 0 for x in attempts),
                                     "reasoning_tokens": sum(x["usage"].get("reasoning_tokens") or 0 for x in attempts),
                                     "total_tokens": sum(x["usage"]["total_tokens"] or 0 for x in attempts),
                                     "token_metadata_available": any(x["usage"]["total_tokens"] is not None for x in attempts),
                                     "historical_attempts": len(historical_attempts), "current_run_attempts": len(new_attempts),
                                     "attempt_log": attempts, "current_run_attempt_log": new_attempts}
                        current_latency = round((time.perf_counter() - started) * 1000, 2)
                        provider_latency = round(sum(x.get("latency_ms") or 0 for x in new_attempts), 2)
                        pacing_wait_ms = round((
                            budget.pacing_wait_seconds - pacing_before
                            + provider.telemetry().get("quota_wait_seconds", 0) - provider_quota_wait_before
                        ) * 1000, 2)
                        local_processing_ms = round(max(current_latency - provider_latency - pacing_wait_ms, 0), 2)
                        historical_latency = previous_record.get("cumulative_sample_latency_ms", previous_record.get("latency_ms", 0))
                        provider_error = prediction.get("provider_error")
                        status = (
                            "completed" if not provider_error else
                            "deferred" if provider_error == "quota_deferred" and not new_attempts else
                            "error"
                        )
                        record = {"status": status,
                                  "latency_ms": current_latency,
                                  "current_sample_latency_ms": current_latency,
                                  "historical_cumulative_latency_ms": historical_latency,
                                  "cumulative_sample_latency_ms": round(historical_latency + current_latency, 2),
                                  "timing": {"provider_request_latency_ms": provider_latency,
                                             "quota_pacing_wait_ms": pacing_wait_ms,
                                             "local_processing_latency_ms": local_processing_ms,
                                             "total_sample_wall_clock_ms": current_latency},
                                  "telemetry": telemetry,
                                  "prediction": prediction, "provenance": {
                                      "state": str(state_path), "provider": provider_name, "model": model_id,
                                      "thinking_level": reasoning, "temperature": temperature,
                                      "pipeline_revision": PIPELINE_REVISION,
                                      "evaluation_config_hash": config_hash,
                                      "compatible_with_current_configuration": True,
                                      "historical_attempt_count": previous_record.get("telemetry", {}).get("attempts", 0),
                                      "current_attempt_count": len(new_attempts),
                                  }}
                        if previous_record:
                            prior = {key: value for key, value in previous_record.items() if key != "history"}
                            record["history"] = [*previous_record.get("history", []), prior]
                        if provider_error:
                            record["error"] = provider_error
                        records[sample["id"]] = record
                    except Exception as exc:
                        failed = {"status": "error", "error": getattr(exc, "code", exc.__class__.__name__),
                                  "latency_ms": round((time.perf_counter() - started) * 1000, 2)}
                        if previous_record:
                            prior = {key: value for key, value in previous_record.items() if key != "history"}
                            failed["history"] = [*previous_record.get("history", []), prior]
                        records[sample["id"]] = failed
                    finally:
                        run_attempts = budget.attempts - initial_attempts
                        atomic_json_write(state_path, state)
                    if options["verbose_progress"]:
                        record = records[sample["id"]]
                        prediction = record.get("prediction", {})
                        skills, occupations, _, negated, requirements = actual_extraction(prediction)
                        current = build_report(samples, records, mode="live", run_attempts=run_attempts, budget=budget)
                        quota_view = budget.quota_snapshot()
                        status_detail = (
                            "valid JSON" if record["status"] == "completed" else
                            "internal quota deferral; no outbound request" if record["status"] == "deferred" else
                            "provider failure"
                        )
                        self.progress(f"Status: {record['status']} ({status_detail})")
                        self.progress(f"Extraction result: {sample_outcome(sample, prediction) if record['status'] == 'completed' else 'not scored (provider failure)'}")
                        self.progress(f"Predicted occupations: {sorted(occupations)}")
                        self.progress(f"Predicted skills: {sorted(skills)} | required/preferred: {requirements} | negated: {sorted(negated)}")
                        self.progress(f"Local matches: {prediction.get('local_skill_suggestions', [])}")
                        self.progress(f"ESCO matches: {prediction.get('esco_skill_suggestions', [])}")
                        self.progress(f"Unresolved: {prediction.get('unresolved_terms', [])}")
                        tokens = record.get("telemetry", {}).get("total_tokens") if record.get("telemetry", {}).get("token_metadata_available") else "unavailable"
                        self.progress(
                            f"Current sample latency: {record.get('current_sample_latency_ms', record.get('latency_ms'))} ms | "
                            f"current-run attempts: {record.get('telemetry', {}).get('current_run_attempts', 0)} | "
                            f"historical attempts: {record.get('telemetry', {}).get('historical_attempts', 0)} | "
                            f"cumulative latency: {record.get('cumulative_sample_latency_ms', record.get('latency_ms'))} ms | tokens: {tokens}"
                        )
                        self.progress(quota_progress(
                            quota_view, lifetime_consumed=budget.attempts,
                            lifetime_limit=budget.max_attempts, run_attempts=run_attempts,
                        ))
                        self.progress(
                            f"Completion: {current['completion_rate']:.1%} | "
                            f"P/R/F1: {current['extraction_precision']}/{current['extraction_recall']}/{current['extraction_f1']}"
                        )
                    if records[sample["id"]]["status"] in {"error", "deferred"}:
                        break
            except KeyboardInterrupt:
                interrupted = True
                atomic_json_write(state_path, state)
                self.progress("Interrupted safely; state preserved. Re-run the same command to resume.")
        elif options["predictions"]:
            predictions = json.loads(Path(options["predictions"]).read_text(encoding="utf-8"))
            for sample in samples:
                if sample["id"] in predictions:
                    records[sample["id"]] = {"status": "completed", "prediction": predictions[sample["id"]], "latency_ms": 0, "telemetry": {"attempts": 0}}

        report_mode = "live" if options["live"] else "persisted_state" if options["report_from_state"] else "offline_predictions"
        report = build_report(samples, records, mode=report_mode, run_attempts=run_attempts, budget=budget)
        if options["report_from_state"]:
            consumed = state.get("request_attempts_total", 0)
            report.update({"provider_requests_this_run": 0, "provider_requests": consumed,
                           "lifetime_requests_consumed": consumed,
                           "lifetime_requests_remaining": max(options["request_budget"] - consumed, 0),
                           "source_state": str(state_path), "report_generation": "offline_persisted_predictions_only"})
        report.update({"provider": provider_name, "dataset_hash": dataset_hash, "model_id": model_id,
                       "evaluation_config_hash": config_hash, "interrupted": interrupted})
        if options["output"]:
            atomic_json_write(Path(options["output"]), report)
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
