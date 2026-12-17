"""Evaluate multilingual occupational extraction offline or in bounded live runs."""

import json
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from taxonomy.gemini_provider import GeminiProvider, GeminiRequestBudget
from taxonomy.nlp_services import analyze_occupational_text


DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "data" / "nlp_evaluation_v1.json"
REPRESENTATIVE_PREFIXES = ("en-", "ne-", "rn-", "mx-", "an-")


def normalized(values):
    return {str(value).strip().casefold() for value in values if str(value).strip()}


def atomic_json_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def select_samples(samples, *, sample_ids, representative, limit):
    by_id = {sample["id"]: sample for sample in samples}
    if sample_ids:
        missing = [sample_id for sample_id in sample_ids if sample_id not in by_id]
        if missing:
            raise CommandError(f"Unknown sample id(s): {', '.join(missing)}")
        samples = [by_id[sample_id] for sample_id in sample_ids]
    elif representative:
        samples = [
            next(sample for sample in samples if sample["id"].startswith(prefix))
            for prefix in REPRESENTATIVE_PREFIXES
        ]
    if limit is not None:
        if limit < 1:
            raise CommandError("--limit must be at least 1.")
        samples = samples[:limit]
    return samples


def actual_extraction(prediction):
    skills = [
        item.get("normalized_english", "")
        for item in prediction.get("extracted_skills", [])
        if not item.get("negated", False)
    ]
    if not skills:
        skills = prediction.get("skills", [])
    occupations = [
        item.get("normalized_english", "")
        for item in prediction.get("extracted_occupations", [])
    ] or prediction.get("occupations", [])
    uris = [
        item.get("concept_uri", "")
        for item in prediction.get("esco_skill_suggestions", [])
    ] + prediction.get("esco_concept_uris", [])
    return normalized(skills), normalized(occupations), normalized(uris)


def build_report(samples, records, *, mode, run_attempts=0):
    true_positive = false_positive = false_negative = 0
    occupation_correct = mapping_correct = mapping_total = valid = 0
    latencies = []
    details = []
    cumulative_attempts = 0
    token_totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    token_metadata_available = False
    for sample in samples:
        record = records.get(sample["id"])
        if not record or record.get("status") != "completed":
            details.append({
                "id": sample["id"],
                "status": record.get("status") if record else "pending",
                "error": record.get("error") if record else None,
            })
            continue
        prediction = record["prediction"]
        valid += 1
        latencies.append(record["latency_ms"])
        telemetry = record.get("telemetry", {})
        cumulative_attempts += telemetry.get("attempts", 0)
        token_metadata_available |= telemetry.get("token_metadata_available", False)
        for key in token_totals:
            token_totals[key] += telemetry.get(key, 0)

        actual_skills, actual_occupations, actual_uris = actual_extraction(prediction)
        expected = sample["expected"]
        expected_skills = normalized(expected.get("skills", []))
        expected_occupations = normalized(expected.get("occupations", []))
        expected_uris = normalized(expected.get("esco_concept_uris", []))
        true_positive += len(actual_skills & expected_skills)
        false_positive += len(actual_skills - expected_skills)
        false_negative += len(expected_skills - actual_skills)
        occupation_correct += int(
            bool(expected_occupations & actual_occupations)
            or (not expected_occupations and not actual_occupations)
        )
        if expected_uris:
            mapping_total += 1
            mapping_correct += int(bool(expected_uris & actual_uris))
        details.append({
            "id": sample["id"],
            "status": "completed",
            "expected": expected,
            "actual": {
                "skills": sorted(actual_skills),
                "occupations": sorted(actual_occupations),
                "local_matches": prediction.get("local_skill_suggestions", []),
                "esco_matches": prediction.get("esco_skill_suggestions", []),
                "negated_skills": prediction.get("negated_skills", []),
                "unresolved_terms": prediction.get("unresolved_terms", []),
            },
            "latency_ms": record["latency_ms"],
            "provider_attempts": telemetry.get("attempts", 0),
            "usage": {key: telemetry.get(key, 0) for key in token_totals},
        })

    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0
    return {
        "mode": mode,
        "selected_samples": len(samples),
        "completed_samples": valid,
        "extraction_precision": round(precision, 4),
        "extraction_recall": round(recall, 4),
        "extraction_f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0,
        "occupation_accuracy": round(occupation_correct / valid, 4) if valid else 0,
        "esco_mapping_accuracy": round(mapping_correct / mapping_total, 4) if mapping_total else None,
        "json_validity": round(valid / len(samples), 4) if samples else 0,
        "average_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0,
        "provider_requests_this_run": run_attempts,
        "provider_requests": run_attempts,
        "provider_requests_in_completed_records": cumulative_attempts,
        "token_usage_available": token_metadata_available,
        "token_usage": token_totals if token_metadata_available else None,
        "details": details,
    }


class Command(BaseCommand):
    help = "Score NLP predictions against the versioned multilingual evaluation set."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
        parser.add_argument("--predictions", help="Offline JSON results keyed by sample id.")
        parser.add_argument("--live", action="store_true", help="Explicitly call the configured provider.")
        parser.add_argument("--sample-id", action="append", dest="sample_ids")
        parser.add_argument("--representative", action="store_true")
        parser.add_argument("--limit", type=int)
        parser.add_argument("--request-budget", type=int, default=15)
        parser.add_argument("--minimum-attempt-interval", type=float, default=15.1)
        parser.add_argument("--state", help="Resumable live state JSON path.")
        parser.add_argument("--output", help="Optional JSON report path.")

    def handle(self, *args, **options):
        if options["live"] and options["predictions"]:
            raise CommandError("Choose either --live or --predictions.")
        if not options["live"] and not options["predictions"]:
            raise CommandError("Offline by default: provide --predictions, or explicitly use --live.")
        if options["live"] and not options["state"]:
            raise CommandError("Live evaluation requires --state so partial results are preserved.")
        if not 1 <= options["request_budget"] <= settings.GEMINI_NLP["REQUESTS_PER_DAY"]:
            raise CommandError(
                f"--request-budget must be between 1 and {settings.GEMINI_NLP['REQUESTS_PER_DAY']}."
            )
        if options["minimum_attempt_interval"] < 0:
            raise CommandError("--minimum-attempt-interval cannot be negative.")

        dataset_path = Path(options["dataset"]).resolve()
        all_samples = json.loads(dataset_path.read_text(encoding="utf-8"))
        samples = select_samples(
            all_samples,
            sample_ids=options["sample_ids"],
            representative=options["representative"],
            limit=options["limit"],
        )
        if not samples:
            raise CommandError("No evaluation samples selected.")

        records = {}
        state_path = Path(options["state"]) if options["state"] else None
        state = {
            "version": 1,
            "dataset": str(dataset_path),
            "request_budget": options["request_budget"],
            "request_attempts_total": 0,
            "records": records,
        }
        if state_path and state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("dataset") != str(dataset_path):
                raise CommandError("State file belongs to a different evaluation dataset.")
            if state.get("request_budget") != options["request_budget"]:
                raise CommandError("State file uses a different request budget.")
            records = state.setdefault("records", {})

        run_attempts = 0
        if options["live"]:
            initial_attempts = state.get("request_attempts_total", 0)

            def persist_attempts(attempts):
                state["request_attempts_total"] = attempts
                atomic_json_write(state_path, state)

            budget = GeminiRequestBudget(
                options["request_budget"],
                initial_attempts=initial_attempts,
                minimum_interval_seconds=options["minimum_attempt_interval"],
                on_record=persist_attempts,
            )
            live_config = {**settings.GEMINI_NLP, "ENABLED": True}
            provider = GeminiProvider(config=live_config, request_budget=budget)
            for sample in samples:
                if records.get(sample["id"], {}).get("status") == "completed":
                    continue
                before = provider.telemetry()["attempts"]
                started = time.perf_counter()
                try:
                    prediction = analyze_occupational_text(
                        sample["input"],
                        context=sample.get("context", "worker"),
                        provider=provider,
                    )
                    attempt_slice = provider.telemetry()["attempt_log"][before:]
                    sample_telemetry = {
                        "attempts": len(attempt_slice),
                        "input_tokens": sum(item["usage"]["input_tokens"] or 0 for item in attempt_slice),
                        "output_tokens": sum(item["usage"]["output_tokens"] or 0 for item in attempt_slice),
                        "total_tokens": sum(item["usage"]["total_tokens"] or 0 for item in attempt_slice),
                        "token_metadata_available": any(
                            item["usage"]["total_tokens"] is not None for item in attempt_slice
                        ),
                        "attempt_log": attempt_slice,
                    }
                    record = {
                        "status": "completed" if not prediction.get("provider_error") else "error",
                        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                        "telemetry": sample_telemetry,
                    }
                    if prediction.get("provider_error"):
                        record["error"] = prediction["provider_error"]
                        record["prediction"] = prediction
                    else:
                        record["prediction"] = prediction
                    records[sample["id"]] = record
                except Exception as exc:
                    records[sample["id"]] = {
                        "status": "error",
                        "error": getattr(exc, "code", exc.__class__.__name__),
                        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    }
                finally:
                    run_attempts = budget.attempts - initial_attempts
                    atomic_json_write(state_path, state)
                if records[sample["id"]]["status"] == "error":
                    break
        else:
            predictions = json.loads(Path(options["predictions"]).read_text(encoding="utf-8"))
            for sample in samples:
                if sample["id"] in predictions:
                    records[sample["id"]] = {
                        "status": "completed",
                        "prediction": predictions[sample["id"]],
                        "latency_ms": 0,
                        "telemetry": {"attempts": 0},
                    }

        report = build_report(
            samples,
            records,
            mode="live" if options["live"] else "offline_predictions",
            run_attempts=run_attempts,
        )
        if options["output"]:
            atomic_json_write(Path(options["output"]), report)
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
