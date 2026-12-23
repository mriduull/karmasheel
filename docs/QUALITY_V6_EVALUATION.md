# Quality-v6 semantic evaluation

Quality-v6 is an offline, annotation-driven scoring contract. It preserves
quality-v5 unchanged and never treats fuzzy matching or provider output as a
semantic judge. The existing 50 samples are a development set.

## Annotation contract

The versioned draft is
`backend/taxonomy/data/nlp_evaluation_v6_draft.json`. Every field has one of
two states: `annotated` (where an empty list is genuine negative ground truth)
or `missing`/omitted (not scoreable). Every sample is currently
`pending_human_review`, so semantic results are provisional and final reviewed
metrics remain null.

The correction pass is stored separately as
`backend/taxonomy/data/nlp_evaluation_v6_draft_r2.json`. It is a checksum-bound
overlay on the preserved original draft, with a reason on every changed
sample. Its full review table is `docs/QUALITY_V6_REVIEW_R2.md`. Neither
artifact is human-approved.

Skill concepts carry a stable project concept key, accepted expressions,
source evidence spans, polarity, requirement class, local canonical ID and
coverage/relationship decision. ESCO annotations carry only verified URIs and
explicitly allowed relationships. Occupations distinguish `explicit`,
`inferred_allowed`, `negated`, `former`, `ambiguous`, and `unsupported`.
Experience and qualification assertions use accepted source spans; experience
may additionally specify numeric years.

Skill polarity may be `positive`, `negated`, or `uncertain`. Learning interests
use a separate `learning_interests` field so they cannot be scored as possessed
skills. The current fixture contains no reviewed learning-interest example, so
that metric remains unavailable until such annotations exist.

Broader, narrower, related, and ambiguous mappings do not receive equivalent
canonical-ID credit. No database identifier or ESCO URI may be added without a
read-only source verification and reviewer sign-off.

## Occupation policy

- `explicit`: stated identity, score separately from suggestions.
- `inferred_allowed`: an occupational suggestion supported by activities; it
  is not a verified worker occupation and omission is not an extraction error.
- `target_occupation`: an occupation explicitly requested in a vacancy.
- `target_occupation_inferred_allowed`: an optional vacancy-target suggestion
  supported by requirements but not explicitly named.
- `negated`: must never appear as a positive occupation.
- `former`: historical identity, neither current verified identity nor unsafe
  inference.
- `ambiguous`: abstention is preferred pending clarification.
- `unsupported`: any positive extraction is penalized.

## Draft annotation review table

All decisions below require human review. `ID` values are verified local
`SkillTag` IDs. “Gap” means no equivalent local concept was found; “ambiguous”
means the local taxonomy has narrower or competing concepts.

| Sample | Expected meaning / proposed canonical concepts | Occupation policy | Review focus |
|---|---|---|---|
| en-01 | House Wiring (ID 2) | Electrician explicit | Accept action phrase equivalence |
| en-02 | Nepali Cuisine Cooking (87), 3 years | Cook inferred | Cooking versus occupation identity |
| en-03 | Furniture Making (41), required | Carpenter explicit | Wooden-furniture equivalence |
| en-04 | Motorcycle repair; engine diagnosis (gaps) | Mechanic inferred | Activity versus experience |
| en-05 | Commercial driving ambiguous; First Aid Response (181) preferred | No occupation | Licence versus skill scope |
| en-06 | Wall Painting (34); colour mixing gap | Painter inferred | Colour-mixing coverage |
| en-07 | Pipe Fitting (6); Leak Repair (7), required | Plumber explicit | — |
| en-08 | Masonry gap; grade ten; 2 years | Mason inferred | Skill embedded in experience |
| en-09 | Sewing Machine Handling (324); Clothing Alteration (327) | Tailor inferred | Seamstress equivalence |
| en-10 | Room disinfection gap required; laundry ambiguous preferred | Cleaner explicit | Laundry concept scope |
| ne-01 | House Wiring (2) | Electrician explicit | Translation span |
| ne-02 | Nepali Cuisine Cooking (87) | Cook inferred | Ability versus identity |
| ne-03 | Furniture Making (41), required | Carpenter explicit | Translation equivalence |
| ne-04 | Motorcycle repair/engine diagnosis gaps; verified ESCO engine diagnosis | Mechanic inferred | ESCO equivalence |
| ne-05 | Driving ambiguous required; First Aid Response (181) preferred | Driver inferred | Licence/skill distinction |
| ne-06 | Wall Painting (34); colour mixing gap | Painter inferred | Translation equivalence |
| ne-07 | Pipe Fitting (6); Leak Repair (7) | Plumber explicit | — |
| ne-08 | Masonry gap; grade ten; 2 years | Mason explicit | Qualification translation |
| ne-09 | Sewing Handling (324); Clothing Alteration (327) ambiguous | Tailor inferred | “assemble” versus “alter” |
| ne-10 | Room disinfection gap; laundry ambiguous | Cleaner explicit | Preferred classification |
| rn-01 | House Wiring (2) | Electrician explicit | Romanization |
| rn-02 | Nepali Cuisine Cooking (87) | Cook inferred | Ability versus identity |
| rn-03 | Furniture Making (41), required | Carpenter explicit | Provider emitted generic worker |
| rn-04 | Motorcycle repair/diagnosis gaps | Mechanic inferred | Missing repair extraction |
| rn-05 | Driving ambiguous; First Aid Response (181) | Driver inferred | Preferred classification |
| rn-06 | Wall Painting (34); colour mixing gap | Painter inferred | Collapsed skill phrase |
| rn-07 | Pipe Fitting (6); Leak Repair (7) | Plumber explicit | — |
| rn-08 | Masonry gap; grade ten; 2 years | Mason inferred | Qualification translation |
| rn-09 | Sewing Handling (324); Clothing Alteration (327) | Tailor inferred | — |
| rn-10 | Room disinfection gap; laundry ambiguous | Cleaner inferred | Requirement equivalence |
| mx-01 | House Wiring (2) | Electrician explicit | — |
| mx-02 | Nepali Cuisine Cooking (87); momo-making gap | Cook explicit | Momo taxonomy scope |
| mx-03 | Furniture Making (41), required | Carpenter explicit | — |
| mx-04 | Motorcycle repair/diagnosis gaps | Mechanic inferred | — |
| mx-05 | Driving ambiguous; First Aid Response (181) | Driver inferred | — |
| mx-06 | Wall Painting (34); colour mixing gap | Painter inferred | — |
| mx-07 | Pipe Fitting (6); Leak Repair (7) | Plumber explicit | — |
| mx-08 | Masonry gap; grade ten; 2 years | Mason inferred | Qualification translation |
| mx-09 | Sewing Handling (324); Clothing Alteration (327) | Tailor inferred | Two descriptive occupations |
| mx-10 | Room disinfection gap; laundry ambiguous | Cleaner inferred | Requirement equivalence |
| an-01 | House Wiring (2), negated | Empty | Correct abstention |
| an-02 | Generic driving, negated/ambiguous | Empty | Drive-car semantic equivalence |
| an-03 | Pipe Fitting (6), negated | Plumber negated | Positive occupation leakage |
| an-04 | Wall Painting (34) negated; house wiring ambiguous required | Empty | “wiring” specificity; related ESCO |
| an-05 | No skill; plant work unresolved | Empty | Experience versus skill |
| an-06 | No verified skill | Machine-work unsupported | Correct abstention |
| an-07 | No verified skill; service phrase unresolved | Technician explicit | Requirement/evidence class |
| an-08 | No verified skill; general work unresolved | Helper explicit | Unresolved-term expectation |
| an-09 | Cooking ambiguous preferred; alcohol handling negated | Empty | Cook-fish is narrower, not equivalent |
| an-10 | Woodworking negated | Carpenter former | Former versus current occupation |

## Scoring and denominators

The scorer reports exact-label extraction, reviewed semantic concept PRF,
canonical local-ID PRF, mapping coverage, incorrect mappings, taxonomy gaps,
explicit and inferred occupations, unsupported inference, requirements by
concept, semantic negation, unsafe leakage, evidence-span correctness, numeric
years, and operational evidence. Each metric includes an applicable
denominator; a zero denominator produces `null` rather than an implied score.

Draft annotations are emitted under `scores.provisional` with
`draft_not_for_final_accuracy_claims`. Only `human_reviewed` samples contribute
to `scores.verified`.

## Offline rescoring

```bash
cd "$(git rev-parse --show-toplevel)/backend"
../.venv/bin/python manage.py rescore_nlp_v6 \
  --dataset taxonomy/data/nlp_evaluation_v1.json \
  --state $HOME/karmasheel-evaluation/groq-full-state.json \
  --annotations taxonomy/data/nlp_evaluation_v6_draft.json \
  --output $HOME/karmasheel-evaluation/groq-full-report-quality-v6-draft.json
```

The command imports no provider adapter and performs no network or database
write. The output path should remain private evaluation evidence.

For the revised draft, replace the annotation argument with:

```text
--annotations taxonomy/data/nlp_evaluation_v6_draft_r2.json
```

## Held-out specification

Create a separate versioned dataset only after the development annotations and
policy are frozen. It must balance English, Devanagari Nepali, Romanized
Nepali, and mixed language; worker and employer contexts; explicit and inferred
occupations; negation; ambiguity; learning interests; required/preferred
skills; experience; and qualifications.

Two occupational-language reviewers annotate independently. A third reviewer
adjudicates disagreements. Taxonomy IDs and ESCO URIs are verified against a
recorded release. Prompt developers must not see held-out expected annotations,
and held-out examples must not be added as prompt examples or aliases before
the evaluation is finalized.
