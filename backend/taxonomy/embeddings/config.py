"""Configuration for the local E5 semantic embedding infrastructure.

Everything is read from ``settings.EMBEDDINGS`` (config/settings.py), which
is disabled by default (``ENABLED: False``) and documented in
docs/E5_SEMANTIC_RETRIEVAL.md. Reading this module never imports
``sentence_transformers`` or touches the network/filesystem beyond the
plain settings dict - it is safe to import during ordinary Django startup.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

# Verified against the official model repository
# https://huggingface.co/intfloat/multilingual-e5-small on 2026-12-19.
# See docs/E5_SEMANTIC_RETRIEVAL.md section "Model specification" for the
# full verification record (architecture, license, prefixes, pooling).
DEFAULT_MODEL_ID = "intfloat/multilingual-e5-small"
DEFAULT_MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
DEFAULT_EMBEDDING_DIM = 384
DEFAULT_MAX_SEQ_LENGTH = 512
DEFAULT_BATCH_SIZE = 32
DEFAULT_CPU_THREADS = 4

# Official E5 prefixes (required by the model card's FAQ #1: omitting them
# causes measurable performance degradation, including for non-English
# text). These are private to this package - see service.py docstring for
# why callers cannot apply them inconsistently.
QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "


@dataclass(frozen=True)
class EmbeddingConfig:
    """Resolved, immutable embedding configuration for one call site."""

    enabled: bool
    model_id: str
    model_revision: str
    embedding_dim: int
    max_seq_length: int
    batch_size: int
    cpu_threads: int
    model_cache_dir: str | None
    index_dir: Path
    local_files_only: bool = False  # never download; use the cached model or fail

    @classmethod
    def from_settings(cls) -> "EmbeddingConfig":
        raw = getattr(settings, "EMBEDDINGS", {}) or {}
        index_dir = raw.get("INDEX_DIR") or str(
            Path(getattr(settings, "BASE_DIR", Path("."))) / "var" / "embeddings_index"
        )
        return cls(
            enabled=bool(raw.get("ENABLED", False)),
            model_id=str(raw.get("MODEL_ID") or DEFAULT_MODEL_ID),
            model_revision=str(raw.get("MODEL_REVISION") or DEFAULT_MODEL_REVISION),
            embedding_dim=int(raw.get("EMBEDDING_DIM") or DEFAULT_EMBEDDING_DIM),
            max_seq_length=int(raw.get("MAX_SEQ_LENGTH") or DEFAULT_MAX_SEQ_LENGTH),
            batch_size=int(raw.get("BATCH_SIZE") or DEFAULT_BATCH_SIZE),
            cpu_threads=int(raw.get("CPU_THREADS") or DEFAULT_CPU_THREADS),
            model_cache_dir=(raw.get("MODEL_CACHE_DIR") or None),
            index_dir=Path(index_dir),
        )

    def replace(self, **overrides) -> "EmbeddingConfig":
        import dataclasses

        return dataclasses.replace(self, **overrides)
