"""Semantic candidates for the occupational NLP pipeline (Phase 2K.5E.1).

Turns already validated, still unresolved skill phrases into a small set of
live ``SkillTag`` / ``EscoSkill`` records for the existing bundled
disambiguation. Similarity only decides what the provider is asked about: it
never selects a skill, and scores are not returned.

Every failure (feature off, missing dependency or model, missing, stale or
damaged index) yields no candidates, so callers fall back to the lexical path.
"""

import logging
import threading
import time
from dataclasses import dataclass, field

from .embeddings.config import EmbeddingConfig
from .embeddings.errors import EmbeddingError, EmbeddingModelUnavailableError, IndexStaleError
from .models import EscoDatasetRelease, EscoSkill, SkillTag
from .services import get_similar_skill_suggestions

logger = logging.getLogger(__name__)

LOCAL_SKILL, ESCO_SKILL = "local_skill", "esco_skill"
MAX_PHRASES = 8  # skills per analysis that may use semantic retrieval
MAX_LOCAL, MAX_ESCO = 6, 4  # candidates per skill
ENGLISH_DEPTH, PHRASE_DEPTH, LEXICAL_DEPTH = 4, 2, 2
MODEL_RETRY_SECONDS = 300

DISABLED, NOT_NEEDED, USED, UNAVAILABLE = "disabled", "not_needed", "used", "unavailable"
LOADING, READY, FAILED = "loading", "ready", "failed"  # process status; see status()

_LOCK = threading.Lock()
_INDEXES = {}  # corpus -> (file signature, LoadedIndex or the EmbeddingError it raised)
_model_retry_at = 0.0
_last_outcome = None  # READY or FAILED: how the latest attempt in this process ended


@dataclass
class SkillCandidates:
    local: list = field(default_factory=list)
    esco: list = field(default_factory=list)


def is_enabled():
    return EmbeddingConfig.from_settings().enabled


def status():
    """Whether this process can use semantic retrieval, without loading or querying anything.

    ``loading`` lasts until the first attempt ends. Without a warm-up, that attempt is the
    first analysis that needs semantic retrieval. ``failed`` lasts until an attempt succeeds.
    """
    return (_last_outcome or LOADING) if is_enabled() else DISABLED


def reset_cache():
    """Forget loaded indexes and past failures. Test-only helper."""
    global _last_outcome, _model_retry_at
    _last_outcome = None
    with _LOCK:
        _INDEXES.clear()
        _model_retry_at = 0.0


def _signature(config, corpus):
    files = sorted((config.index_dir / corpus).glob("*.*"))
    return (config, *((path.name, path.stat().st_mtime_ns, path.stat().st_size) for path in files))


def _load(config, corpus):
    """Load an index once per process; reload, or retry a failure, only when its files change."""
    from .embeddings.index import load_index

    with _LOCK:
        signature = _signature(config, corpus)
        cached = _INDEXES.get(corpus)
        if cached is None or cached[0] != signature:
            try:
                value = load_index(config, corpus)
            except EmbeddingError as exc:
                value = exc
            cached = _INDEXES[corpus] = (signature, value)
    if isinstance(cached[1], EmbeddingError):
        raise cached[1]
    return cached[1]


def _check_current(corpus, metadata):
    """Reject an index that no longer describes the database."""
    if corpus == LOCAL_SKILL:
        from .embeddings.corpus import build_local_skill_corpus, corpus_content_hash

        current = metadata.corpus_content_hash == corpus_content_hash(build_local_skill_corpus())
    else:
        # Hashing the full ESCO corpus takes seconds; imports are versioned.
        release = EscoDatasetRelease.objects.order_by("-version").first()
        current = (
            release is not None and metadata.taxonomy_or_esco_release == f"ESCO {release.version}"
            and metadata.concept_count == EscoSkill.objects.filter(release=release).count()
        )
    if not current:
        raise IndexStaleError(f"The {corpus} index does not match the current database. Rebuild it.")


def _usable_indexes(config):
    usable = {}
    for corpus in (LOCAL_SKILL, ESCO_SKILL):
        try:
            loaded = _load(config, corpus)
            _check_current(corpus, loaded.metadata)
            usable[corpus] = loaded
        except EmbeddingError as exc:
            logger.warning("Semantic retrieval skipped the %s index (%s).", corpus, exc.code)
    return usable


def _embed(config, texts):
    global _model_retry_at
    from .embeddings.service import get_service

    if time.monotonic() < _model_retry_at:
        raise EmbeddingModelUnavailableError("The embedding model recently failed to load.")
    try:
        return get_service(config).embed_queries(texts)
    except EmbeddingModelUnavailableError:
        _model_retry_at = time.monotonic() + MODEL_RETRY_SECONDS
        raise


def _unique(*rankings, limit):
    return list(dict.fromkeys(key for ranking in rankings for key in ranking))[:limit]


def _retrieve(phrases):
    from .embeddings.index import search, search_by_script

    # A web request must never start a model download.
    config = EmbeddingConfig.from_settings().replace(local_files_only=True)
    indexes = _usable_indexes(config)
    if not indexes:
        return None

    # Encode each distinct text once, in one batch.
    texts = list(dict.fromkeys(text for pair in phrases for text in pair))
    row = {text: number for number, text in enumerate(texts)}
    vectors = _embed(config, texts)
    english = vectors[[row[pair[1]] for pair in phrases]]
    original = vectors[[row[pair[0]] for pair in phrases]]

    local_keys, esco_keys = [[] for _ in phrases], [[] for _ in phrases]
    names = {}
    if LOCAL_SKILL in indexes:
        loaded = indexes[LOCAL_SKILL]
        by_english = search_by_script(loaded, [pair[1] for pair in phrases], english, top_k=ENGLISH_DEPTH)
        by_original = search_by_script(loaded, [pair[0] for pair in phrases], original, top_k=PHRASE_DEPTH)
        for number, (_, text) in enumerate(phrases):
            names.update({c.source_pk: c.display_name for c in (*by_english[number], *by_original[number])})
            lexical = [skill.pk for skill, _ in get_similar_skill_suggestions(text, limit=LEXICAL_DEPTH)]
            # The normalized English ranks first: it is the best measured query.
            local_keys[number] = _unique(
                (c.source_pk for c in by_english[number]), (c.source_pk for c in by_original[number]),
                lexical, limit=MAX_LOCAL,
            )
    if ESCO_SKILL in indexes:
        for number, found in enumerate(search(indexes[ESCO_SKILL], english, top_k=MAX_ESCO)):
            esco_keys[number] = [c.source_uri for c in found]

    # Resolve against live records so a deleted or renamed concept is dropped.
    skills = {
        skill.pk: skill
        for skill in SkillTag.objects.filter(pk__in={pk for keys in local_keys for pk in keys}, is_active=True)
        .select_related("subcategory__category")
        if names.get(skill.pk, skill.name) == skill.name
    }
    concepts = {}
    if ESCO_SKILL in indexes:
        version = indexes[ESCO_SKILL].metadata.taxonomy_or_esco_release.removeprefix("ESCO ")
        concepts = {
            concept.concept_uri: concept for concept in EscoSkill.objects.filter(
                concept_uri__in={uri for keys in esco_keys for uri in keys}, release__version=version,
            )
        }
    return [
        SkillCandidates([skills[k] for k in local if k in skills], [concepts[k] for k in esco if k in concepts])
        for local, esco in zip(local_keys, esco_keys)
    ]


def retrieve_skill_candidates(phrases):
    """Return ``(status, candidates)`` for ``(original phrase, normalized English)`` pairs.

    ``candidates`` lines up with ``phrases``; entries are ``None`` where semantic
    retrieval was not attempted or not available. Never raises.
    """
    global _last_outcome
    nothing = [None] * len(phrases)
    if not is_enabled():
        return DISABLED, nothing
    # Either text may be blank after trimming; use the other one for both.
    bounded = [(a.strip() or b.strip(), b.strip() or a.strip()) for a, b in phrases[:MAX_PHRASES]]
    if not bounded:
        return NOT_NEEDED, nothing
    try:
        found = _retrieve(bounded)
    except EmbeddingError as exc:
        logger.warning("Semantic retrieval is unavailable (%s).", exc.code)
        found = None
    except Exception as exc:  # optional feature: a model runtime error must not fail the analysis
        # The type only: messages and tracebacks can hold private paths or connection details.
        logger.error("Semantic retrieval failed (%s).", type(exc).__name__)
        found = None
    _last_outcome = FAILED if found is None else READY
    if found is None:
        return UNAVAILABLE, nothing
    return USED, [*found, *nothing[len(found):]]
