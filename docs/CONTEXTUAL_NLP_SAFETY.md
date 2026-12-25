# Contextual NLP safety layer

The occupational assistant applies a provider-independent safety pass after
strict provider response validation and before local taxonomy or ESCO
resolution. It is a conservative clause-level gate, not comprehensive natural
language understanding.

Raw provider extraction remains available for audit. Additive response fields
expose the validated interpretation:

- `contextual_skills`: source evidence, assertion type, assignment eligibility,
  and any abstention reason.
- `occupation_evidence`: explicit self-report, inferred suggestion, vacancy
  target, negated/former occupation, aspiration, or unsupported occupation.
- `validated_experience`: literal evidence, claimed/required/preferred context,
  validated duration, and unverified status.
- `validated_qualifications`: literal evidence, requirement context, and
  unverified status. Licences detected in skill output are moved here for
  review and are not assigned as skills.

Negated, uncertain, learning-interest, excluded-requirement, licence, and
unsupported-specificity claims cannot produce positive local/ESCO skill
assignments. This is scoped per clause so a negated occupation does not remove
an independently positive skill.

Negation, licence scope and required/preferred markers use a narrower predicate
scope inside each clause (`predicate_scope`). A new scope starts after a Nepali
finite verb (`hoina`, `garchu`, `छ`), between two separately marked requirements,
after a finished requirement if an exclusion with its own English subject follows
("... is preferred, and cooking is not part of the job"), or at a restarted English
subject. It is created only when the following text has
its own predicate or requirement; otherwise the wider clause applies. A licence
blocks skills it may govern ("licence for ...", "electrical and plumbing
licence"), not independently stated ones. Uncertainty, learning, former-job and
aspiration checks always use the wider clause.

Multi-word negation is resolved once by `normalize_negation`, which feeds that
same scope logic: `neither ... nor`, paired `na ... na` / `न ... न`, and
`chahidaina` / `चाहिँदैन` spellings negate; "not only ... but also",
"matra hoina" and "not required but preferred" do not. Negated results carry an
additive `negation_type`: `ability` or `identity` (worker), `excluded`,
`not_mandatory`, `not_sought` or `unspecified` (job). None is assignable. Job
experience that is not required is reported as `experience_not_mandatory`.

Inability is recognized from "unable", "incapable", "inability", "lack the ability/skills", contractions with
any apostrophe or none, and the Nepali negative verb endings (`sakdina`,
`jandaina`, `chhaina`, `सक्दिन`, `पकाउँदिन`).

Known limitations that can still let a wrong suggestion through:

- Other wording of inability, such as "I struggle with" or `gahro`, is not recognized.
- `na ... na` split across sentences is not paired.
- A possible contradiction is missed if E5 returns no shared candidate, if the
  denied claim's exact name belongs only to a different skill of the same taxonomy, or if the
  provider leaves the denied claim out of its answer.
- `unresolved_qualifiers`, `review_reason` and `contradiction_check` are not shown
  in the interface yet, so a user does not see that a detail was left out or why a
  suggestion is review-only.

- "Carpet cleaning was preferred, and it is not needed now." still offers carpet
  cleaning, because "needed" reads as a new requirement.
- A detail that `occupational_lexicon.py` does not list, such as "cotton" in "cotton
  ironing", does not stop the text scan from offering Ironing.

Known conservative rejections, which leave a valid skill for manual review:

- A positive skill after a `na ... na` pair with no verb, punctuation or
  conjunction to separate it.
- A finished requirement before a Nepali exclusion or one with a pronoun, such as
  "Carpet cleaning is preferred, and it is not part of the job.", stays with it.
- "Wooden furniture making" for Furniture Making: the skill does not mention wood, so
  the text scan and fuzzy matching no longer settle it.
- "I repair taps at home. I do not repair taps at work.", if both entries use the
  same words.
- "cook", if the denied entry is the whole of "cook, but not Nepali food"; and
  "repair taps and pipes", if "pipes" is denied.
- "electrical wiring in a house" for house wiring and "leakage in pipes" for
  leaking pipe repair, which read like places; `बाइक` for motorcycle repair; and a
  specific taxonomy skill for a general phrase, such as tap repair without "leaking".
- A general skill whose specific form is denied, such as "I cook, but not Nepali
  food" or "I repair locks. I do not repair steel locks.", unless the denied form
  has its own exact name in the taxonomy.
- A claim whose own words exclude something, such as "all locks except steel locks",
  if the provider also returns the excluded part as denied.
- A phrase that is the exact name of several ESCO skills. The provider is asked to
  choose among at most five candidates. If it does not choose, no skill is suggested;
  if not all skills with that name fit in the list, its choice is review-only.
- Related but different skills, if one is denied and shares an E5 candidate with
  the other. In a sample of 90 skills this affected about 1% of pairs from
  different subcategories and 23% of pairs within one. The sample describes the
  current taxonomy; it does not validate the rule for real users.
- Without E5, every offer that a denied claim leaves open, related or not.

A suggestion's `requirement` is the validated one, because the job form uses it to
choose between required and preferred skills. The provider's own label stays in
`extracted_skills` and `contextual_skills`.

These fidelity checks run on every provider answer, using the word lists in
`occupational_lexicon.py`:

- **Qualifiers.** The provider's wording is never rewritten. A recognized
  qualifier stated beside the phrase but missing from its English name is reported
  as written in `unresolved_qualifiers`. It may be a specialization, location,
  recipient, condition or exclusion; a person decides. `restored_qualifiers` is
  always empty and is kept only for API compatibility.
- **Contradictions.** If the provider returns the same claim as positive and denied,
  the denial wins in either order (`contradictory_provider_claims`). Entries that
  rest on overlapping words are the same claim whatever they are called. If the
  positive phrase itself excludes the denied part ("all locks except steel locks"),
  the conflict is not proven and the claim is only reviewed. Entries on different
  words are the same claim only if they lead to the same skill and stand in one
  predicate or state no different detail. With such a detail ("I cook, but not
  Nepali food") the positive claim is not denied, only reviewed as described next. A
  final check repeats this once every pathway has resolved its skill (text scan,
  names, ESCO and E5), using approved equivalent local-ESCO mappings. Denied claims
  are never sent to a provider.
- **Possible contradictions.** Differently worded claims may mean the same skill
  ("I mend taps. I do not service faucets."). Only one thing settles that a denial
  means something else: its name belongs to exactly one skill in the taxonomy of
  the offered skill, and that is a different one. A name shared by several skills
  settles nothing, and neither does a stated material, cuisine or other detail:
  "at a steel factory" says nothing about the faucets.
  If both claims lead to the same skill, or the positive phrase contains the denied
  words ("everything except plumbing and weld frames"), the offer is always
  review-only (`possible_contradiction`). Otherwise both are looked up in the local E5 index:
  at most eight denied and eight positive claims per analysis, with no provider
  request. The offer is review-only if the offered skill is a candidate for the
  denied claim, or if both share an ESCO candidate. This is a sign of a conflict,
  not proof: the claim is not marked as denied. If E5 is off or unavailable, an
  index is missing or stale, or the limit is reached, the offer is also review-only
  (`contradiction_not_checked`). `contradiction_check` reports `not_needed`,
  `complete` or `incomplete`.
- **Exact names.** Names, aliases, preferred and alternative labels are compared
  after the same normalization, so "faucet-servicing" equals "faucet servicing". For
  ESCO, all skills of the latest release count, identified by concept URI, without a
  result limit. Alternative labels are read through their index. Preferred labels
  have no normalized column, so each server process reads them once and again after
  an import. Changing `EscoSkill.preferred_label` other than through `import_esco`
  needs a restart. An index in the database would need a migration that adds and
  fills a normalized column, and a change to `import_esco`; neither has been made.
- **Specialization.** Every recognized qualifier in a name needs affirmative
  evidence in the text; a lack of contradiction is not enough. Evidence is the word
  itself, a synonym, a translation or a spelling. Broader and narrower words,
  related equipment, parts and activities, and ambiguous words are not: a vehicle
  is not a car, and a glass panel is not a window. It must come from the same
  predicate and coordinated task and not be excluded. A location does not name what
  the work is done to ("paint windows at a house"), nor does the owner of another
  part ("house windows"). A cuisine must describe food, not a language or person. An unsupported provider
  name is `underspecified_concept`: not assignable and not used for retrieval. The
  same rule covers every target: skills found in the text, exact names and aliases,
  fuzzy matches, exact ESCO labels and retrieved candidates. An unsupported target
  is at most a review suggestion, even through a curated alias. A name that mentions a
  place only as a place ("rodent extermination in homes") claims no speciality; the
  text must state the same place.
- **Left-out details.** A skill name found in the text is not offered if a material,
  cuisine or "leaking" beside it is missing from the skill: "silk ironing" is not
  Ironing. A fuzzy match must pass the checks in `equivalence.py`. Otherwise either is
  only a candidate for the provider and, if chosen, checked again.
- **Titles.** An occupation that clearly names a task and no person ("house
  wiring") is reported as `unsupported_occupation` with reason
  `task_is_not_job_title`. It goes to manual review unless a skill covers it.
  Ambiguous wording keeps the provider's answer.
- **Language.** A label is corrected only when the script or grammar clearly
  contradicts it. A single English word is not a clause, and digits show no
  language. `provider_language` keeps the original.

These lists are small. Unlisted qualifiers are neither restored,
reported nor checked, an unlisted synonym sends a valid skill to manual review, and
other Indic languages in Devanagari cannot be told apart from Nepali.

Occupational suggestions are never verified identities and are never persisted
automatically. Negated, former, aspirational, and unsupported occupations are
kept as evidence but excluded from positive occupation suggestions. Job context
uses target-occupation semantics instead of worker identity semantics.

ESCO selections retain their bounded candidate allowlist. Only an
`equivalent` relationship can be offered for user confirmation. Broader,
narrower, and related concepts are review-only and remain unresolved.
`exact_requirement_eligible` is always false for ESCO-only suggestions; exact
job coverage continues to use confirmed local `SkillTag` IDs.

With semantic retrieval enabled, local skills join that allowlist under the same
rule: non-equivalent local choices appear only in `local_skill_review_suggestions`.

All qualifications and experience are self-reported or job-requested and
unverified. The layer does not create skills, aliases, mappings, occupations,
or credentials. User confirmation and manual fallback remain mandatory.

## Performance

Finding where a predicate begins and ends once searched the whole text again at every
conjunction. Requirement words are now located once per pass, and negation is searched
only where it matters. The rules and results are unchanged, and no input text is cached.

Median time of a whole analysis, measured offline on 2026-12-24 on one development
machine, with a mocked provider and E5 off:

| Input | Before | After |
|---|---|---|
| "a ra a ra ...", 1 claim | 16.6 s | 0.41 s |
| "a ra a ra ...", 3 claims | 108.1 s (one run) | 0.96 s |
| Comma list | 6.3 s | 0.28 s |
| "and" list ending in "required" | 8.3 s | 0.34 s |
| "must not do ..." list ending in "preferred" | 3.9 s | 0.39 s |
| List after a `na ... na` pair | 22.8 s | 0.57 s |
| One sentence, 1 claim | 19 ms | 18 ms |
| Short text, 5 claims | 140 ms | 127 ms |
| 1,200-character paragraph, 5 claims | 284 ms | 250 ms |

The first six inputs have about 5,000 characters, the longest accepted text. Differences
for the last three are within the variation between runs.

Remaining limitations:

- Time still grows with the number of claims. The maximum of 30 was not measured.
- Text packed with requirement words or repeated "I/we" still uses the older scanning,
  and was not measured.
- `_affirmed` still copies text for each mention. It was not a bottleneck in the profile.
