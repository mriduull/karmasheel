"""Provisional Recall@K / MRR evaluation of local-skill semantic retrieval.

Uses the existing quality-v6 r2 development annotations
(taxonomy/data/nlp_evaluation_v6_draft_r2.json, overlaying
nlp_evaluation_v6_draft.json) wherever a human reviewer has already
identified an equivalent, existing local SkillTag for a skill concept
(``local_skill.relationship == "equivalent"`` and
``coverage_status == "existing"``, and the concept is not negated). Those
are the only "eligible" queries scored here - see Phase 2K.5D spec section
11: a sample is never penalized for an expected concept that does not
(yet) exist in the local taxonomy. Those are reported separately as
"taxonomy gaps" (``relationship == "missing"``), not scored as retrieval
failures.

This command is read-only: it does not modify the held-out dataset, and it
does not tune any threshold against it - it only measures and reports.

Example::

    python manage.py evaluate_embedding_retrieval --top-k 10
"""

from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.errors import EmbeddingError
from taxonomy.embeddings.index import load_index, search_by_script
from taxonomy.embeddings.service import get_service
from taxonomy.quality_v6 import load_annotation_document

DEFAULT_SAMPLES = Path(__file__).resolve().parents[2] / "data" / "nlp_evaluation_v1.json"
DEFAULT_ANNOTATIONS = Path(__file__).resolve().parents[2] / "data" / "nlp_evaluation_v6_draft_r2.json"


def _collect_eligible_queries(samples_path: Path, annotations_path: Path):
    samples = json.loads(samples_path.read_text(encoding="utf-8"))
    merged = load_annotation_document(annotations_path, samples)
    samples_by_id = {sample["id"]: sample for sample in samples}

    eligible = []
    gaps = []
    for annotated in merged["samples"]:
        sample = samples_by_id[annotated["id"]]
        for concept in annotated.get("fields", {}).get("skills", {}).get("concepts", []):
            local_skill = concept.get("local_skill")
            if not local_skill:
                continue
            if concept.get("polarity") == "negated":
                continue
            if local_skill.get("relationship") == "missing":
                gaps.append(
                    {
                        "sample_id": sample["id"],
                        "concept_id": concept.get("concept_id"),
                        "accepted_expressions": concept.get("accepted_expressions", []),
                    }
                )
                continue
            if local_skill.get("relationship") != "equivalent" or local_skill.get("coverage_status") != "existing":
                continue
            eligible.append(
                {
                    "sample_id": sample["id"],
                    "language": sample.get("language", "unspecified"),
                    "raw_input": sample.get("input", ""),
                    "normalized_phrases": concept.get("accepted_expressions", []) or [],
                    "expected_concept_id": f"local_skill:{local_skill['id']}",
                }
            )
    return eligible, gaps


def _rank_of(expected_concept_id, candidates):
    for rank, candidate in enumerate(candidates, start=1):
        if candidate.concept_id == expected_concept_id:
            return rank
    return None


def _recall_at_k(ranks, k):
    if not ranks:
        return None
    hits = sum(1 for rank in ranks if rank is not None and rank <= k)
    return round(hits / len(ranks), 4)


def _mrr(ranks):
    if not ranks:
        return None
    return round(sum((1.0 / rank) if rank else 0.0 for rank in ranks) / len(ranks), 4)


def _summarize(ranks, top_k):
    return {
        "n": len(ranks),
        "recall@1": _recall_at_k(ranks, 1),
        "recall@3": _recall_at_k(ranks, 3),
        "recall@5": _recall_at_k(ranks, 5),
        f"recall@{top_k}": _recall_at_k(ranks, top_k),
        "mrr": _mrr(ranks),
    }


class Command(BaseCommand):
    help = "Provisional Recall@K / MRR evaluation of local-skill semantic retrieval against quality-v6 r2 annotations."

    def add_arguments(self, parser):
        parser.add_argument("--top-k", type=int, default=10)
        parser.add_argument("--samples", default=str(DEFAULT_SAMPLES))
        parser.add_argument("--annotations", default=str(DEFAULT_ANNOTATIONS))

    def handle(self, *args, **options):
        top_k = options["top_k"]
        eligible, gaps = _collect_eligible_queries(Path(options["samples"]), Path(options["annotations"]))

        if not eligible:
            raise CommandError("No eligible queries found (no equivalent+existing local_skill annotations).")

        config = EmbeddingConfig.from_settings()
        try:
            loaded = load_index(config, "local_skill")
            service = get_service(config, force=True)
        except EmbeddingError as exc:
            raise CommandError(
                f"{exc}\nBuild it first: python manage.py build_embedding_index --corpus local_skill"
            ) from exc

        from taxonomy.services import get_similar_skill_suggestions

        raw_ranks, normalized_ranks, lexical_ranks, union_ranks = [], [], [], []
        by_language_raw = {}
        rows = []

        for item in eligible:
            expected = item["expected_concept_id"]

            raw_vector = service.embed_query(item["raw_input"])
            [raw_candidates] = search_by_script(loaded, [item["raw_input"]], raw_vector[None, :], top_k=top_k)
            raw_rank = _rank_of(expected, raw_candidates)
            raw_ranks.append(raw_rank)
            by_language_raw.setdefault(item["language"], []).append(raw_rank)

            normalized_query = item["normalized_phrases"][0] if item["normalized_phrases"] else item["raw_input"]
            norm_vector = service.embed_query(normalized_query)
            [norm_candidates] = search_by_script(loaded, [normalized_query], norm_vector[None, :], top_k=top_k)
            norm_rank = _rank_of(expected, norm_candidates)
            normalized_ranks.append(norm_rank)

            lexical_matches = get_similar_skill_suggestions(normalized_query, limit=top_k)
            lexical_candidate_ids = [f"local_skill:{skill.pk}" for skill, _score in lexical_matches]
            lexical_rank = (
                lexical_candidate_ids.index(expected) + 1 if expected in lexical_candidate_ids else None
            )
            lexical_ranks.append(lexical_rank)

            union_ids = []
            for candidate in norm_candidates:
                if candidate.concept_id not in union_ids:
                    union_ids.append(candidate.concept_id)
            for candidate_id in lexical_candidate_ids:
                if candidate_id not in union_ids:
                    union_ids.append(candidate_id)
            union_rank = union_ids.index(expected) + 1 if expected in union_ids else None
            union_ranks.append(union_rank)

            rows.append((item["sample_id"], item["language"], raw_rank, norm_rank, lexical_rank, union_rank))

        self.stdout.write(f"Eligible queries: {len(eligible)}  |  Taxonomy gaps (no equivalent concept): {len(gaps)}\n")

        self.stdout.write(self.style.MIGRATE_HEADING("Per-sample ranks (None = not retrieved in top-%d)" % top_k))
        for sample_id, language, raw_rank, norm_rank, lexical_rank, union_rank in rows:
            self.stdout.write(
                f"  {sample_id:10s} [{language:13s}] raw={raw_rank} normalized={norm_rank} "
                f"lexical={lexical_rank} union={union_rank}"
            )

        self.stdout.write("\n" + self.style.MIGRATE_HEADING("Raw multilingual input (semantic)"))
        self.stdout.write(json.dumps(_summarize(raw_ranks, top_k), indent=2))

        self.stdout.write("\n" + self.style.MIGRATE_HEADING("Normalized phrase (semantic)"))
        self.stdout.write(json.dumps(_summarize(normalized_ranks, top_k), indent=2))

        self.stdout.write("\n" + self.style.MIGRATE_HEADING("Lexical baseline (RapidFuzz, normalized phrase)"))
        self.stdout.write(json.dumps(_summarize(lexical_ranks, top_k), indent=2))

        self.stdout.write("\n" + self.style.MIGRATE_HEADING("Candidate union (semantic + lexical, normalized phrase)"))
        self.stdout.write(json.dumps(_summarize(union_ranks, top_k), indent=2))

        self.stdout.write("\n" + self.style.MIGRATE_HEADING("By language (raw multilingual input, semantic)"))
        for language, ranks in sorted(by_language_raw.items()):
            self.stdout.write(f"  {language}: {json.dumps(_summarize(ranks, top_k))}")

        self.stdout.write(
            "\n"
            + self.style.WARNING(
                f"Taxonomy gaps (expected concept has no equivalent local skill - excluded above, n={len(gaps)}):"
            )
        )
        for gap in gaps:
            self.stdout.write(f"  {gap['sample_id']}: {gap['concept_id']} {gap['accepted_expressions']}")

        self.stdout.write(
            "\n"
            + self.style.WARNING(
                "Provisional: n={} is small and this overlaps the quality-v6 development set used to "
                "iterate on annotations; treat all metrics above as indicative, not final.".format(len(eligible))
            )
        )
