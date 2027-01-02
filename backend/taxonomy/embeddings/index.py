"""Local, file-based embedding index: build, persist, load, and search.

Deliberately minimal for the current dataset size (hundreds of local
skills, tens of thousands of ESCO skill/occupation passages): normalized
float32 NumPy vectors plus a JSON metadata/document sidecar, with exact
(brute-force) cosine-similarity search. No pgvector, FAISS, or external
vector database - see docs/E5_SEMANTIC_RETRIEVAL.md for the rationale and
the measured search latency that justifies it at this scale.

Serialization is restricted to safe formats: ``numpy.save``/``numpy.load``
with ``allow_pickle=False`` for vectors, and plain ``json`` for metadata and
documents. Nothing here ever unpickles an artifact.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import zipfile
from dataclasses import asdict, dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np

from .config import EmbeddingConfig
from .corpus import CORPUS_DOCUMENT_VERSION, CorpusDocument, corpus_content_hash, hash_content_rows
from .errors import IndexCorruptedError, IndexNotFoundError, IndexStaleError

INDEX_FORMAT_VERSION = "embedding-index-v1"
PREFIX_STRATEGY = "passage"  # every indexed document is embedded with the official "passage: " prefix

VECTORS_FILENAME = "vectors.npy"
METADATA_FILENAME = "metadata.json"
DOCUMENTS_FILENAME = "documents.json"

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


@dataclass(frozen=True)
class IndexMetadata:
    format_version: str
    model_id: str
    model_revision: str
    embedding_dim: int
    corpus_type: str
    taxonomy_or_esco_release: str
    corpus_content_hash: str
    document_construction_version: str
    prefix_strategy: str
    created_at: str
    document_count: int
    concept_count: int

    def as_dict(self) -> dict:
        return asdict(self)


def _index_dir(config: EmbeddingConfig, corpus_type: str) -> Path:
    return Path(config.index_dir) / corpus_type


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)


def build_index(
    *,
    corpus_type: str,
    documents: list[CorpusDocument],
    vectors: np.ndarray,
    config: EmbeddingConfig,
    taxonomy_or_esco_release: str,
    created_at: float | None = None,
) -> IndexMetadata:
    """Persist a built index atomically. Caller supplies already-computed
    ``vectors`` (one row per ``documents`` entry, in the same order) so that
    embedding and persistence stay independently testable and so callers
    can report embedding latency separately from index I/O.
    """

    if vectors.shape[0] != len(documents):
        raise ValueError(
            f"vectors row count ({vectors.shape[0]}) does not match document count ({len(documents)})."
        )
    if documents and vectors.shape[1] != config.embedding_dim:
        raise ValueError(
            f"vector dimension ({vectors.shape[1]}) does not match configured "
            f"embedding_dim ({config.embedding_dim})."
        )

    target_dir = _index_dir(config, corpus_type)
    metadata = IndexMetadata(
        format_version=INDEX_FORMAT_VERSION,
        model_id=config.model_id,
        model_revision=config.model_revision,
        embedding_dim=config.embedding_dim,
        corpus_type=corpus_type,
        taxonomy_or_esco_release=taxonomy_or_esco_release,
        corpus_content_hash=corpus_content_hash(documents),
        document_construction_version=CORPUS_DOCUMENT_VERSION,
        prefix_strategy=PREFIX_STRATEGY,
        created_at=_isoformat(created_at if created_at is not None else time.time()),
        document_count=len(documents),
        concept_count=len({doc.concept_id for doc in documents}),
    )

    vectors_buffer = _serialize_vectors(np.asarray(vectors, dtype=np.float32))
    documents_payload = json.dumps(
        [doc.as_dict() for doc in documents], ensure_ascii=False, indent=0
    ).encode("utf-8")
    metadata_payload = json.dumps(metadata.as_dict(), ensure_ascii=False, indent=2).encode("utf-8")

    # Vectors and documents first; metadata.json last and only once both
    # have landed, so a crash mid-write never leaves a metadata.json whose
    # referenced vectors/documents are missing or partial - load() treats
    # a missing metadata.json as "index not found", not "corrupted".
    _atomic_write_bytes(target_dir / VECTORS_FILENAME, vectors_buffer)
    _atomic_write_bytes(target_dir / DOCUMENTS_FILENAME, documents_payload)
    _atomic_write_bytes(target_dir / METADATA_FILENAME, metadata_payload)
    return metadata


def _serialize_vectors(vectors: np.ndarray) -> bytes:
    import io

    buffer = io.BytesIO()
    np.save(buffer, vectors, allow_pickle=False)
    return buffer.getvalue()


def _isoformat(epoch_seconds: float) -> str:
    import datetime

    return datetime.datetime.fromtimestamp(epoch_seconds, tz=datetime.timezone.utc).isoformat()


def _normalize_rows(vectors: np.ndarray) -> np.ndarray:
    """L2-normalize rows exactly as :func:`cosine_similarity_matrix` does.

    Precomputing this once at load time (instead of on every query) gives
    bit-identical similarities to the per-query path, because the same
    float32 operations are applied to the same inputs.
    """

    p = np.asarray(vectors, dtype=np.float32)
    if p.ndim == 1:
        p = p[None, :]
    p_norm = np.linalg.norm(p, axis=1, keepdims=True)
    return np.divide(p, p_norm, out=np.zeros_like(p), where=p_norm != 0)


@dataclass
class LoadedIndex:
    """A validated, in-memory index plus search-time lookup structures.

    The derived arrays below are computed once in ``__post_init__`` from
    ``documents`` and ``vectors`` (which are never modified) so that
    :func:`search` can aggregate passage scores to concepts with NumPy
    instead of a per-passage Python loop:

    - ``normalized_vectors``: L2-normalized copy of ``vectors``.
    - ``concept_ids``: unique concept ids, sorted ascending (so a concept's
      position in this array is also its deterministic tie-break rank).
    - ``passage_order``: stable permutation grouping passage indices by
      concept, preserving original passage order inside each group.
    - ``group_starts`` / ``group_ends``: slice bounds of each concept's
      group within ``passage_order``.

    Treat a ``LoadedIndex`` as immutable after construction.
    """

    metadata: IndexMetadata
    documents: list[dict]
    vectors: np.ndarray
    normalized_vectors: np.ndarray = field(init=False, repr=False)
    concept_ids: list[str] = field(init=False, repr=False)
    passage_order: np.ndarray = field(init=False, repr=False)
    group_starts: np.ndarray = field(init=False, repr=False)
    group_ends: np.ndarray = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.vectors.shape[0] == 0:
            self.normalized_vectors = np.asarray(self.vectors, dtype=np.float32)
            self.concept_ids = []
            self.passage_order = np.zeros(0, dtype=np.int64)
            self.group_starts = np.zeros(0, dtype=np.int64)
            self.group_ends = np.zeros(0, dtype=np.int64)
            return
        self.normalized_vectors = _normalize_rows(self.vectors)
        self.concept_ids = sorted({doc["concept_id"] for doc in self.documents})
        rank_of = {concept_id: rank for rank, concept_id in enumerate(self.concept_ids)}
        passage_concept = np.fromiter(
            (rank_of[doc["concept_id"]] for doc in self.documents),
            dtype=np.int64,
            count=len(self.documents),
        )
        self.passage_order = np.argsort(passage_concept, kind="stable")
        counts = np.bincount(passage_concept, minlength=len(self.concept_ids))
        self.group_ends = np.cumsum(counts)
        self.group_starts = self.group_ends - counts

    @cached_property
    def without_devanagari(self) -> LoadedIndex:
        """The same index with only the passages in Latin letters."""
        kept = [row for row, doc in enumerate(self.documents) if not DEVANAGARI_RE.search(doc["text"])]
        if len(kept) == len(self.documents):
            return self
        return LoadedIndex(self.metadata, [self.documents[row] for row in kept], self.vectors[kept])


_REQUIRED_TEXT_FIELDS = ("concept_id", "concept_type", "passage_kind", "text", "display_name")
_OPTIONAL_TEXT_FIELDS = ("source_uri", "context")
_INTEGER_METADATA_FIELDS = ("embedding_dim", "document_count", "concept_count")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_metadata(metadata: IndexMetadata, corpus_type: str) -> None:
    for name, value in metadata.as_dict().items():
        valid = _is_int(value) and value >= 0 if name in _INTEGER_METADATA_FIELDS else isinstance(value, str)
        if not valid:
            raise IndexCorruptedError(f"Index metadata for {corpus_type!r} has an invalid {name!r} value.")
    if metadata.corpus_type != corpus_type:
        raise IndexCorruptedError(
            f"Index metadata for {corpus_type!r} describes corpus {metadata.corpus_type!r} instead."
        )


def _validate_documents(documents, metadata: IndexMetadata) -> None:
    """Check the sidecar's structure, counts and recomputed content hash."""

    label = f"Documents artifact for {metadata.corpus_type!r}"
    if not isinstance(documents, list):
        raise IndexCorruptedError(f"{label} is not a list.")
    for position, doc in enumerate(documents):
        if not isinstance(doc, dict):
            raise IndexCorruptedError(f"{label} has a non-object entry at position {position}.")
        for name in _REQUIRED_TEXT_FIELDS:
            if not isinstance(doc.get(name), str) or not doc[name]:
                raise IndexCorruptedError(f"{label} has a missing or invalid {name!r} at position {position}.")
        if not _is_int(doc.get("source_pk")):
            raise IndexCorruptedError(f"{label} has a missing or invalid 'source_pk' at position {position}.")
        for name in _OPTIONAL_TEXT_FIELDS:
            if not isinstance(doc.get(name, ""), str):
                raise IndexCorruptedError(f"{label} has an invalid {name!r} at position {position}.")

    if len(documents) != metadata.document_count:
        raise IndexCorruptedError(
            f"{label} has {len(documents)} passages; metadata records {metadata.document_count}."
        )
    concept_count = len({doc["concept_id"] for doc in documents})
    if concept_count != metadata.concept_count:
        raise IndexCorruptedError(f"{label} has {concept_count} concepts; metadata records {metadata.concept_count}.")
    content_hash = hash_content_rows(
        (doc["concept_id"], doc["passage_kind"], doc["text"], doc.get("source_uri", "")) for doc in documents
    )
    if content_hash != metadata.corpus_content_hash:
        raise IndexCorruptedError(f"{label} does not match the content hash recorded in its metadata.")


def load_index(
    config: EmbeddingConfig,
    corpus_type: str,
    *,
    expected_corpus_hash: str | None = None,
    allow_stale: bool = False,
) -> LoadedIndex:
    """Load and validate a persisted index.

    Raises :class:`IndexNotFoundError` if it was never built,
    :class:`IndexCorruptedError` if any artifact fails structural
    validation, and (unless ``allow_stale=True``) :class:`IndexStaleError`
    if the recorded model id/revision no longer matches ``config``, or if
    ``expected_corpus_hash`` is given and differs from what was indexed.
    """

    target_dir = _index_dir(config, corpus_type)
    metadata_path = target_dir / METADATA_FILENAME
    documents_path = target_dir / DOCUMENTS_FILENAME
    vectors_path = target_dir / VECTORS_FILENAME

    if not metadata_path.exists():
        raise IndexNotFoundError(
            f"No {corpus_type!r} embedding index found under {target_dir}. "
            "Build it first with the build_embedding_index management command."
        )

    try:
        metadata_raw = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata = IndexMetadata(**metadata_raw)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        raise IndexCorruptedError(f"Corrupted index metadata at {metadata_path}: {exc}") from exc
    _validate_metadata(metadata, corpus_type)

    if not documents_path.exists() or not vectors_path.exists():
        raise IndexCorruptedError(
            f"Index metadata found at {metadata_path} but documents/vectors artifact(s) are missing."
        )

    try:
        documents = json.loads(documents_path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:  # invalid JSON, undecodable bytes or unreadable file
        raise IndexCorruptedError(f"Corrupted documents artifact at {documents_path}: {exc}") from exc

    try:
        vectors = np.load(vectors_path, allow_pickle=False)
    except (ValueError, EOFError, OSError, zipfile.BadZipFile) as exc:
        raise IndexCorruptedError(f"Corrupted vectors artifact at {vectors_path}: {exc}") from exc
    if not isinstance(vectors, np.ndarray) or vectors.dtype != np.float32:
        raise IndexCorruptedError(f"Vectors artifact at {vectors_path} is not a float32 array.")

    _validate_documents(documents, metadata)
    if (
        vectors.ndim != 2
        or vectors.shape[0] != metadata.document_count
        or vectors.shape[1] != metadata.embedding_dim
    ):
        raise IndexCorruptedError(
            f"Index shape mismatch for {corpus_type!r}: vectors={vectors.shape}, "
            f"documents={len(documents)}, metadata.document_count={metadata.document_count}, "
            f"metadata.embedding_dim={metadata.embedding_dim}."
        )

    if not np.isfinite(vectors).all():
        raise IndexCorruptedError(f"Vectors artifact at {vectors_path} contains NaN or infinite values.")

    if metadata.format_version != INDEX_FORMAT_VERSION:
        raise IndexCorruptedError(
            f"Unsupported index format_version {metadata.format_version!r} "
            f"(expected {INDEX_FORMAT_VERSION!r})."
        )

    # Vectors of another dimension or text prefix cannot be compared with this
    # configuration's queries at all, so allow_stale does not apply.
    if metadata.embedding_dim != config.embedding_dim or metadata.prefix_strategy != PREFIX_STRATEGY:
        raise IndexStaleError(
            f"Index for {corpus_type!r} is incompatible: embedding_dim={metadata.embedding_dim}, "
            f"prefix_strategy={metadata.prefix_strategy!r}; expected {config.embedding_dim} and "
            f"{PREFIX_STRATEGY!r}. Rebuild it."
        )

    if not allow_stale:
        if metadata.model_id != config.model_id or metadata.model_revision != config.model_revision:
            raise IndexStaleError(
                f"Index for {corpus_type!r} was built with model "
                f"{metadata.model_id}@{metadata.model_revision}, but the current "
                f"configuration is {config.model_id}@{config.model_revision}. Rebuild it."
            )
        if expected_corpus_hash is not None and metadata.corpus_content_hash != expected_corpus_hash:
            raise IndexStaleError(
                f"Index for {corpus_type!r} no longer matches the current corpus content "
                "(taxonomy or ESCO data changed since it was built). Rebuild it."
            )

    return LoadedIndex(metadata=metadata, documents=documents, vectors=vectors)


@dataclass(frozen=True)
class RetrievalCandidate:
    concept_id: str
    concept_type: str
    display_name: str
    score: float
    best_passage_kind: str
    best_passage_text: str
    source_pk: int
    source_uri: str


def search_by_script(
    loaded: LoadedIndex, texts: list[str], query_vectors: np.ndarray, *, top_k: int = 10,
) -> list[list[RetrievalCandidate]]:
    """``search()``, where a query without Devanagari ignores the passages in Devanagari.

    In the evaluation, hundreds of Nepali passages pushed the right skill down for
    English queries. Those queries see exactly the passages they saw before.
    """
    results: list = [None] * len(texts)
    for nepali, index in ((True, loaded), (False, loaded.without_devanagari)):
        rows = [row for row, text in enumerate(texts) if bool(DEVANAGARI_RE.search(text)) == nepali]
        if rows:
            for row, found in zip(rows, search(index, query_vectors[rows], top_k=top_k)):
                results[row] = found
    return results


def search(
    loaded: LoadedIndex,
    query_vectors: np.ndarray,
    *,
    top_k: int = 10,
) -> list[list[RetrievalCandidate]]:
    """Deterministic top-K concept retrieval for one or more query vectors.

    Passage-level cosine similarities are aggregated to the concept level by
    taking the *maximum* score across a concept's passages (see
    ``corpus.py`` module docstring for why max rather than sum/mean).
    Ties are broken by ``concept_id`` ascending, so results are reproducible
    across runs given the same index and query vectors.
    """

    if loaded.vectors.shape[0] == 0:
        return [[] for _ in range(np.atleast_2d(query_vectors).shape[0])]

    query = np.asarray(query_vectors, dtype=np.float32)
    if query.ndim == 1:
        query = query[None, :]
    q_norm = np.linalg.norm(query, axis=1, keepdims=True)
    query = np.divide(query, q_norm, out=np.zeros_like(query), where=q_norm != 0)
    similarity = query @ loaded.normalized_vectors.T

    starts = loaded.group_starts
    ends = loaded.group_ends
    tie_rank = np.arange(len(loaded.concept_ids))
    results: list[list[RetrievalCandidate]] = []
    for row in similarity:
        grouped = row[loaded.passage_order]
        # Every group is non-empty, so reduceat yields exactly one max per concept.
        concept_max = np.maximum.reduceat(grouped, starts)
        # Sort by score descending, then concept_id ascending (tie_rank).
        ranked = np.lexsort((tie_rank, -concept_max))[:top_k]

        candidates = []
        for group in ranked.tolist():
            start, end = int(starts[group]), int(ends[group])
            # argmax returns the first maximum, i.e. the lowest passage index
            # among tied passages - the same winner the strict ">" scan picked.
            passage_index = int(loaded.passage_order[start + int(np.argmax(grouped[start:end]))])
            doc = loaded.documents[passage_index]
            candidates.append(
                RetrievalCandidate(
                    concept_id=loaded.concept_ids[group],
                    concept_type=doc["concept_type"],
                    display_name=doc["display_name"],
                    score=float(concept_max[group]),
                    best_passage_kind=doc["passage_kind"],
                    best_passage_text=doc["text"],
                    source_pk=doc["source_pk"],
                    source_uri=doc.get("source_uri", ""),
                )
            )
        results.append(candidates)
    return results
