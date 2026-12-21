"""Lazy-loaded, CPU-only multilingual-E5 embedding backend.

Design constraints (Phase 2K.5D):

- The model is loaded at most once per process, on first use, guarded by a
  lock. Nothing below module scope touches the network, the filesystem
  (beyond reading settings), or imports ``sentence_transformers`` eagerly -
  importing this module is always safe during Django startup.
- Query and passage text use different official E5 prefixes. To make it
  impossible for a caller to apply an inconsistent prefix, this module does
  not expose a generic "embed this raw string" method - only
  ``embed_queries`` / ``embed_passages`` (and their single-text wrappers),
  which apply the correct prefix internally and unconditionally.
- Vectors are always L2-normalized, so cosine similarity reduces to a dot
  product - see :func:`cosine_similarity` / :func:`cosine_similarity_matrix`.
- The feature stays disabled unless the caller passes ``force=True`` (used
  by this phase's management commands, which are themselves the explicit
  opt-in) or ``settings.EMBEDDINGS["ENABLED"]`` is true.
"""

from __future__ import annotations

import threading
from dataclasses import astuple
from typing import Sequence

import numpy as np

from .config import PASSAGE_PREFIX, QUERY_PREFIX, EmbeddingConfig
from .errors import (
    EmbeddingDisabledError,
    EmbeddingInputError,
    EmbeddingModelUnavailableError,
    NonFiniteEmbeddingError,
)

_INIT_LOCK = threading.Lock()
_SERVICE_CACHE: dict[tuple, "EmbeddingService"] = {}


def _cache_key(config: EmbeddingConfig) -> tuple:
    # Identity for a loaded model/process: everything that changes which
    # weights are loaded or how inference is configured. Index-related
    # fields (index_dir) deliberately excluded - they don't affect the model.
    return (
        config.model_id,
        config.model_revision,
        config.max_seq_length,
        config.cpu_threads,
        config.model_cache_dir,
        config.local_files_only,
    )


def _validate_text(text, *, label: str) -> str:
    if not isinstance(text, str):
        raise EmbeddingInputError(f"{label} must be a string, got {type(text).__name__}.")
    stripped = text.strip()
    if not stripped:
        raise EmbeddingInputError(f"{label} must not be empty or whitespace-only.")
    return text


def _validate_batch(texts, *, label: str) -> list[str]:
    if texts is None or isinstance(texts, str):
        raise EmbeddingInputError(f"{label} must be a list of strings, not a single string.")
    items = list(texts)
    if not items:
        raise EmbeddingInputError(f"{label} batch must not be empty.")
    return [_validate_text(item, label=f"{label}[{index}]") for index, item in enumerate(items)]


def _check_finite(vectors: np.ndarray, *, source: str) -> np.ndarray:
    if not np.isfinite(vectors).all():
        bad_rows = sorted(set(np.where(~np.isfinite(vectors))[0].tolist()))
        raise NonFiniteEmbeddingError(
            f"{source} produced non-finite values (NaN/Inf) for row(s) {bad_rows}."
        )
    return vectors


class EmbeddingService:
    """A loaded E5 model bound to one :class:`EmbeddingConfig`.

    Not meant to be constructed directly by most callers - use
    :func:`get_service`, which deduplicates identical configs within a
    process and is thread-safe.
    """

    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self._model = None
        self._model_lock = threading.Lock()

    # -- lazy model load -------------------------------------------------

    def _load_model(self):
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is not None:
                return self._model
            try:
                import torch
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise EmbeddingModelUnavailableError(
                    "sentence-transformers (and torch) are not installed. "
                    "Install requirements-embeddings.txt from the repository root "
                    "- see docs/E5_SEMANTIC_RETRIEVAL.md."
                ) from exc

            try:
                torch.set_num_threads(max(1, int(self.config.cpu_threads)))
                model = SentenceTransformer(
                    self.config.model_id,
                    revision=self.config.model_revision,
                    device="cpu",
                    cache_folder=self.config.model_cache_dir or None,
                    **({"local_files_only": True} if self.config.local_files_only else {}),
                )
                model.max_seq_length = self.config.max_seq_length
            except Exception as exc:  # noqa: BLE001 - deliberately broad; see docstring
                raise EmbeddingModelUnavailableError(
                    f"Could not load embedding model {self.config.model_id!r} "
                    f"(revision={self.config.model_revision!r}): {exc}"
                ) from exc

            self._model = model
            return self._model

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    # -- encoding ----------------------------------------------------------

    def _encode(self, prefixed_texts: list[str], *, source: str) -> np.ndarray:
        model = self._load_model()
        vectors = model.encode(
            prefixed_texts,
            batch_size=self.config.batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        vectors = np.asarray(vectors, dtype=np.float32)
        return _check_finite(vectors, source=source)

    def embed_queries(self, texts: Sequence[str]) -> np.ndarray:
        """Embed one or more query strings using the official 'query: ' prefix."""

        validated = _validate_batch(texts, label="query")
        return self._encode([QUERY_PREFIX + t for t in validated], source="embed_queries")

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        """Embed one or more passage strings using the official 'passage: ' prefix."""

        validated = _validate_batch(texts, label="passage")
        return self._encode([PASSAGE_PREFIX + t for t in validated], source="embed_passages")

    def embed_query(self, text: str) -> np.ndarray:
        """Embed a single query string; returns a 1D vector."""

        validated = _validate_text(text, label="query")
        return self._encode([QUERY_PREFIX + validated], source="embed_query")[0]

    def embed_passage(self, text: str) -> np.ndarray:
        """Embed a single passage string; returns a 1D vector."""

        validated = _validate_text(text, label="passage")
        return self._encode([PASSAGE_PREFIX + validated], source="embed_passage")[0]


def get_service(config: EmbeddingConfig | None = None, *, force: bool = False) -> EmbeddingService:
    """Return a process-cached :class:`EmbeddingService` for ``config``.

    Raises :class:`EmbeddingDisabledError` unless ``settings.EMBEDDINGS["ENABLED"]``
    is true, or the caller passes ``force=True``. This phase's management
    commands pass ``force=True`` deliberately - running one of them *is* the
    explicit opt-in. Any other caller (e.g. a future recommendation service)
    must go through the settings flag, which stays off by default.
    """

    resolved = config or EmbeddingConfig.from_settings()
    if not resolved.enabled and not force:
        raise EmbeddingDisabledError(
            "Embedding infrastructure is disabled (settings.EMBEDDINGS['ENABLED'] "
            "is false). Set EMBEDDINGS_ENABLED=true, or call the explicit "
            "management commands, to use it."
        )

    key = _cache_key(resolved)
    service = _SERVICE_CACHE.get(key)
    if service is not None:
        return service

    with _INIT_LOCK:
        service = _SERVICE_CACHE.get(key)
        if service is None:
            service = EmbeddingService(resolved)
            _SERVICE_CACHE[key] = service
        return service


def reset_service_cache() -> None:
    """Drop all cached services. Test-only helper."""

    with _INIT_LOCK:
        _SERVICE_CACHE.clear()


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two 1D vectors.

    Not a calibrated probability or confidence percentage - see
    docs/E5_SEMANTIC_RETRIEVAL.md. If both inputs are already L2-normalized
    (as every vector produced by this module is), this is a plain dot
    product; the explicit norm division below also makes this function
    correct for externally-supplied, non-normalized vectors.
    """

    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def cosine_similarity_matrix(query_vectors: np.ndarray, passage_vectors: np.ndarray) -> np.ndarray:
    """Pairwise cosine similarity between two sets of (ideally normalized) vectors.

    Returns an (n_queries, n_passages) matrix. Assumes row vectors; does not
    assume inputs are already normalized, so it is safe for vectors loaded
    from an older index or produced by any other caller.
    """

    q = np.asarray(query_vectors, dtype=np.float32)
    p = np.asarray(passage_vectors, dtype=np.float32)
    if q.ndim == 1:
        q = q[None, :]
    if p.ndim == 1:
        p = p[None, :]
    q_norm = np.linalg.norm(q, axis=1, keepdims=True)
    p_norm = np.linalg.norm(p, axis=1, keepdims=True)
    q_safe = np.divide(q, q_norm, out=np.zeros_like(q), where=q_norm != 0)
    p_safe = np.divide(p, p_norm, out=np.zeros_like(p), where=p_norm != 0)
    return q_safe @ p_safe.T
