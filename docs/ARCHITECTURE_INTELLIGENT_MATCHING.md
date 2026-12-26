# Architecture Decision: Intelligent Matching Upgrade

- **Status:** Accepted; Phase 0 baseline
- **Date:** 2026-12-15
- **Scope:** Phased evolution of the existing Karmasheel application

## Context

Karmasheel already provides a Django/DRF and React workforce-matching system
with a local taxonomy, aliases, RapidFuzz normalization, explainable reciprocal
recommendations, Leaflet maps, and Geoapify geocoding. The next iteration must
improve occupational coverage, multilingual understanding, route-aware
accessibility, and semantic relevance without replacing working identities,
review workflows, or mandatory eligibility rules.

## Decision

### Occupational knowledge base

Integrate the official ESCO occupations, skills, occupation-skill relationships,
and ISCO groups through additive, non-destructive schema changes. Preserve the
local taxonomy, database identities, aliases, and review workflows. Imported
concepts must retain stable source identifiers, provenance, and release version.

Place the four source CSV files under
`backend/taxonomy/data/esco/<release>/raw/`, where `<release>` is the exact ESCO
release (for example `v1.2.1`). Keep raw files immutable; put any generated,
normalized artifacts in a sibling `processed/` directory. Do not mix official
source files with `taxonomy_v1.json`. A manifest should record filenames,
release, download source, license, checksums, and import time. Decide whether
large raw files belong in Git or external artifact storage only after measuring
their sizes and reviewing repository policy.

### Multilingual NLP

Use Gemini for English, Nepali, Romanized Nepali, and mixed-language extraction
of occupations, skills, and relevant job requirements. Treat model output as
untrusted structured input: validate it against authoritative database concepts,
retain exact matching, aliases, and RapidFuzz, and require user or reviewer
confirmation for uncertain mappings. Secrets belong in environment/server-side
configuration and must never be logged or sent to the browser.

### Location intelligence

Retain Leaflet, OpenStreetMap, and Geoapify. In active recommendation pipelines,
replace Haversine scoring with Geoapify Routing API and Route Matrix API road
distance and estimated duration. Use locality or coordinate bounding boxes for
initial candidate reduction and support transport preferences. Routing failure
must be explicit and must never silently fall back to Haversine. Worker residence
coordinates and precise addresses must be minimized, access-controlled, and not
exposed in employer-facing responses or map markers unless explicitly justified.

### Pretrained retrieval and reranking

Use `intfloat/multilingual-e5-small` for persisted semantic embeddings and
candidate retrieval for both worker-to-job and job-to-worker flows. Avoid
repeated inference by versioning and reusing embeddings. Evaluate
`BAAI/bge-reranker-v2-m3` for contextual relevance; keep it optional behind a
feature flag until latency, memory, and throughput are benchmarked on target
hardware. No custom training or fine-tuning is approved.

### Hybrid reciprocal recommendations

Combine semantic relevance with required and preferred skill coverage, road
distance and travel duration, experience, wage compatibility with explicit wage
units, availability and preferences, and reliability and verification. Preserve
separate worker-side, employer-side, and mutual-fit scores. Mandatory eligibility
requirements are gates and cannot be overridden by semantic similarity. Model
scores are relevance signals, not calibrated probabilities of employment.

### Opportunity advisory

Extend near-miss advice with ESCO occupational relationships, missing skills from
real job requirements, local demand, and route accessibility. Preserve current
near-miss behavior while the richer signals are introduced and evaluated.

## Roadmap and phase gates

1. **Phase 0 — baseline:** environment and instruction audit, architecture
   decision, dataset placement, safe configuration review, baseline tests, and
   hardware assessment.
2. **Phase 1 — ESCO:** additive models/migrations, versioned importer, provenance,
   idempotency, relationship validation, and rollback-safe tests.
3. **Phase 2 — Gemini NLP:** server-side client, schema-constrained extraction,
   authoritative validation, confidence/confirmation flow, privacy controls, and
   deterministic mocked tests.
4. **Phase 3 — Geoapify routing:** candidate prefilter, route/matrix service,
   caching and quotas, explicit failure states, travel preferences, and privacy-
   preserving maps. Phase 3B added the adapter for single routes
   (`backend/recommendations/geoapify_routing.py`), disabled and not yet used by
   recommendations or endpoints. Phase 3C.1
   added the matrix adapter beside it, and Phase 3C.2 the cache and the quota ledger
   in front of both. Phase 3C.3 added worker permission, travel preferences and the
   internal commute service, still without use in matching (`docs/GEOAPIFY_ROUTING.md`).
5. **Phase 4 — multilingual E5:** benchmark, embedding lifecycle/versioning,
   persisted vectors, bidirectional retrieval, and relevance evaluation.
6. **Phase 5 — BGE reranker:** hardware benchmark, feature-flagged reranking,
   latency budgets, fallback to the non-reranked candidate list, and evaluation.
7. **Phase 6 — hybrid reciprocal engine:** eligibility gates, normalized component
   scores, correct wage units, separate directional scores, mutual fit, and
   explanations.
8. **Phase 7 — opportunity advisory:** ESCO adjacency, observed demand, actual
   requirement gaps, accessibility, and improved near-miss ranking.
9. **Phase 8 — integration:** end-to-end tests, offline evaluation, performance and
   privacy review, operational documentation, and controlled rollout.

Each phase stops for review. External API calls use mocks in automated tests;
data imports and model downloads are not part of Phase 0.

## Consequences and safeguards

- Existing behavior remains available during rollout; changes are modular and
  reversible, with feature flags for costly or uncertain components.
- Database evolution is additive. No taxonomy records or migrations are deleted,
  and import failures must roll back atomically.
- API/model versions, inputs needed for reproducibility, and component scores are
  recorded without retaining unnecessary sensitive free text or exact location.
- API quotas, model latency, storage growth, stale embeddings, and upstream
  release changes become operational concerns and require monitoring.
- Evaluation must report retrieval/ranking quality, coverage across supported
  languages, latency, routing failure rate, and reciprocal recommendation quality;
  raw neural scores must not be presented as probabilities.
