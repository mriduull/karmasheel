"""Reusable local multilingual-E5 embedding and candidate-retrieval infrastructure.

Phase 2K.5D. This package is infrastructure and offline benchmarking only:

- It is never imported by ``taxonomy.apps``, ``nlp_services``, or any other
  module that runs during ordinary Django startup or request handling.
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
