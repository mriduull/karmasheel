"""Explicit error types for the embedding infrastructure.

Callers (management commands, future retrieval services) are expected to
catch these rather than letting an ``ImportError`` or raw ``OSError`` from
the underlying ML libraries surface unexplained.
"""


class EmbeddingError(Exception):
    """Base class for all embedding-infrastructure errors."""

    code = "embedding_error"


class EmbeddingDisabledError(EmbeddingError):
    """Raised when a caller asks for the embedding backend while
    ``settings.EMBEDDINGS["ENABLED"]`` is false. The feature is disabled by
    default and must be explicitly enabled for this offline phase."""

    code = "feature_disabled"


class EmbeddingModelUnavailableError(EmbeddingError):
    """Raised when the ``sentence-transformers`` dependency is missing, the
    pinned model/revision cannot be loaded (e.g. no network on first run,
    corrupted cache, revision mismatch), or CPU inference otherwise fails to
    initialize. Never silently falls back to a different model or revision."""

    code = "model_unavailable"


class EmbeddingInputError(EmbeddingError):
    """Raised for invalid caller input: empty text, an empty batch, or a
    non-string item in a batch."""

    code = "invalid_input"


class NonFiniteEmbeddingError(EmbeddingError):
    """Raised when the model produces a NaN or Inf vector component. This
    indicates a corrupted model, a tokenizer/model mismatch, or another
    unexpected runtime failure - never silently normalized or zeroed out."""

    code = "non_finite_embedding"


class IndexNotFoundError(EmbeddingError):
    """Raised when loading an embedding index that has not been built yet."""

    code = "index_not_found"


class IndexCorruptedError(EmbeddingError):
    """Raised when an index artifact fails structural or checksum
    validation - truncated write, unexpected shape, or tampered file."""

    code = "index_corrupted"


class IndexStaleError(EmbeddingError):
    """Raised when an index's recorded model id/revision or corpus content
    hash no longer matches the current configuration or corpus, so the
    index must be rebuilt before it can be trusted for retrieval."""

    code = "index_stale"
