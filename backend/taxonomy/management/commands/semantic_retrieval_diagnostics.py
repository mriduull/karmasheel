"""Semantic retrieval diagnostics for the local E5 embedding index.

Runs a fixed set of synthetic occupational expressions (English, Devanagari
Nepali, Romanized Nepali, and mixed language - including hard-negative and
specificity pairs) against a built embedding index, and reports the top-K
candidates alongside a simple lexical (substring/fuzzy) baseline for
comparison.

This command never assigns skills, never writes to the database, and never
treats a high cosine similarity as a calibrated confidence or as proof of
exact equivalence - see taxonomy/embeddings/ module docstrings and
docs/E5_SEMANTIC_RETRIEVAL.md.

Example::

    python manage.py semantic_retrieval_diagnostics --corpus local_skill --top-k 5
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.errors import EmbeddingError
from taxonomy.embeddings.index import load_index, search
from taxonomy.embeddings.service import get_service

# (id, query text, language tag, note) - see Phase 2K.5D spec section 10.
DIAGNOSTIC_QUERIES = [
    ("en-cook", "Cook Nepali food", "en", ""),
    ("rne-cook", "Malai Nepali khana pakauna aauxa", "ne-romanized", ""),
    ("ne-cook", "नेपाली खाना पकाउन सक्छु", "ne", ""),
    ("rne-cook2", "Nepali khana pakaune", "ne-romanized", ""),
    ("en-pipe", "Fit water pipes", "en", ""),
    ("rne-pipe", "Pipe milaune", "ne-romanized", ""),
    ("ne-pipe", "पानीको पाइप जडान गर्ने", "ne", ""),
    ("en-leak", "Repair water leaks", "en", ""),
    ("en-furniture", "Build wooden furniture", "en", ""),
    ("rne-furniture", "Furniture banaune", "ne-romanized", ""),
    ("en-sewing", "Operate sewing machine", "en", ""),
    ("en-alter", "Alter clothes", "en", ""),
    ("en-paint", "Paint interior walls", "en", ""),
    ("en-firstaid", "Basic first aid", "en", ""),
    # Hard-negative / specificity pairs - same root concept, different scope.
    ("en-cooking-generic", "Cooking", "en", "specificity: generic vs. cooking fish"),
    ("en-cooking-fish", "Cooking fish", "en", "specificity: generic vs. cooking fish"),
    ("en-wiring-generic", "Electrical wiring", "en", "specificity: generic vs. house wiring"),
    ("en-wiring-house", "House wiring", "en", "specificity: generic vs. house wiring"),
    ("en-clothing-assembly", "Clothing assembly", "en", "specificity: assembly vs. alteration"),
    ("en-clothing-alteration", "Clothing alteration", "en", "specificity: assembly vs. alteration"),
    ("en-driving-ability", "Can drive a car", "en", "driving ability vs. licence"),
    ("en-driving-licence", "Holds a driving licence", "en", "driving ability vs. licence"),
    ("en-moto-repair", "Motorcycle repair", "en", "repair vs. engine diagnosis"),
    ("en-engine-diagnosis", "Engine diagnosis", "en", "repair vs. engine diagnosis"),
    ("en-occupation-electrician", "Electrician", "en", "occupation name vs. individual skill"),
    ("en-skill-house-wiring", "Install house wiring", "en", "occupation name vs. individual skill"),
]

LEXICAL_LIMIT = 5


def _lexical_baseline(corpus_type: str, query: str):
    if corpus_type == "local_skill":
        from taxonomy.services import get_similar_skill_suggestions

        ranked = get_similar_skill_suggestions(query, limit=LEXICAL_LIMIT)
        return [(skill.name, f"id={skill.pk}", round(score, 1)) for skill, score in ranked]

    from taxonomy.esco_services import search_esco_occupations, search_esco_skills

    if corpus_type == "esco_skill":
        results = search_esco_skills(query, limit=LEXICAL_LIMIT)
    else:
        results = search_esco_occupations(query, limit=LEXICAL_LIMIT)
    return [(item.preferred_label, item.concept_uri, None) for item in results]


class Command(BaseCommand):
    help = "Run synthetic multilingual queries against a built embedding index and report candidates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--corpus",
            default="local_skill",
            choices=["local_skill", "esco_skill", "esco_occupation"],
            help="Which built index to query (default: local_skill).",
        )
        parser.add_argument("--top-k", type=int, default=5)
        parser.add_argument(
            "--query",
            action="append",
            default=None,
            help="Run one ad-hoc query instead of the built-in diagnostic set. Repeatable.",
        )

    def handle(self, *args, **options):
        corpus_type = options["corpus"]
        top_k = options["top_k"]
        config = EmbeddingConfig.from_settings()

        try:
            loaded = load_index(config, corpus_type)
        except EmbeddingError as exc:
            raise CommandError(
                f"{exc}\nBuild it first: python manage.py build_embedding_index --corpus {corpus_type}"
            ) from exc

        self.stdout.write(
            f"Index: {corpus_type} | model={loaded.metadata.model_id}@{loaded.metadata.model_revision} "
            f"| documents={loaded.metadata.document_count} concepts={loaded.metadata.concept_count} "
            f"| release={loaded.metadata.taxonomy_or_esco_release}\n"
        )

        if options["query"]:
            queries = [(f"adhoc-{i}", text, "unspecified", "") for i, text in enumerate(options["query"])]
        else:
            queries = DIAGNOSTIC_QUERIES

        try:
            service = get_service(config, force=True)
        except EmbeddingError as exc:
            raise CommandError(str(exc)) from exc

        for query_id, text, language, note in queries:
            query_vector = service.embed_query(text)
            [semantic_candidates] = search(loaded, query_vector[None, :], top_k=top_k)

            self.stdout.write(self.style.MIGRATE_HEADING(f"[{query_id}] ({language}) {text!r} {note}"))
            self.stdout.write("  semantic:")
            if not semantic_candidates:
                self.stdout.write("    (no candidates - empty index)")
            for rank, candidate in enumerate(semantic_candidates, start=1):
                self.stdout.write(
                    f"    {rank}. {candidate.display_name!r} "
                    f"[{candidate.concept_id}] cos_sim={candidate.score:.4f} "
                    f"via {candidate.best_passage_kind}:{candidate.best_passage_text!r}"
                )

            try:
                lexical_results = _lexical_baseline(corpus_type, text)
            except Exception as exc:  # noqa: BLE001 - diagnostics must not crash on a baseline failure
                lexical_results = []
                self.stdout.write(f"  lexical baseline failed: {exc}")
            self.stdout.write("  lexical baseline:")
            if not lexical_results:
                self.stdout.write("    (no matches)")
            for rank, (name, identifier, score) in enumerate(lexical_results, start=1):
                score_text = f" score={score}" if score is not None else ""
                self.stdout.write(f"    {rank}. {name!r} [{identifier}]{score_text}")
            self.stdout.write("")

        self.stdout.write(
            self.style.WARNING(
                "Note: cosine similarity is not a calibrated probability and is not proof of "
                "exact equivalence - see docs/E5_SEMANTIC_RETRIEVAL.md."
            )
        )
