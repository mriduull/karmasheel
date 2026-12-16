"""Evaluate multilingual occupational extraction without requiring live API use."""

import json
import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from taxonomy.nlp_services import analyze_occupational_text


DEFAULT_DATASET = Path(__file__).resolve().parents[3] / "data" / "nlp_evaluation_v1.json"


def normalized(values):
    return {str(value).strip().casefold() for value in values if str(value).strip()}


class Command(BaseCommand):
    help = "Score NLP predictions against the versioned 50-sample evaluation set."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
        parser.add_argument("--predictions", help="Offline JSON results keyed by sample id.")
        parser.add_argument("--live", action="store_true", help="Explicitly call the configured provider.")
        parser.add_argument("--limit", type=int)
        parser.add_argument("--output", help="Optional path for the JSON report.")

    def handle(self, *args, **options):
        if options["live"] and options["predictions"]:
            raise CommandError("Choose either --live or --predictions.")
        if not options["live"] and not options["predictions"]:
            raise CommandError("Offline by default: provide --predictions, or explicitly use --live.")

        samples = json.loads(Path(options["dataset"]).read_text(encoding="utf-8"))
        if options["limit"] is not None:
            if options["limit"] < 1:
                raise CommandError("--limit must be at least 1.")
            samples = samples[: options["limit"]]
        predictions = {}
        if options["predictions"]:
            predictions = json.loads(Path(options["predictions"]).read_text(encoding="utf-8"))

        true_positive = false_positive = false_negative = 0
        occupation_correct = mapping_correct = mapping_total = valid = requests = 0
        latencies = []
        details = []
        for sample in samples:
            started = time.perf_counter()
            try:
                if options["live"]:
                    prediction = analyze_occupational_text(
                        sample["input"], context=sample.get("context", "worker")
                    )
                    requests += 1
                else:
                    prediction = predictions[sample["id"]]
                valid += 1
            except (KeyError, TypeError, ValueError) as exc:
                prediction = {}
                details.append({"id": sample["id"], "valid": False, "error": str(exc)})
            latency = (time.perf_counter() - started) * 1000
            latencies.append(latency)

            expected = sample["expected"]
            actual_skills = normalized(prediction.get("skills", []))
            if not actual_skills:
                actual_skills = normalized(
                    [item.get("name", "") for item in prediction.get("local_skill_suggestions", [])]
                    + [item.get("preferred_label", "") for item in prediction.get("esco_skill_suggestions", [])]
                )
            expected_skills = normalized(expected.get("skills", []))
            true_positive += len(actual_skills & expected_skills)
            false_positive += len(actual_skills - expected_skills)
            false_negative += len(expected_skills - actual_skills)

            actual_occupations = normalized(prediction.get("occupations", []))
            occupation_correct += int(
                bool(normalized(expected.get("occupations", [])) & actual_occupations)
                or (not expected.get("occupations") and not actual_occupations)
            )
            expected_uris = normalized(expected.get("esco_concept_uris", []))
            if expected_uris:
                mapping_total += 1
                actual_uris = normalized(prediction.get("esco_concept_uris", []))
                mapping_correct += int(bool(expected_uris & actual_uris))

        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0
        report = {
            "mode": "live" if options["live"] else "offline_predictions",
            "samples": len(samples),
            "extraction_precision": round(precision, 4),
            "extraction_recall": round(recall, 4),
            "extraction_f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0,
            "occupation_accuracy": round(occupation_correct / len(samples), 4) if samples else 0,
            "esco_mapping_accuracy": round(mapping_correct / mapping_total, 4) if mapping_total else None,
            "json_validity": round(valid / len(samples), 4) if samples else 0,
            "average_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0,
            "provider_requests": requests,
            "details": details,
        }
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        if options["output"]:
            Path(options["output"]).write_text(rendered + "\n", encoding="utf-8")
        self.stdout.write(rendered)
