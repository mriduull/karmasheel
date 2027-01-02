"""Rescore persisted NLP evidence under the quality-v6 annotation contract."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from taxonomy.management.commands.evaluate_nlp import atomic_json_write, file_sha256
from taxonomy.quality_v6 import load_annotation_document, score_quality_v6


class Command(BaseCommand):
    help = "Offline-only quality-v6 rescoring of persisted predictions."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", required=True)
        parser.add_argument("--state", required=True)
        parser.add_argument("--annotations", required=True)
        parser.add_argument("--output")

    def handle(self, *args, **options):
        dataset_path = Path(options["dataset"]).resolve()
        state_path = Path(options["state"]).resolve()
        annotation_path = Path(options["annotations"]).resolve()
        try:
            samples = json.loads(dataset_path.read_text(encoding="utf-8"))
            state = json.loads(state_path.read_text(encoding="utf-8"))
            annotations = load_annotation_document(annotation_path, samples)
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f"Cannot read quality-v6 input: {exc}") from exc
        dataset_hash = file_sha256(dataset_path)
        if state.get("dataset_hash") != dataset_hash or annotations.get("dataset_hash") != dataset_hash:
            raise CommandError("Dataset hash mismatch; historical evidence was not rescored.")
        scores = score_quality_v6(samples, state.get("records", {}), annotations)
        records = state.get("records", {})
        completed = [record for record in records.values() if record.get("status") == "completed"]
        failures = [record for record in records.values() if record.get("status") == "error"]
        timings = [record["timing"] for record in completed if record.get("timing")]
        def timing_average(key):
            values = [item[key] for item in timings if item.get(key) is not None]
            return round(sum(values) / len(values), 2) if values else None
        report = {
            "evaluation_methodology_version": "quality-v6",
            "execution_mode": "offline_persisted_predictions_only",
            "provider_client_initialized": False,
            "dataset_hash": dataset_hash,
            "source_state": str(state_path),
            "source_configuration_hash": state.get("evaluation_config_hash"),
            "mixed_pipeline_provenance_preserved": True,
            "annotation_contract": annotations.get("contract_version"),
            "annotation_artifact_status": annotations.get("artifact_status"),
            "scores": scores,
            "operational_evidence": {
                "request_count": state.get("request_attempts_total", 0),
                "token_usage": {
                    key: sum(record.get("telemetry", {}).get(key, 0) for record in state.get("records", {}).values())
                    for key in ("input_tokens", "output_tokens", "reasoning_tokens", "total_tokens")
                },
                "completed_samples": len(completed),
                "structured_output_validity": round(len(completed) / len(records), 4) if records else None,
                "provider_reliability": round(len(completed) / (len(completed) + len(failures)), 4) if completed or failures else None,
                "provider_failure_count": len(failures),
                "timing_denominator": len(timings),
                "average_provider_request_latency_ms": timing_average("provider_request_latency_ms"),
                "average_quota_pacing_wait_ms": timing_average("quota_pacing_wait_ms"),
                "average_local_processing_latency_ms": timing_average("local_processing_latency_ms"),
                "average_total_sample_wall_clock_ms": timing_average("total_sample_wall_clock_ms"),
            },
        }
        if options.get("output"):
            atomic_json_write(Path(options["output"]), report)
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
