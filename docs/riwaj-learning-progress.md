# Riwaj's Learning Progress

**2026-12-23 · Phase 1 — Existing implementation**

Read this record at the start of each learning session and update it after each milestone. Teach one concept at a time, ask for an explanation in Riwaj’s own words, and distinguish demonstrated understanding from material introduced. Discuss design changes before implementing them.

## Progress

- **Covered** — Architecture overview, standardized skills, aliases and duplicate inputs.
- **Demonstrated** — Riwaj correctly predicted that three phrases resolving to one tag produce one distinct saved skill. He recognized aliases as alternate expressions and recalled lowercasing, confidence checks and admin review.
- **Second teach-back** — Riwaj explained that an exact alias bypasses fuzzy matching and saved tags need no repeat text comparison. He questioned high-scoring mistakes and recalled reversed phrases failing during the defense. Check the distinction between `ghar`, `car` and `core` below.

## Corrections and evidence

- A `SkillTag` is a database record with a name, subcategory and active flag. Its ID identifies the record. A `SkillAlias` points to it. For example, `ghar wiring` and `home wiring` point to House Wiring under Construction & Repair → Electrical.
- Riwaj placed alias lookup inside recommendation scoring. Phrase resolution happens upstream. The skill score compares sets of saved tag IDs, so different wording can contribute the same single match.
- Preprocessing lowercases text, replaces punctuation with spaces and collapses repeated whitespace. It preserves word boundaries. Exact name, alias and supported action-phrase matches return early.
- The defense slide suggests fuzzy scoring always follows alias lookup. Read-only local checks with the default threshold showed `Electric safety.` → Electrical Safety by exact alias (100), while `Electric saftey` → Electrical Safety by fuzzy matching (93.33 versus 66.67 for Electrical Repair). RapidFuzz similarity measures text resemblance, not probability. The best skill must score at least 85 by default and lead the next distinct skill by at least 5 points.

## Defense investigation — 2026-12-23

- **Correction** — Riwaj expected the highest score to win. A 92 vs 90 result fails the five-point margin (92 − 90 = 2). Even passing both checks can give the wrong meaning.
- **Verified locally** — `ghar wiring` is an exact alias. `car wiring` resolves to House Wiring by fuzzy similarity (85.71), a potential false positive for automotive work. `core wiring` stays unmatched. The free-text normalizer also accepts `no house wiring`, illustrating the risk of ignoring context.
- **Read-only experiment** — `wiring house`, `wiring ghar` and `wiring at house` were unmatched. Comparing sorted words with RapidFuzz `token_sort_ratio` ranked House Wiring first (100, 100, 88.89). Across 440 synthetic reversals of unambiguous two-word local names/aliases absent in reversed form, the current ratio with default gates deferred all 440. Token sorting recovered all 440 source tags. This tests word order only, not real-world accuracy.
- **Proposed, not implemented** — Suggest reordered matches for confirmation. Evaluate on unseen multilingual examples, ambiguous terms and negatives. The separate description path in [nlp_services.py](../backend/taxonomy/nlp_services.py) uses `_analyze_occupational_text`, contextual validation and optional [semantic retrieval](../backend/taxonomy/semantic_candidates.py) via `retrieve_skill_candidates`.

## Code map

| Stage | Entry points |
| --- | --- |
| Vocabulary | [models.py](../backend/taxonomy/models.py) — `Category` → `Subcategory` → `SkillTag`, plus `SkillAlias` and `UnmatchedSkillTerm`. [Seed data](../backend/taxonomy/data/taxonomy_v1.json) |
| Worker input | [Profile.tsx](../frontend/src/pages/worker/Profile.tsx) — `SkillsSection` receives phrases from `NaturalLanguageSkillAssistant` and `SkillChipInput`, and IDs from `ManualSkillPicker`. [taxonomy.ts](../frontend/src/api/endpoints/taxonomy.ts) — `analyzeOccupationalText`, `inferJobTaxonomy`, `fetchTaxonomyTree` |
| Preview and normalization | [views.py](../backend/taxonomy/views.py) — `JobTaxonomyInferenceView` previews without logging unmatched terms. [services.py](../backend/taxonomy/services.py) — `preprocess_skill_phrase`, `normalize_skill_phrase`, `_best_fuzzy_candidate`, `get_similar_skill_suggestions`. [Regression test](../backend/taxonomy/tests.py) — `test_electric_safety_alias_resolves_to_electrical_safety` |
| Save | [profiles.ts](../frontend/src/api/endpoints/profiles.ts) — `updateWorkerProfile` sends PATCH to `/api/profiles/worker/me/`. [WorkerProfileSerializer._apply_skill_inputs](../backend/profiles/serializers.py) resolves phrases, combines selections and sets `WorkerProfile.skills`. [JobPost](../backend/jobs/models.py) stores required and preferred tags. |
| Recommendations | [services.py](../backend/recommendations/services.py) — `calculate_skill_score`, `evaluate_match`. [advisory.py](../backend/recommendations/advisory.py) — `find_near_miss_jobs`, `rank_missing_skills` |

## Resume here

1. Ask Riwaj to apply both gates to 94 vs 91 and explain why a passing score for automotive wiring can still be wrong. Revisit suggestion versus automatic assignment.
2. Trace one free-text chip from preview through save and admin review. Contrast manual ID selection.
3. Continue with taxonomy and multilingual normalization, then recommendation scoring and opportunity gaps. Live provider configuration and multilingual accuracy remain unverified.
