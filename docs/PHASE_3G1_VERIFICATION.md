# Phase 3G.1: verification of the whole application

2026-12-27, branch `feature/road-routing`. Made-up data only, no live provider requests, nothing deployed.

**Tested code:** `da4badd` (accepted baseline `d047c8a` plus the start page wording). The commit with this document adds one missing mock in
a frontend test (below) and changes no application code.

**Environment:** worktree `karmasheel-routing`; temporary PostgreSQL databases (`karmasheel_3g1*`, removed afterwards) and SQLite in memory;
trial with the production build of the frontend, the real backend, headless Chrome, a fake Geoapify and a scripted text provider.
The E5 model was the local copy, with a copy of the INT.4 indexes. The primary database was only read once: a count of Nepali names and of
routing tables. The machine was also busy with other programs, which matters for the timing failures below.

**Flags:** both are off by default. The standard suites ran with `ROAD_MATCHING_ENABLED=False`.

## Backend

| Run | Executions | Passed | Skipped | Failed |
|---|---|---|---|---|
| PostgreSQL, 3 parts | 1,704 | 1,696 | 7 | 1, passes when repeated |
| SQLite, 2 parts | 1,694 | 1,643 | 51 | 0 |

- **Skipped:** the 7 on PostgreSQL are 6 tests of the evaluation tool, which need SQLite, and 1 for CI only. That one was run separately and passes.
  So every test passed on at least one database.
- **1,708 or 1,690 tests:** there are **1,690** different tests in 53 modules. Some modules import test classes of others, and Django runs those
  again when the modules are started separately. One module at a time gives 1,708 (the number of 3E.5), three parts 1,704, two parts 1,694.
- **Areas inside both suites:** road contract 368 tests, ESCO and taxonomy 248, Groq and text analysis 275, E5 86.
- System checks pass with the flag off and on, for both databases. No migration is missing. `check --deploy` gives two
  warnings about HSTS, none of them an error.

### The failed concurrency test

`test_seeding_the_marketplace_again_and_routing_do_not_block_each_other` got `reservation_lost` instead of `ok`. There was no deadlock.
The test lets routing wait for a whole seeding command, by raising the lock timeout from 3 to 60 seconds. But a reservation is valid for only 40
seconds, and the test needs about 41 seconds in all even alone. Three parts of the suite ran at the same time.

| Repeated | Result |
|---|---|
| Alone, unchanged | passes |
| Validity forced to 0.2 s | the same failure |
| Validity set to 40 s | passes |

After its validity ends, a reservation must be refused and nothing sent. That is what happened. With the real lock timeout of 3 seconds this
wait cannot occur. The test stays sensitive to a slow machine.

### With road matching on

The general modules (597 tests) with `True` give **exactly the 20 known failures** of `ROAD_MATCHING_INTEGRATION.md`, section 13, no more and no
fewer. They expect the earlier format. The 21 of the independent review of 3E.5 are still not reconciled, because that list is not here.

## Frontend

| Run | Passed | Failed | Expected failures |
|---|---|---|---|
| First full run | 1,694 | 2 (`JobForm`) | 2 |
| Second full run | 1,695 | 1 (`taxonomyLabelsAsText`) | 2 |

All 1,698 tests; type check, production build, lint (2 known warnings) and message parity pass. **No full run was free of failures**; each
failing test passed in the other run. The second run also shared the machine with parts of the trial.

- **`JobForm`: no regression.** Neither the form nor its tests were changed since `bd88f48`. One test ran into its limit of 15 seconds, and the next
  failed after it. Alone, alternating between old and new code, all 31 passed each time, and the slow test needed:

  | | First | Second |
  |---|---|---|
  | `c901850` (before 3F) | 10.9 s | 12.0 s |
  | `da4badd` | 11.0 s | 11.8 s |

  That is close to the limit, so it can happen again on a busy machine.
- **`taxonomyLabelsAsText`: a missing mock, corrected.** It came back, so it was investigated. The explanation given in 3F was wrong: the request does not come
  from the job form of an earlier test, but from the worker profile in the same test. The profile rightly asks for skill suggestions 350 ms after a
  skill is typed. If saving took longer, the request went out and the test had no answer for it. With a wait of 600 ms, 4 tests fail on `c901850` and on
  `da4badd`; with the mock all 23 pass. No assertion was changed. After this, only this file was run again, not the full suite.

## Workflows in the browser

38 checks at 360 px and the same 38 at 1280 px, with the features on: all pass, no page is too wide, no page errors. The rows with a star were
checked in addition, at 360 px.

| Area | Checked | On | Off |
|---|---|---|---|
| Start page | Example by road, both languages | yes | yes |
| Worker | Login, way of travelling, consent and its withdrawal | yes | pages load |
| Worker | Recommendations and advice | by road, known and unknown apart | in a straight line, never "by road" |
| Worker | Apply, confirm the commute, withdraw it | yes | not repeated |
| Worker * | Public transport: no distance and never 0 km | yes | - |
| Employer | Login, edit a job, shortlist | yes | not repeated |
| Employer | Recommendations, candidates, applications without km | yes, with "confirmed" | yes |
| Browsing | Ordinary list, no road request and no token | yes | yes |
| Browsing | From home, and from another place | yes, place not in the URL | refused, same unfiltered jobs |
| Browsing | No route, only some checked, provider down | yes | - |
| Browsing | Daily limit used up (seen by chance) | yes | - |
| Browsing | Closing a search that is running | late answer ignored | - |
| Language | Switching sends no request | yes | - |
| Skills * | Typed "ghar wiring" confirmed as House Wiring | yes | - |
| Skills * | Suggestions from a description; nothing saved before confirmation; a denied skill not offered | yes | - |
| CV * | Preview and PDF in English and Nepali | yes | page loads |

Early runs of the trial had failures from the trial script itself: too narrow distances between test places, wrong button texts, and a browser
that was still signed in. They were corrected and the runs repeated; only the last complete runs are counted. Creating a new job was not
done in the browser (editing was); the automatic tests cover it.

## ESCO, Groq and E5

- **Code:** nothing in `backend/taxonomy` differs from `bd88f48`.
- **Identifiers:** a copy of the taxonomy at the older state `taxonomy/0006` was migrated to the newest state and seeded. IDs and names stayed the same:
  15 categories, 61 subcategories, 376 skills, 536 aliases, 13,939 ESCO skills, 3,039 occupations, 126,051 relations and 19 skill mappings.
- **Groq:** the format is covered by the offline tests, and the scripted provider went through the real analysis. **Groq itself was not called.**
- **E5:** the existing skill indexes were accepted without a rebuild. For 8 phrases, the expected skill was first for 7 and fifth for one (momo). The
  36 stored queries found the right skill in the first 3 every time in normalized English, and in 89 % as typed.

## Nepali names need their own step

`migrate` and `seed_taxonomy` do not load Nepali names. Without `python manage.py load_taxonomy_translations`, pages and Nepali CVs show English skill names. This
happened in the trial until it was run; then 452 of 452 names were there, with the same IDs and valid indexes. The primary database already has
all 376 skill names. **A new or restored database needs the step** (`DEPLOYMENT.md`). The 779 draft aliases are something else and stay unloaded.

## Defects

No defect was found in the application. Two weaknesses remain in the tests: the concurrency test and the slow `JobForm` test depend on the
speed of the machine.

## Still required

**3G.2, preparation**
- Tool for reconciling or suppressing restored deleted accounts and removed locations, with a rehearsal and an operational check. Until then,
  affected functions stay closed after a restore.
- Proxy count, backend routing key, cache secret, daily `prune_routes`.
- Comparison of the Geoapify bill with our count.
- By people: review of all Nepali drafts (first the notices for consent, search and confirmation), wording of the attribution.

**3G.3, rollout on the primary localhost**
- Backup and test restore, migrations (the primary has no routing tables yet), backend and frontend together with both flags off, then the steps in
  `ROAD_ROUTING_ROLLOUT.md`.
- Real answers of Geoapify and Groq in the integrated application. Everything here used replacements.
