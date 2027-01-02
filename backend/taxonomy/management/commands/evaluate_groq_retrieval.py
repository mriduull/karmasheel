"""Offline retrieval evaluation driven by *actual* stored Groq predictions.

Phase 2K.5D.4. Unlike ``evaluate_embedding_retrieval`` (whose English queries
are gold ``accepted_expressions``), every actual-prediction query here is a
phrase the provider really returned. Gold annotations are used only to score.
No provider client is constructed, the database session is forced read-only,
and an existing output file is never overwritten.

Methodology and limitations: docs/GROQ_RETRIEVAL_EVALUATION.md
"""

import json
import time
from collections import Counter
from pathlib import Path

import numpy as np
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.errors import EmbeddingError
from taxonomy.embeddings.index import load_index, search
from taxonomy.embeddings.service import get_service
from taxonomy.management.commands.evaluate_embedding_retrieval import (
    DEFAULT_ANNOTATIONS,
    DEFAULT_SAMPLES,
)
from taxonomy.management.commands.evaluate_nlp import atomic_json_write, file_sha256
from taxonomy.nlp_provider import NLPUnavailableError
from taxonomy.nlp_schemas import MultilingualExtraction
from taxonomy.nlp_services import analyze_occupational_text
from taxonomy.quality_v6 import load_annotation_document, norm
from taxonomy.services import get_similar_skill_suggestions, preprocess_skill_phrase

DEPTH = 10
CUTOFFS = (1, 3, 5, 10)
RRF_K = 60  # conventional constant, fixed in advance and not tuned here
METHODS = ("lexical_groq_english", "e5_raw_phrase", "e5_groq_english", "combined_rrf")

# Predictions whose source phrase denotes the gold concept but whose English
# matches no accepted expression. Made by inspection for error attribution
# only: they add a (wrong) query to the scored set, never a corrected one.
SOURCE_PHRASE_ALIGNMENTS = {
    ("ne-09", "skill:clothing-alteration"): "assembles clothing",
}


class ReplayProvider:
    """Feeds one stored extraction through the current pipeline, offline."""

    provider_name = "stored-groq-replay"
    model_id = None

    def __init__(self, extraction):
        self.extraction = extraction

    def extract(self, text, *, context):
        return self.extraction

    def disambiguate_batch(self, requests, *, context):
        raise NLPUnavailableError("Raw disambiguation responses were not stored.")


def stored_extraction(prediction):
    """Rebuild the provider's validated extraction from its stored fields.

    ``unresolved_terms`` is left empty: the stored list mixes provider terms
    with ones the old pipeline appended, so the original is unrecoverable.
    """
    return MultilingualExtraction(
        language=prediction["language"],
        skills=prediction["extracted_skills"],
        occupations=prediction["extracted_occupations"],
        experience=prediction["experience"],
        qualifications=prediction["qualifications"],
    )


def rrf(*rankings, k=RRF_K):
    scores = {}
    for ranking in rankings:
        for rank, identifier in enumerate(ranking, start=1):
            scores[identifier] = scores.get(identifier, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda identifier: (-scores[identifier], identifier))


def align(sample_id, concept, skills):
    """Return the positive predicted skill expressing ``concept``, or None."""
    accepted = {norm(value) for value in concept.get("accepted_expressions", [])}
    declared = SOURCE_PHRASE_ALIGNMENTS.get((sample_id, concept["concept_id"]))
    for skill in skills:
        if not skill["negated"] and norm(skill["normalized_english"]) in accepted:
            return skill, "accepted_expression"
    for skill in skills:
        if declared and norm(skill["normalized_english"]) == norm(declared):
            return skill, "source_phrase_normalization_error"
    return None, None


def summarize(ranks):
    count = len(ranks)
    result = {"n": count}
    for cutoff in CUTOFFS:
        hits = sum(rank is not None and rank <= cutoff for rank in ranks)
        result[f"recall@{cutoff}"] = round(hits / count, 4) if count else None
    result["mrr"] = round(sum(1 / rank for rank in ranks if rank) / count, 4) if count else None
    return result


def rank_of(expected, ranking):
    return ranking.index(expected) + 1 if expected in ranking[:DEPTH] else None


def percentiles(values):
    return {
        "n": len(values), "median_ms": round(float(np.median(values)), 2),
        "p95_ms": round(float(np.percentile(values, 95)), 2), "max_ms": round(max(values), 2),
    }


class Command(BaseCommand):
    help = "Offline local/ESCO retrieval evaluation using actual stored Groq predictions."

    def add_arguments(self, parser):
        parser.add_argument("--state", required=True)
        parser.add_argument("--output", required=True, help="New report path; must not exist.")
        parser.add_argument("--samples", default=str(DEFAULT_SAMPLES))
        parser.add_argument("--annotations", default=str(DEFAULT_ANNOTATIONS))

    def handle(self, *args, **options):
        output = Path(options["output"])
        if output.exists():
            raise CommandError(f"{output} already exists; historical artifacts are never overwritten.")
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SET default_transaction_read_only = on")

        samples_path, state_path = Path(options["samples"]), Path(options["state"])
        samples = json.loads(samples_path.read_text(encoding="utf-8"))
        state = json.loads(state_path.read_text(encoding="utf-8"))
        annotations = load_annotation_document(options["annotations"], samples)
        digest = file_sha256(samples_path)
        if state.get("dataset_hash") != digest or annotations.get("dataset_hash") != digest:
            raise CommandError("Dataset hash mismatch between samples, state and annotations.")

        config = EmbeddingConfig.from_settings()
        try:
            self.indexes = {name: load_index(config, name) for name in ("local_skill", "esco_skill", "esco_occupation")}
            self.service = get_service(config, force=True)
            self.service.embed_query("warm up")
        except EmbeddingError as exc:
            raise CommandError(str(exc)) from exc
        self.vectors, self.embed_ms, self.lexical_cache = {}, [], {}
        self.labels = {}
        for name in ("esco_skill", "esco_occupation"):
            for doc in self.indexes[name].documents:
                if doc["passage_kind"] != "description":
                    self.labels.setdefault(doc["concept_id"], set()).add(preprocess_skill_phrase(doc["text"]))

        gold_by_id = {item["id"]: item for item in annotations["samples"]}
        rows, predictions, occupations, esco_gold, replay = [], [], [], [], []
        for sample in samples:
            record = state["records"].get(sample["id"], {})
            if record.get("status") != "completed":
                raise CommandError(f"No completed stored prediction for {sample['id']}.")
            stored = record["prediction"]
            result = analyze_occupational_text(
                sample["input"], context=sample.get("context", "worker"),
                provider=ReplayProvider(stored_extraction(stored)),
            )
            replay.append({
                "sample_id": sample["id"],
                "contextual_skills": result["contextual_skills"],
                "occupation_evidence": result["occupation_evidence"],
                "local_skill_ids_stored": sorted(x["id"] for x in stored["local_skill_suggestions"]),
                "local_skill_ids_replayed": sorted(x["id"] for x in result["local_skill_suggestions"]),
            })
            self._sample(sample, gold_by_id[sample["id"]]["fields"], result, rows, predictions, esco_gold)
            for item in result["occupation_evidence"]:
                occupations.append({
                    "sample_id": sample["id"], "phrase": item["phrase"],
                    "normalized_english": item["normalized_english"],
                    "assertion_type": item["assertion_type"],
                    "suggestion_eligible": item["suggestion_eligible"],
                    "e5_groq_english": self._esco("esco_occupation", item["normalized_english"]),
                    "e5_raw_phrase": self._esco("esco_occupation", item["phrase"]),
                })

        report = {
            "evaluation": "phase-2K.5D.4-groq-retrieval",
            "annotation_status": "PROVISIONAL - quality-v6-r2, pending human review; development set, not held out",
            "query_sources": {
                "actual": "stored Groq phrase / normalized_english",
                "oracle": "first gold accepted_expression (not a prediction)",
            },
            "inputs": {str(path): file_sha256(Path(path)) for path in (samples_path, state_path, Path(options["annotations"]))},
            "provider": {"name": state["provider"], "model": state["model_id"]},
            "live_provider_requests": 0,
            "indexes": {name: loaded.metadata.as_dict() for name, loaded in self.indexes.items()},
            "summary": self._summary(rows, predictions, occupations, replay, esco_gold),
            "latency": self._latency(),
            "eligible_concepts": rows,
            "predicted_skills": predictions,
            "predicted_occupations": occupations,
            "esco_annotated_concepts": esco_gold,
            "replay": replay,
        }
        atomic_json_write(output, report)
        self.stdout.write(json.dumps({"summary": report["summary"], "latency": report["latency"]}, ensure_ascii=False, indent=1))

    # -- retrieval ---------------------------------------------------------

    def _vector(self, text):
        if text not in self.vectors:
            started = time.perf_counter()
            self.vectors[text] = self.service.embed_query(text)
            self.embed_ms.append((time.perf_counter() - started) * 1000)
        return self.vectors[text]

    def _semantic(self, corpus, text):
        return search(self.indexes[corpus], self._vector(text)[None, :], top_k=DEPTH)[0]

    def _lexical(self, text):
        if text not in self.lexical_cache:
            self.lexical_cache[text] = [
                f"local_skill:{skill.pk}" for skill, _ in get_similar_skill_suggestions(text, limit=DEPTH)
            ]
        return self.lexical_cache[text]

    def _rankings(self, phrase, english):
        lexical = self._lexical(english)
        semantic = [c.concept_id for c in self._semantic("local_skill", english)]
        return {
            "lexical_groq_english": lexical,
            "e5_raw_phrase": [c.concept_id for c in self._semantic("local_skill", phrase)],
            "e5_groq_english": semantic,
            "combined_rrf": rrf(semantic, lexical),
        }

    def _esco(self, corpus, text):
        query = preprocess_skill_phrase(text)
        return [
            {
                "uri": c.source_uri, "label": c.display_name, "cosine": round(c.score, 4),
                # String identity is the only relationship asserted automatically.
                "provisional_relationship": "label_identical" if query in self.labels.get(c.concept_id, ()) else "unjudged",
            }
            for c in self._semantic(corpus, text)[:5]
        ]

    # -- per-sample scoring --------------------------------------------------

    def _sample(self, sample, fields, result, rows, predictions, esco_gold):
        sample_id, language = sample["id"], sample["language"]
        skills = result["contextual_skills"]
        concepts = fields.get("skills", {}).get("concepts", [])
        positive = [c for c in concepts if c.get("polarity") == "positive"]
        rankings = [self._rankings(s["phrase"], s["normalized_english"]) for s in skills]

        aligned_to = {}
        for concept in positive:
            skill, alignment = align(sample_id, concept, skills)
            index = next((i for i, value in enumerate(skills) if value is skill), None)
            if index is not None:
                aligned_to[index] = concept
            uri = (concept.get("esco") or {}).get("uri")
            if uri:
                esco_gold.append({
                    "sample_id": sample_id, "concept_id": concept["concept_id"], "uri": uri,
                    "queries": {
                        name: rank_of(uri, [c.source_uri for c in self._semantic("esco_skill", skill[key])])
                        for name, key in (("e5_groq_english", "normalized_english"), ("e5_raw_phrase", "phrase"))
                    } if skill else None,
                })
            local = concept.get("local_skill", {})
            if local.get("relationship") != "equivalent" or local.get("coverage_status") != "existing":
                continue
            expected = f"local_skill:{local['id']}"
            if local["name"] not in {d["display_name"] for d in self.indexes["local_skill"].documents if d["concept_id"] == expected}:
                raise CommandError(f"Gold local skill {local} does not match the index.")
            usable = skill is not None and skill["assignment_eligible"]
            oracle = concept["accepted_expressions"][0]
            row = {
                "sample_id": sample_id, "language": language, "concept_id": concept["concept_id"],
                "expected": expected, "expected_name": local["name"], "alignment": alignment,
                "outcome": "extraction_omission" if skill is None else "retrievable" if usable else "validation_blocked",
                "groq_phrase": skill and skill["phrase"], "groq_english": skill and skill["normalized_english"],
                "oracle_expression": oracle,
                "ranks": {m: rank_of(expected, rankings[index][m]) for m in METHODS} if usable else None,
                "any_item_ranks": {
                    m: min((r for i, s in enumerate(skills) if s["assignment_eligible"]
                            for r in [rank_of(expected, rankings[i][m])] if r), default=None)
                    for m in METHODS
                },
                "exact_pipeline_hit": local["id"] in {x["id"] for x in result["local_skill_suggestions"]},
                "oracle_ranks": {
                    "e5_oracle_english": rank_of(expected, self._rankings(oracle, oracle)["e5_groq_english"]),
                    "lexical_oracle_english": rank_of(expected, self._lexical(oracle)),
                    "combined_oracle_english": rank_of(expected, self._rankings(oracle, oracle)["combined_rrf"]),
                    "e5_full_raw_sentence": rank_of(expected, [c.concept_id for c in self._semantic("local_skill", sample["input"])]),
                },
            }
            rows.append(row)

        for index, skill in enumerate(skills):
            concept = aligned_to.get(index)
            local = (concept or {}).get("local_skill", {})
            expected = f"local_skill:{local['id']}" if local.get("relationship") == "equivalent" else None
            top = self._semantic("local_skill", skill["normalized_english"])
            if not skill["assignment_eligible"]:
                group = "blocked:" + skill["reason"]
            elif concept is None:
                group = "no_gold_alignment"
            elif expected:
                group = "eligible_top1_correct" if top[0].concept_id == expected else "eligible_top1_wrong"
            else:
                group = "taxonomy_" + local.get("relationship", "unannotated")
            predictions.append({
                "sample_id": sample_id, "language": language, "phrase": skill["phrase"],
                "normalized_english": skill["normalized_english"], "assertion_type": skill["assertion_type"],
                "assignment_eligible": skill["assignment_eligible"], "group": group,
                "local_e5": [{"name": c.display_name, "cosine": round(c.score, 4)} for c in top[:3]],
                "esco_skill_e5_groq_english": self._esco("esco_skill", skill["normalized_english"]),
                "esco_skill_e5_raw_phrase": self._esco("esco_skill", skill["phrase"]),
            })

    # -- aggregation -----------------------------------------------------------

    def _summary(self, rows, predictions, occupations, replay, esco_gold):
        retrievable = [r for r in rows if r["ranks"]]

        def table(selected_rows, getter, methods):
            groups = {"overall": selected_rows}
            for language in ("en", "ne", "ne-romanized", "mixed"):
                groups[language] = [r for r in selected_rows if r["language"] == language]
            return {m: {g: summarize([getter(r, m) for r in rs]) for g, rs in groups.items()} for m in methods}

        scores = {}
        for item in predictions:
            scores.setdefault(item["group"], []).append(item["local_e5"][0]["cosine"])
        eligible = [p for p in predictions if p["assignment_eligible"]]

        def label_identity(items):
            return {
                "queries": len(items),
                "top1_label_identical": sum(i[0]["provisional_relationship"] == "label_identical" for i in items),
                "top5_label_identical": sum(any(c["provisional_relationship"] == "label_identical" for c in i) for i in items),
            }

        return {
            "samples": len(replay),
            "eligible_local_concepts": len(rows),
            "unique_eligible_local_skills": len({r["expected"] for r in rows}),
            "outcomes": dict(Counter(r["outcome"] for r in rows)),
            "normalization_errors": [r["sample_id"] for r in rows if r["alignment"] == "source_phrase_normalization_error"],
            "retrieval_misses_at_10": {m: sum(r["ranks"][m] is None for r in retrievable) for m in METHODS},
            "conditional_retrieval": table(retrievable, lambda r, m: r["ranks"][m], METHODS),
            "end_to_end": table(rows, lambda r, m: (r["ranks"] or {}).get(m), METHODS),
            "end_to_end_any_item": {m: summarize([r["any_item_ranks"][m] for r in rows]) for m in METHODS},
            "exact_pipeline_replay_recall": round(sum(r["exact_pipeline_hit"] for r in rows) / len(rows), 4),
            "oracle_not_predictions": table(
                rows, lambda r, m: r["oracle_ranks"][m],
                ("e5_oracle_english", "lexical_oracle_english", "combined_oracle_english", "e5_full_raw_sentence"),
            ),
            "prediction_groups_top1_cosine": {
                g: {"n": len(v), "min": min(v), "median": round(float(np.median(v)), 4), "max": max(v)}
                for g, v in sorted(scores.items())
            },
            "replay_changed_local_mappings": [
                r["sample_id"] for r in replay if r["local_skill_ids_stored"] != r["local_skill_ids_replayed"]
            ],
            "esco_skill_annotated": esco_gold,
            "esco_skill_unjudged_label_identity": label_identity([p["esco_skill_e5_groq_english"] for p in eligible]),
            "esco_occupation_annotated": 0,
            "esco_occupation_unjudged_label_identity": label_identity(
                [o["e5_groq_english"] for o in occupations if o["suggestion_eligible"]]
            ),
        }

    def _latency(self):
        vectors = list(self.vectors.values())
        result = {"cpu_threads": self.service.config.cpu_threads, "query_embedding": percentiles(self.embed_ms)}
        for name, loaded in self.indexes.items():
            timings = []
            search(loaded, vectors[0][None, :], top_k=DEPTH)
            for vector in vectors:
                started = time.perf_counter()
                search(loaded, vector[None, :], top_k=DEPTH)
                timings.append((time.perf_counter() - started) * 1000)
            result[f"search_{name}"] = percentiles(timings)
        return result
