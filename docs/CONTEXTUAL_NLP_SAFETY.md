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
or at a restarted English subject. It is created only when the following text has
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

Known limitations: other wording of inability, such as "I struggle with" or
`gahro`, is not recognized; `na ... na` split across sentences is not paired;
and a positive skill after a pair with no verb, punctuation or conjunction to
separate it stays suppressed.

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
- **Contradictions.** If the provider returns the same claim as positive and
  denied, the denial wins in either order (`contradictory_provider_claims`).
  Entries that rest on overlapping words are the same claim whatever they are
  called, unless the text itself excludes the denied part ("all locks except steel
  locks"). Entries on different words are the same claim only if they lead to the
  same skill and are not separate. They are separate when they stand in different
  predicates and the denied one states a detail the other lacks ("I cook, but not
  Nepali food"). A final check repeats this once every pathway has resolved its
  skill (text scan, names, ESCO and E5), using approved equivalent local-ESCO
  mappings. Denied claims are looked up in the database only, never sent to a
  provider.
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
  is at most a review suggestion, even through a curated alias.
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
