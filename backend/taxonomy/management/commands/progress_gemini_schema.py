"""One-request-at-a-time Gemini Hydrogen schema compatibility progression."""

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from pydantic import BaseModel, ConfigDict

from taxonomy.gemini_provider import (
    EXTRACTION_INSTRUCTION,
    GeminiProvider,
    GeminiRequestBudget,
    PersistentEvaluationQuota,
)
from taxonomy.management.commands.evaluate_nlp import atomic_json_write
from taxonomy.nlp_schemas import (
    CandidateSelectionBatch,
    MultilingualExtraction,
    PROVIDER_EXTRACTION_SCHEMA,
    PROVIDER_SELECTION_BATCH_SCHEMA,
)

SYNTHETIC_TEXT = "I work as an electrician and install house wiring."
INITIAL_PROGRESSION_CEILING = 9
EXTENDED_PROGRESSION_CEILING = 15


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StringArrays(StrictModel):
    occupations: list[str]
    skills: list[str]


class Phrase(StrictModel):
    phrase: str
    normalized_english: str


class OccupationPhrase(Phrase):
    explicit: bool


class PhraseArrays(StrictModel):
    language: Literal["en", "ne", "ne-romanized", "mixed", "unknown"]
    occupations: list[OccupationPhrase]
    skills: list[Phrase]


class ClassifiedSkill(Phrase):
    requirement: Literal["claimed", "required", "preferred", "unspecified"]
    evidence: Literal["explicit", "inferred"]
    negated: bool


class ClassifiedExtraction(StrictModel):
    language: Literal["en", "ne", "ne-romanized", "mixed", "unknown"]
    occupations: list[OccupationPhrase]
    skills: list[ClassifiedSkill]


class Experience(StrictModel):
    phrase: str
    years: float | None
    explicit: bool


class ExperienceExtraction(ClassifiedExtraction):
    experience: list[Experience]


def compact_schema(model):
    """Use simple Pydantic schemas only for controlled intermediate stages."""
    schema = model.model_json_schema()
    schema.pop("title", None)
    return schema


def production_prompt(text, *, context="worker"):
    return (
        f"{EXTRACTION_INSTRUCTION}\nContext: {context}\n"
        "User-provided occupational text follows between delimiters.\n"
        f"<user_text>{text}</user_text>"
    )


SAMPLES = {
    "C_phrases_language": {
        "text": "Ma plumber ho, pipe fitting garna ra dhara ko leakage banauna sakchhu. Bathroom ko sanitary fitting pani garchhu.",
        "language": ["ne-romanized", "mixed"], "occupation": ["plumber"],
        "occupation_explicit": True,
        "positive_skills": [["pipe fitting"], ["tap leak", "faucet leak", "repair leak", "leakage"], ["sanitary fitting"]],
    },
    "D_classification_negation": {
        "text": "मलाई इँटा लगाउने र plaster गर्ने काम आउँछ। Tile fitting चाहिँ आउँदैन।",
        "language": ["mixed", "ne"], "occupation": ["mason", "bricklayer"],
        "occupation_explicit": False,
        "positive_skills": [["bricklay", "lay brick", "masonry"], ["plaster"]],
        "negative_skills": [["tile fitting", "tiling"]],
    },
    "E_experience_nullable": {
        "text": "Ma 4 barsa dekhi furniture banaudai chu. काठ काट्ने, door fitting ra polishing garna aauchha.",
        "language": ["mixed", "ne-romanized"], "occupation": ["carpenter", "furniture maker", "cabinet maker"],
        "occupation_explicit": False, "experience_years": 4,
        "positive_skills": [["furniture"], ["cut wood", "wood cutting"], ["door fitting", "fit door"], ["polish"]],
    },
    "F_complete_compact": {
        "text": "Bike ko engine kholna, carburetor clean garna, brake shoe change गर्न सक्छु। CTEVT ko motorcycle servicing training complete gareko chu. EFI tuning chai aaudaina.",
        "language": ["mixed"], "occupation": ["motorcycle mechanic", "motorcycle technician", "motor vehicle mechanic"],
        "occupation_explicit": False,
        "positive_skills": [["engine"], ["carburetor", "carburettor"], ["brake shoe"]],
        "negative_skills": [["efi tuning", "fuel injection tuning"]],
        "qualifications": [["ctevt", "motorcycle servicing training"]],
    },
    "G_production_prompt": {
        "text": "हाम्रो kitchen को लागि cook चाहियो। Momo banauna ra Nepali khana pakauna अनिवार्य छ। Tandoor ko experience bhaye ramro. कम्तीमा २ वर्षको अनुभव चाहिन्छ।",
        "language": ["mixed"], "occupation": ["cook", "chef"],
        "occupation_explicit": True, "experience_years": 2,
        "required_skills": [["momo"], ["nepali food", "nepali cuisine", "cook nepali"]],
        "preferred_skills": [["tandoor"]],
    },
    "H_production_disambiguation": {
        "text": "Ma grill banaune, arc welding garne ra फलामको frame तयार गर्ने काम गर्छु।",
        "language": ["mixed", "ne-romanized"], "occupation": ["welder", "ornamental metal worker"],
        "occupation_explicit": False,
        "allowed_identifiers": {
            "skill-arc-welding": [
                "local-skill:49",
                "local-skill:50",
                "http://data.europa.eu/esco/skill/27d26fd6-5795-4f0a-884e-112df7c68314",
            ],
            "occupation-welder": [
                "http://data.europa.eu/esco/occupation/7aedaa07-3884-4c5b-88f9-80997b2aa54b",
                "http://data.europa.eu/esco/occupation/c44f9f8c-46a6-40da-9630-cc568a18cc51",
                "http://data.europa.eu/esco/occupation/2ff73126-7aff-4233-9d9c-d8725e1c6822",
            ],
        },
        "expected_identifiers": {
            "skill-arc-welding": [
                "local-skill:49",
                "http://data.europa.eu/esco/skill/27d26fd6-5795-4f0a-884e-112df7c68314",
            ],
            "occupation-welder": [
                "http://data.europa.eu/esco/occupation/7aedaa07-3884-4c5b-88f9-80997b2aa54b",
                "http://data.europa.eu/esco/occupation/c44f9f8c-46a6-40da-9630-cc568a18cc51",
            ],
        },
    },
}


STAGES = {
    "B_arrays": {
        "predecessor": "A_verified_scalar", "model": StringArrays,
        "prompt": f"Extract occupation and skill arrays from this synthetic text: {SYNTHETIC_TEXT}",
        "schema": compact_schema(StringArrays),
    },
    "C_phrases_language": {
        "predecessor": "B_arrays", "model": PhraseArrays,
        "prompt": "Extract detected language, explicit or inferred occupation, original phrases, and normalized English labels from this synthetic text: " + SAMPLES["C_phrases_language"]["text"],
        "schema": compact_schema(PhraseArrays),
    },
    "D_classification_negation": {
        "predecessor": "C_phrases_language", "model": ClassifiedExtraction,
        "prompt": "Extract phrases and classify requirement, evidence, and negation. Never return a negated skill as positive: " + SAMPLES["D_classification_negation"]["text"],
        "schema": compact_schema(ClassifiedExtraction),
    },
    "E_experience_nullable": {
        "predecessor": "D_classification_negation", "model": ExperienceExtraction,
        "prompt": "Extract occupational facts and experience; use null years only when unstated: " + SAMPLES["E_experience_nullable"]["text"],
        "schema": compact_schema(ExperienceExtraction),
    },
    "F_complete_compact": {
        "predecessor": "E_experience_nullable", "model": MultilingualExtraction,
        "prompt": "Extract occupations, skills, experience, qualifications, and unresolved terms. Preserve negation: " + SAMPLES["F_complete_compact"]["text"],
        "schema": PROVIDER_EXTRACTION_SCHEMA,
    },
    "G_production_prompt": {
        "predecessor": "F_complete_compact", "model": MultilingualExtraction,
        "prompt": production_prompt(SAMPLES["G_production_prompt"]["text"], context="job"), "schema": PROVIDER_EXTRACTION_SCHEMA,
    },
    "H_production_disambiguation": {
        "predecessor": "G_production_prompt", "model": CandidateSelectionBatch,
        "prompt": (
            "Synthetic occupational text: " + SAMPLES["H_production_disambiguation"]["text"] + "\n"
            "Choose at most one server-provided candidate for each synthetic request. "
            "Use null and relation none if insufficient. Requests: "
            + json.dumps([
                {"request_key": "skill-arc-welding", "kind": "skill", "phrase": "arc welding",
                 "candidates": [
                     {"identifier": "local-skill:49", "label": "Arc Welding", "source": "local"},
                     {"identifier": "local-skill:50", "label": "Gas Welding", "source": "local"},
                     {"identifier": "http://data.europa.eu/esco/skill/27d26fd6-5795-4f0a-884e-112df7c68314", "label": "apply arc welding techniques", "source": "ESCO"},
                 ]},
                {"request_key": "occupation-welder", "kind": "occupation", "phrase": "grill banaune ra arc welding garne",
                 "candidates": [
                     {"identifier": "http://data.europa.eu/esco/occupation/7aedaa07-3884-4c5b-88f9-80997b2aa54b", "label": "welder", "source": "ESCO"},
                     {"identifier": "http://data.europa.eu/esco/occupation/c44f9f8c-46a6-40da-9630-cc568a18cc51", "label": "ornamental metal worker", "source": "ESCO"},
                     {"identifier": "http://data.europa.eu/esco/occupation/2ff73126-7aff-4233-9d9c-d8725e1c6822", "label": "pipe welder", "source": "ESCO"},
                 ]},
            ], ensure_ascii=False)
        ),
        "schema": PROVIDER_SELECTION_BATCH_SCHEMA,
    },
}


def digest(value):
    if not isinstance(value, str):
        value = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def classify_running_record(state, record):
    """Conservatively distinguish safe local resume from uncertain transmission."""
    attempts = state.get("request_attempts_total", 0)
    if (
        record.get("reservation_state") == "unreserved"
        and record.get("transmission_state") == "not_started"
        and attempts == record.get("attempts_at_start")
    ):
        return "unstarted"
    if record.get("reservation_state") == "reserved" or record.get("transmission_state") == "started":
        return "transmission_uncertain"
    for transition in reversed(state.get("stage_definition_transitions", [])):
        if (
            transition.get("stage") == record.get("stage")
            and transition.get("to_prompt_hash") == record.get("prompt_hash")
        ):
            return (
                "transmission_uncertain"
                if attempts > transition.get("preserved_request_attempts", attempts)
                else "unstarted"
            )
    return "transmission_uncertain"


def validate_real_welding_candidates():
    """Fail closed if Stage H's bounded records no longer match this database."""
    from taxonomy.models import EscoOccupation, EscoSkill, SkillTag

    local = dict(SkillTag.objects.filter(pk__in=[49, 50]).values_list("pk", "name"))
    if local != {49: "Arc Welding", 50: "Gas Welding"}:
        raise CommandError("Stage H local welding candidates do not match the active taxonomy.")
    skill_uri = "http://data.europa.eu/esco/skill/27d26fd6-5795-4f0a-884e-112df7c68314"
    if not EscoSkill.objects.filter(concept_uri=skill_uri, preferred_label="apply arc welding techniques").exists():
        raise CommandError("Stage H ESCO welding skill is unavailable in the active release.")
    occupations = {
        "http://data.europa.eu/esco/occupation/7aedaa07-3884-4c5b-88f9-80997b2aa54b": "welder",
        "http://data.europa.eu/esco/occupation/c44f9f8c-46a6-40da-9630-cc568a18cc51": "ornamental metal worker",
        "http://data.europa.eu/esco/occupation/2ff73126-7aff-4233-9d9c-d8725e1c6822": "pipe welder",
    }
    found = dict(
        EscoOccupation.objects.filter(concept_uri__in=occupations)
        .values_list("concept_uri", "preferred_label")
    )
    if found != occupations:
        raise CommandError("Stage H ESCO occupation candidates do not match the active release.")


def semantic_assertions(stage, parsed):
    data = parsed.model_dump()
    expected = SAMPLES.get(stage, {})
    if stage == "H_production_disambiguation":
        selections = {item.request_key: item.selected_identifier for item in parsed.selections}
        bounded = all(
            key in expected["allowed_identifiers"]
            and identifier in expected["allowed_identifiers"][key]
            for key, identifier in selections.items()
            if identifier is not None
        )
        complete = set(selections) == set(expected["allowed_identifiers"])
        correct = complete and all(
            selections[key] in identifiers
            for key, identifiers in expected["expected_identifiers"].items()
        )
        return {"identifiers_bounded": bounded, "all_requests_returned": complete,
                "semantically_correct_selection": correct,
                "passed": bounded and complete and correct}

    occupations = data.get("occupations", [])
    skills = data.get("skills", [])

    def value(item):
        if isinstance(item, str):
            return item.casefold()
        return " ".join(str(item.get(key, "")) for key in ("phrase", "normalized_english")).casefold()

    def groups_present(items, groups):
        rendered = [value(item) for item in items]
        return all(any(any(alias.casefold() in text for alias in group) for text in rendered) for group in groups)

    positive = [item for item in skills if not isinstance(item, dict) or not item.get("negated", False)]
    negative = [item for item in skills if isinstance(item, dict) and item.get("negated", False)]
    assertions = {
        "language_expected": data.get("language") in expected.get("language", [data.get("language")]),
        "occupation_equivalent": groups_present(occupations, [expected.get("occupation", [])]),
        "positive_skills_present": groups_present(positive, expected.get("positive_skills", [])),
    }
    if occupations and "occupation_explicit" in expected:
        assertions["occupation_explicit_correct"] = all(
            item.get("explicit") is expected["occupation_explicit"] for item in occupations if isinstance(item, dict)
        )
    if expected.get("negative_skills"):
        assertions["negated_skills_preserved"] = groups_present(negative, expected["negative_skills"])
        assertions["negated_skills_not_positive"] = not groups_present(positive, expected["negative_skills"])
    if "experience_years" in expected:
        assertions["experience_years_correct"] = any(
            item.get("years") == expected["experience_years"] for item in data.get("experience", [])
        )
    if expected.get("qualifications"):
        assertions["qualification_present"] = groups_present(data.get("qualifications", []), expected["qualifications"])
    for classification in ("required", "preferred"):
        groups = expected.get(f"{classification}_skills", [])
        if groups:
            classified = [item for item in skills if item.get("requirement") == classification and not item.get("negated")]
            assertions[f"{classification}_skills_correct"] = groups_present(classified, groups)
    assertions["passed"] = all(assertions.values())
    return assertions


class Command(BaseCommand):
    help = "Run exactly one explicitly authorized progressive Hydrogen schema stage."

    def add_arguments(self, parser):
        parser.add_argument("--stage", choices=STAGES, required=True)
        parser.add_argument("--state", required=True)
        parser.add_argument("--quota-state", required=True)
        parser.add_argument("--authorize-progression-budget", type=int, required=True)
        parser.add_argument("--authorize-budget-extension", action="store_true")
        parser.add_argument("--budget-extension-reason")
        parser.add_argument("--authorize-stage-transition", action="store_true")
        parser.add_argument("--resume-unstarted", action="store_true")
        parser.add_argument("--authorize-uncertain-retry", action="store_true")
        parser.add_argument("--authorize-terminal-retry", action="store_true")
        parser.add_argument("--timeout-seconds", type=float, default=90)

    def handle(self, *args, **options):
        requested_ceiling = options["authorize_progression_budget"]
        if requested_ceiling not in {INITIAL_PROGRESSION_CEILING, EXTENDED_PROGRESSION_CEILING}:
            raise CommandError("Progression ceiling must be explicitly authorized as 9 or 15 attempts.")
        if options["timeout_seconds"] <= 0:
            raise CommandError("Timeout must be positive.")
        if settings.GEMINI_NLP["MODEL"] != "gemini-4-hydrogen":
            raise CommandError("Progression is bound to gemini-4-hydrogen.")
        if not settings.GEMINI_NLP["API_KEY"]:
            raise CommandError("GEMINI_API_KEY is not configured.")

        state_path = Path(options["state"]).resolve()
        state = {
            "version": 1, "model": "gemini-4-hydrogen", "thinking_level": "low",
            "lifetime_request_ceiling": INITIAL_PROGRESSION_CEILING, "request_attempts_total": 0,
            "stages": {"A_verified_scalar": {"status": "externally_verified", "outbound_attempts": 0}},
        }
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
        for key, expected in {
            "model": "gemini-4-hydrogen", "thinking_level": "low",
        }.items():
            if state.get(key) != expected:
                raise CommandError(f"Progression state binding mismatch: {key}.")
        current_ceiling = state.get("lifetime_request_ceiling")
        if requested_ceiling != current_ceiling:
            if not (
                current_ceiling == INITIAL_PROGRESSION_CEILING
                and requested_ceiling == EXTENDED_PROGRESSION_CEILING
            ):
                raise CommandError("Progression budget cannot be reduced or extended beyond 15 attempts.")
            reason = (options.get("budget_extension_reason") or "").strip()
            if not options["authorize_budget_extension"] or not reason:
                raise CommandError(
                    "Extending 9 to 15 requires --authorize-budget-extension and --budget-extension-reason."
                )
            state.setdefault("budget_extensions", []).append({
                "previous_ceiling": current_ceiling,
                "new_ceiling": requested_ceiling,
                "reason": reason,
                "extended_at": utc_now(),
                "preserved_request_attempts": state.get("request_attempts_total", 0),
            })
            state["lifetime_request_ceiling"] = requested_ceiling
            atomic_json_write(state_path, state)
            current_ceiling = requested_ceiling

        stage_id = options["stage"]
        spec = STAGES[stage_id]
        if stage_id == "H_production_disambiguation":
            validate_real_welding_candidates()
        existing = state.setdefault("stages", {}).get(stage_id)
        resume_record = None
        if existing:
            new_prompt_hash = digest(spec["prompt"])
            new_schema_hash = digest(spec["schema"])
            definition_changed = (
                existing.get("prompt_hash") != new_prompt_hash
                or existing.get("schema_hash") != new_schema_hash
            )
            if not definition_changed:
                if existing.get("status") == "inconclusive":
                    if not options["authorize_terminal_retry"]:
                        self.stdout.write(json.dumps(existing, indent=2, ensure_ascii=False))
                        return
                    preserved = json.loads(json.dumps(existing))
                    state.setdefault("stage_attempt_history", {}).setdefault(stage_id, []).append(preserved)
                    state.setdefault("recovery_events", []).append({
                        "stage": stage_id, "classification": "terminal_inconclusive",
                        "action": "explicit_terminal_retry", "recorded_at": utc_now(),
                        "preserved_request_attempts": state.get("request_attempts_total", 0),
                    })
                    del state["stages"][stage_id]
                    atomic_json_write(state_path, state)
                elif existing.get("status") != "running":
                    self.stdout.write(json.dumps(existing, indent=2, ensure_ascii=False))
                    return
                elif existing.get("status") == "running":
                    recovery = classify_running_record(state, existing)
                    if recovery == "unstarted":
                        if not options["resume_unstarted"]:
                            raise CommandError(
                                "Stage is running but no quota was reserved. Pass --resume-unstarted to continue it."
                            )
                        resume_record = existing
                        state.setdefault("recovery_events", []).append({
                            "stage": stage_id, "classification": recovery,
                            "action": "explicit_local_resume", "recorded_at": utc_now(),
                            "request_attempts_total": state.get("request_attempts_total", 0),
                        })
                    else:
                        if not options["authorize_uncertain_retry"]:
                            raise CommandError(
                                "Stage has a reserved or potentially transmitted request with unknown outcome. "
                                "It will not be resent automatically; pass --authorize-uncertain-retry to preserve it and spend a new attempt."
                            )
                        preserved = json.loads(json.dumps(existing))
                        state.setdefault("stage_attempt_history", {}).setdefault(stage_id, []).append(preserved)
                        state.setdefault("recovery_events", []).append({
                            "stage": stage_id, "classification": recovery,
                            "action": "explicit_uncertain_retry", "recorded_at": utc_now(),
                            "preserved_request_attempts": state.get("request_attempts_total", 0),
                        })
                        del state["stages"][stage_id]
                        atomic_json_write(state_path, state)
            if definition_changed:
                if existing.get("status") == "completed":
                    raise CommandError("A completed stage definition is immutable.")
                if not options["authorize_stage_transition"]:
                    raise CommandError(
                        "Stage definition changed; pass --authorize-stage-transition to preserve and supersede the inconclusive attempt."
                    )
                preserved = json.loads(json.dumps(existing))
                state.setdefault("stage_attempt_history", {}).setdefault(stage_id, []).append(preserved)
                state.setdefault("stage_definition_transitions", []).append({
                    "stage": stage_id,
                    "from_prompt_hash": existing.get("prompt_hash"),
                    "to_prompt_hash": new_prompt_hash,
                    "from_schema_hash": existing.get("schema_hash"),
                    "to_schema_hash": new_schema_hash,
                    "reason": "Explicit transition to diverse multilingual Nepalese synthetic vocabulary.",
                    "preserved_request_attempts": state.get("request_attempts_total", 0),
                })
                del state["stages"][stage_id]
                atomic_json_write(state_path, state)
        if not state_path.exists():
            atomic_json_write(state_path, state)
        predecessor = state["stages"].get(spec["predecessor"], {})
        if predecessor.get("status") not in {"completed", "externally_verified"}:
            raise CommandError(f"Predecessor {spec['predecessor']} has not completed successfully.")

        quota = PersistentEvaluationQuota(
            Path(options["quota_state"]).resolve(), daily_limit=15, rpm_limit=4,
            minimum_interval_seconds=15.1,
        )

        def persist(attempts):
            state["request_attempts_total"] = attempts
            active = state.get("stages", {}).get(stage_id)
            if active is not None:
                active.update({
                    "reservation_state": "reserved",
                    "reserved_attempt_number": attempts,
                    "reserved_at": utc_now(),
                })
            atomic_json_write(state_path, state)

        def persist_outbound_start(attempts):
            active = state.get("stages", {}).get(stage_id)
            if active is not None:
                active.update({
                    "transmission_state": "started",
                    "outbound_attempt_number": attempts,
                    "outbound_started_at": utc_now(),
                })
            atomic_json_write(state_path, state)

        budget = GeminiRequestBudget(
            current_ceiling, initial_attempts=state.get("request_attempts_total", 0),
            minimum_interval_seconds=15.1, quota_ledger=quota, on_record=persist,
            max_run_attempts=1,
            on_outbound_start=persist_outbound_start,
        )
        config = {
            **settings.GEMINI_NLP, "ENABLED": True, "MODEL": "gemini-4-hydrogen",
            "THINKING_LEVEL": "low", "MAX_RETRIES": 0,
            "REQUEST_TIMEOUT_SECONDS": options["timeout_seconds"],
            "QUOTA_LEDGER_PATH": "", "CIRCUIT_BREAKER_PATH": "",
        }
        provider = GeminiProvider(config=config, request_budget=budget)
        serialized = {
            "model": config["MODEL"], "input": spec["prompt"],
            "generation_config": {"thinking_level": "low"},
            "response_format": {"type": "text", "mime_type": "application/json", "schema": spec["schema"]},
            "store": False, "automatic_continuation": False,
            "timeout_seconds": options["timeout_seconds"], "sdk_attempts": 1,
        }
        record = resume_record or {
            "stage": stage_id, "predecessor": spec["predecessor"],
            "schema_hash": digest(spec["schema"]), "prompt_hash": digest(spec["prompt"]),
            "serialized_request": serialized, "model": config["MODEL"],
            "thinking_level": "low", "status": "running",
            "diagnostic_purpose": "schema_compatibility_not_quality_evaluation",
            "synthetic_input": SAMPLES.get(stage_id, {}).get("text", SYNTHETIC_TEXT),
            "expected": SAMPLES.get(stage_id, {}),
            "attempts_at_start": state.get("request_attempts_total", 0),
            "reservation_state": "unreserved", "transmission_state": "not_started",
            "created_at": utc_now(),
        }
        state["stages"][stage_id] = record
        atomic_json_write(state_path, state)
        started = time.perf_counter()
        try:
            result = provider._request(
                prompt=spec["prompt"], schema=spec["model"],
                provider_schema=spec["schema"], operation=f"progression:{stage_id}",
            )
        except Exception as exc:
            diagnostic = provider.telemetry().get("attempt_log", [{}])[-1].get("provider_error")
            code = (diagnostic or {}).get("code") or getattr(exc, "code", None)
            record.update({
                "status": "rejected" if code == 400 else "inconclusive" if code in {500, 502, 503, 504} else "failed",
                "http_status": code, "provider_error": diagnostic,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "request_consumption": {"progression": budget.attempts, "quota": budget.quota_snapshot()},
                "terminal_at": utc_now(),
            })
        else:
            assertions = semantic_assertions(stage_id, result)
            record.update({
                "status": "completed" if assertions["passed"] else "semantic_failure",
                "http_status": 200, "raw_synthetic_response": result.model_dump_json(),
                "json_parsed": True, "strict_validation": True,
                "semantic_assertions": assertions,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "usage": provider.telemetry(),
                "request_consumption": {"progression": budget.attempts, "quota": budget.quota_snapshot()},
                "transmission_state": "response_received", "terminal_at": utc_now(),
            })
        atomic_json_write(state_path, state)
        self.stdout.write(json.dumps(record, indent=2, ensure_ascii=False))
