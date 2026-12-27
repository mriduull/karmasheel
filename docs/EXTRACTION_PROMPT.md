# Extraction and disambiguation prompts (Phases 2K.5F.1 to 2K.5F.3)

**Status: development checkpoint, not production-ready.** On 2026-12-21 `extraction-v2` was tested
live on 10 synthetic samples and `disambiguation-v2` on 6. These are too few to establish accuracy. `disambiguation-v3` has not been tested live.
All production feature flags remain disabled. `extraction-v3` (below) has only been checked offline.

`backend/taxonomy/extraction_prompt.py` holds two instructions:

| Instruction | Length | SHA-256 |
|---|---|---|
| Extraction (`extraction-v3`) | 4,264 characters | `c2ff3ca2806396152fc2394cae26b210a0efccfe8209f4ddaab7b65de86b0474` |
| Disambiguation (`disambiguation-v3`, not tested live) | 2,026 characters | `92e3c0c83172d19e73fa73ddff49fd8048cea78746e81bce929cbdc63aa2b777` |

The original text, used for disambiguation up to and including the live smoke test, has hash
`7b4db067853af1f130aa378cf31f0fc6a4f4acfe6f381026e321ad8c035a953f`. A test fails if either current
hash changes.

## Why extraction changed

Faults in the 50 stored Groq extractions, and the rule that addresses each:

| Fault | Example | Rule |
|---|---|---|
| Tasks merged | `rn-06` "mix wall paint and colour" | One entry per task, even with a shared verb |
| Title derived from tasks | `en-02`, `en-04`, `ne-06`, `mx-09` | Only stated titles |
| Licence returned as a skill | `en-05`, `ne-05`, `rn-05`, `mx-05` | Licences are qualifications only |
| Present ability returned as experience | `en-04` | Only stated past work or duration |
| Requirement missing or inconsistent | `rn-05`, and `unspecified` for workers | Explicit rule per context |
| Filler in the English name | `ne-03` "able to make...", `ne-10` "knowledge of..." | Short task name; keep the stated object |

Four synthetic examples cover shared verbs, negation, identity with a licence, and requirement
strength. None of their tasks appear in the evaluation or smoke datasets.

The evaluation configuration hash changes with the prompt, so earlier Groq states cannot be mixed
with new results. The stored Gemini and Groq diagnostic states also hold the old prompt hash.

## Extraction v3 (FIX.2C.2, not yet tested live)

The middle column is a hypothesis from reading the v2 text. No live comparison has tested it, and
answers also varied between identical requests, so other causes are possible.

| Fault seen live | Possible cause in v2 (unconfirmed) | Change |
|---|---|---|
| "Nepali khana pakauna" returned as "khana pakauna" | `phrase` asked for the *shortest* copy | The whole task, with every word that narrows it |
| A narrower task given a general English name | Only "object, material or place" were named | Every narrowing word in the phrase is translated |
| "house wiring" returned as an occupation | No definition of a title | A title names a person, not work |
| Romanized Nepali labelled `ne` | Labels were never defined | Each label is defined by script and grammar |

The pipeline checks the same three points after any provider answers; see
[CONTEXTUAL_NLP_SAFETY.md](CONTEXTUAL_NLP_SAFETY.md). The previous text (`extraction-v2`) has hash
`91add08afaa7fe35876aed14fb4199e2b533ce46e952d70cb752d236e2c3226a`.

`backend/taxonomy/data/nlp_fidelity_v1.json` has 8 synthetic samples (2 English, 1 Nepali,
3 Romanized, 2 mixed) in the smoke dataset's format, at most 16 requests. It has not been run and
needs approval. The built-in scores compare exact text, so review the answers by hand.

## Smoke dataset

`backend/taxonomy/data/nlp_smoke_v1.json`: 10 synthetic samples (3 English, 2 Nepali, 3 Romanized,
2 mixed). `reference_extraction` is an ideal answer, not a prediction. The built-in exact-text
scores will understate quality, because "mowing lawns" does not equal "lawn mowing"; review the
answers by hand.

## Live smoke test (run 2026-12-21 with the original disambiguation text)

Completed with 15 requests. Do not run again without approval. At most 20 requests: two for each of 10 samples. Only synthetic
text is sent. Run from `backend/`:

```bash
EMBEDDINGS_ENABLED=True HF_HUB_OFFLINE=1 ../.venv/bin/python manage.py evaluate_nlp \
  --provider groq --live \
  --dataset taxonomy/data/nlp_smoke_v1.json \
  --request-budget 20 --run-request-budget 20 \
  --daily-request-limit 80 --requests-per-minute 6 --minimum-attempt-interval 10.1 \
  --state "$HOME/karmasheel-evaluation/groq-smoke-2k5f1-state.json" \
  --quota-state "$HOME/karmasheel-evaluation/groq-shared-quota.json" \
  --output "$HOME/karmasheel-evaluation/groq-smoke-2k5f1-report.json" \
  --verbose-progress
```

`EMBEDDINGS_ENABLED=True` applies to this process only. It also gives the first real disambiguation
choices over semantic candidates; remove it to test extraction alone. The command stops after a
provider failure and can be resumed with the same state file.

## Known limitation

Contextual validation labels "not sure" as negated rather than uncertain, because it matches "not".
The skill is blocked either way.

### Smoke test results

Correctness was judged by hand; the exact-text F1 was 0.50 because it penalizes different wording.

- 14 of 16 expected skills were correct, and none were invented.
- All 5 requirement labels on extracted job skills were correct.
- Negated, uncertain, learning-only, licence and vague claims produced no skill suggestions.

## Outstanding extraction limitations

Seen in the live tests. The prompt was deliberately not tuned against these samples.

- `sm-ne-01`: "मौरी पालन" (beekeeping) was translated as "poultry farming".
- `sm-rn-02`: "Baccha herne" (child care) was returned only as an occupation, so the required
  ability was missed.
- `dv-01`: "rats and mice" was generalized to "pest control in homes". Matching still found the
  right skill.

## Disambiguation v2

In the smoke test the original text accepted one of nine skill phrases. It missed "pack goods" and
"lift heavy weights", and "child caretaker" was marked equivalent to "au pair" (by the code, see version 3). It never defined the
relations. Version 2 defines each one as the candidate compared with the phrase (`narrower` means
the candidate is more specific), which matches the code and the user interface. It accepts synonyms
and translations, and rules out equivalence when a candidate adds something unstated.

`backend/taxonomy/data/nlp_disambiguation_v1.json` has six synthetic samples. `expected_decisions`
lists acceptable choices for manual review; the evaluator does not score them.

| Sample | Checks |
|---|---|
| `dv-01`, `dv-02` | Equivalent local skill with different wording |
| `dv-03` | Broader candidate, and narrower candidates |
| `dv-04` | Related skill that must not become equivalent |
| `dv-05` | No fitting local skill |
| `dv-06` | Occupation equivalence |

### Live verification (run 2026-12-21)

Completed with 12 requests. Do not run again without approval. At most 12 requests: two for each sample. From `backend/`:

```bash
EMBEDDINGS_ENABLED=True HF_HUB_OFFLINE=1 ../.venv/bin/python manage.py evaluate_nlp \
  --provider groq --live \
  --dataset taxonomy/data/nlp_disambiguation_v1.json \
  --request-budget 12 --run-request-budget 12 \
  --daily-request-limit 80 --requests-per-minute 6 --minimum-attempt-interval 10.1 \
  --state "$HOME/karmasheel-evaluation/groq-disambiguation-2k5f3-state.json" \
  --quota-state "$HOME/karmasheel-evaluation/groq-shared-quota.json" \
  --output "$HOME/karmasheel-evaluation/groq-disambiguation-2k5f3-report.json" \
  --verbose-progress
```

### Verification results

| Phrase | Expected | Actual | Verdict |
|---|---|---|---|
| Rats and mice | Rodent Control, equivalent | Same | Correct |
| Loose buttons | Button Fixing, equivalent | Same | Correct |
| Silk sari ironing | Ironing, broader | Ironing, equivalent | Wrong |
| Welding | Several accepted | "welding techniques", broader | Not on the accepted list, but not assignable |
| Selling house paint | Broader, related or none | "sell household goods", broader | Correct |
| Palm reading | "read palms", equivalent; or "fortune-telling techniques", broader or related | "fortune-telling techniques", equivalent | Wrong |
| Temple bell ringing | None | None | Correct |
| Darji | tailor, equivalent | Same | Correct |

- Both equivalent local skills were resolved through E5 retrieval, with no exact match.
- Three of the five equivalent selections were correct.
- **To fix later:** the two wrong equivalents were offered for user confirmation. The safeguard
  relies on the relation the provider returns, so it cannot catch a wrong "equivalent". User
  confirmation must stay mandatory.
- Nothing was assigned automatically. Both "broader" results were not assignable.

## Disambiguation v3 (not tested live)

Four wrong equivalents were seen in the live tests. Their causes differ:

| Phrase | Offered as equivalent | Cause |
|---|---|---|
| Silk sari ironing | Ironing | The check after the answer looked only for details that a candidate adds, not for those it leaves out |
| Palm reading | fortune-telling techniques | Same, and the model saw no definition. ESCO's text names palm reading as one example |
| Repair leaking taps | replace faucets | Same, and the model saw no definition |
| Child caretaker | au pair | Not the model: ESCO lists "child caretaker" as an alternative label of "au pair", and the code took any single exact label as equivalent |

**Guaranteed by code**, whatever the model answers (`taxonomy/equivalence.py`). An "equivalent"
skill becomes review-only if, unless it has the same name as the phrase:

- it leaves out a detail that `occupational_lexicon.py` recognizes, such as a material, cuisine or
  "leaking" (`broader` or `related`);
- its definition gives the phrase as one example (`broader`);
- ESCO classifies it as knowledge, not as a skill (`related`);
- both name an action, and the actions differ, such as repair and replace (`related`).

An occupation is equivalent only under its preferred label. These checks never raise a relation.

**Expected from the prompt, not measured:** version 3 tells the model to judge by the definition, to
answer `broader` when a detail is missing, and to separate repairing, replacing, installing and
removing. ESCO candidates now carry the first 140 characters of their definition or description,
within 1,400 characters per call. Local skills have none. The number of requests is unchanged. Only
a live run can show whether the model chooses better, or whether it now rejects right answers.

Limits:

- A detail or action outside the word lists is left to the model, such as "cotton" in "cotton shirt
  ironing". An unknown extra word is not taken as a detail, because "fit water pipes" is pipe fitting.
- Some right answers become review-only, such as a skill that ESCO classifies as knowledge, or an
  occupation known by an alternative label ("seamstress" for tailor).
- An exact ESCO skill label, including an alternative one, is accepted before the model is asked and
  is not covered. Fuzzy local matches and skill names found in the text are now checked (see
  `CONTEXTUAL_NLP_SAFETY.md`).
- The interface shows an occupation's name without its relation, so "au pair" is still displayed.
  Occupations cannot be added from there.

## Live cost and latency

| | Smoke test | Verification |
|---|---|---|
| Samples / requests | 10 / 15 | 6 / 12 |
| Tokens | 22,532 | 17,939 |
| Tokens per sample | about 2,250 | about 2,990 |
| Local processing with semantic retrieval | about 3 s | 2.6 to 3.5 s |
| Cold start (first semantic sample) | 35 s | 44 s |

- Provider time was about 1 s per request in the smoke test (maximum 1.8 s), and a median of 2.3 s
  per sample in the verification (maximum 3.7 s). Quota waiting is excluded; it totalled 226 s in
  the verification.
- At 6,000 tokens per minute, only two or three analyses fit in a minute.
- One extraction request in each run reported about twice the usual input tokens. The cause is
  unknown.
