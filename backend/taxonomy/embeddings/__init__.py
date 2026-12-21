"""Reusable local multilingual-E5 embedding and candidate-retrieval infrastructure.

- Requests reach it only through :mod:`taxonomy.semantic_candidates`, and only
  when ``settings.EMBEDDINGS["ENABLED"]`` is true.
- The embedding model is never initialized unless a caller explicitly asks
  for it (via :mod:`taxonomy.embeddings.service`), and never when
  ``settings.EMBEDDINGS["ENABLED"]`` is false.
- Nothing here writes to the database, creates taxonomy records, or creates
  ESCO mappings. Retrieval returns ranked candidates only.

Submodules:

- :mod:`taxonomy.embeddings.config` - configuration resolved from Django settings.
- :mod:`taxonomy.embeddings.errors` - explicit, typed failure modes.
- :mod:`taxonomy.embeddings.service` - lazy-loaded E5 embedding backend.
- :mod:`taxonomy.embeddings.corpus` - local taxonomy / ESCO corpus construction.
- :mod:`taxonomy.embeddings.index` - local, file-based embedding index persistence and search.
"""
