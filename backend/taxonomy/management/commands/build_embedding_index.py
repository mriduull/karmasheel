"""Build (or inspect) a local E5 embedding index for one occupational corpus.

Phase 2K.5D infrastructure command. Reads existing taxonomy/ESCO database
records (never writes to the database), embeds every passage with the
official "passage: " prefix, and atomically persists a local index under
settings.EMBEDDINGS["INDEX_DIR"].

Examples::

    python manage.py build_embedding_index --corpus local_skill
    python manage.py build_embedding_index --corpus esco_skill --batch-size 64
    python manage.py build_embedding_index --corpus esco_occupation --dry-run
"""

from __future__ import annotations

import time

from django.core.management.base import BaseCommand, CommandError

from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.corpus import CORPUS_BUILDERS, corpus_content_hash
from taxonomy.embeddings.errors import EmbeddingError
from taxonomy.embeddings.index import build_index
from taxonomy.embeddings.service import get_service


def _release_label(corpus_type: str) -> str:
    if corpus_type == "local_skill":
        return "local"
    from taxonomy.models import EscoDatasetRelease

    release = EscoDatasetRelease.objects.order_by("-version").first()
    return f"ESCO {release.version}" if release else "ESCO (no release imported)"


class Command(BaseCommand):
    help = "Build a local E5 embedding index for local_skill, esco_skill, or esco_occupation."

    def add_arguments(self, parser):
        parser.add_argument(
            "--corpus",
            required=True,
            choices=sorted(CORPUS_BUILDERS.keys()),
            help="Which corpus to embed and index.",
        )
        parser.add_argument("--model-revision", default=None, help="Override the pinned model revision.")
        parser.add_argument("--batch-size", type=int, default=None, help="Override the encode batch size.")
        parser.add_argument("--threads", type=int, default=None, help="Override the CPU thread count.")
        parser.add_argument("--output", default=None, help="Override the index base directory.")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Build the corpus and report document/concept counts without embedding or writing an index.",
        )

    def handle(self, *args, **options):
        corpus_type = options["corpus"]
        config = EmbeddingConfig.from_settings()
        overrides = {}
        if options["model_revision"]:
            overrides["model_revision"] = options["model_revision"]
        if options["batch_size"]:
            overrides["batch_size"] = options["batch_size"]
        if options["threads"]:
            overrides["cpu_threads"] = options["threads"]
        if options["output"]:
            overrides["index_dir"] = options["output"]
        if overrides:
            config = config.replace(**overrides)

        self.stdout.write(f"Building corpus: {corpus_type} ...")
        t0 = time.monotonic()
        documents = CORPUS_BUILDERS[corpus_type]()
        build_elapsed = time.monotonic() - t0
        concept_count = len({doc.concept_id for doc in documents})
        self.stdout.write(
            f"  {len(documents)} passages across {concept_count} concepts "
            f"(corpus build took {build_elapsed:.2f}s)."
        )
        if not documents:
            raise CommandError(
                f"Corpus {corpus_type!r} produced zero documents - nothing to index. "
                "Check that the taxonomy/ESCO data is seeded/imported."
            )

        content_hash = corpus_content_hash(documents)
        self.stdout.write(f"  corpus_content_hash={content_hash}")

        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run: skipping embedding and index write."))
            return

        try:
            service = get_service(config, force=True)
            t0 = time.monotonic()
            texts = [doc.text for doc in documents]
            vectors = service.embed_passages(texts)
            embed_elapsed = time.monotonic() - t0
            self.stdout.write(
                f"  embedded {len(texts)} passages in {embed_elapsed:.2f}s "
                f"({embed_elapsed / len(texts) * 1000:.2f} ms/passage)."
            )

            t0 = time.monotonic()
            metadata = build_index(
                corpus_type=corpus_type,
                documents=documents,
                vectors=vectors,
                config=config,
                taxonomy_or_esco_release=_release_label(corpus_type),
            )
            write_elapsed = time.monotonic() - t0
        except EmbeddingError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(self.style.SUCCESS(f"  index written in {write_elapsed:.2f}s."))
        self.stdout.write(f"  model: {metadata.model_id}@{metadata.model_revision}")
        self.stdout.write(f"  embedding_dim: {metadata.embedding_dim}")
        self.stdout.write(f"  documents: {metadata.document_count}, concepts: {metadata.concept_count}")
        self.stdout.write(f"  index_dir: {config.index_dir / corpus_type}")
