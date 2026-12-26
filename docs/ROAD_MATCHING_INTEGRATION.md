# Road distances in matching: the contract

**Status: approved on 2026-12-27 with the amendments of section 11.** It fixes how
the routing of `GEOAPIFY_ROUTING.md` enters recommendations, mutual fit, browsing and
advice. Section 8 says which phase builds what.

Terms: `r` road distance in km, `p` the worker's preferred travel radius in km, `s`
`snapped_metres`, `K` the number of results asked for.

## 1. What exists today, and what conflicts

All distances in matching are straight lines (`jobs/services.haversine_distance_km`).
`commute_service` is used by nothing.

The **27.5 commute points** are two parts of `final_score`:

| Part | Weight | Formula today |
|---|---|---|
| Distance `D` | 0.20, up to 20 points | `100 x max(0, 1 - d/20)` |
| Radius `R`, half of the availability score | 0.15 / 2, up to 7.5 points | 100 inside `p`, then linearly to 0 at `2p` |

The other 72.5 points do not depend on places: skill `S` 40, experience `E` 15, wage `W`
(the other half of availability) 7.5, reliability `L` 10.

| # | Finding | Where |
|---|---|---|
| 1 | An unknown distance silently counts as 50 of 100, so 13.75 points, and is ranked among real ones | `calculate_final_match_score`, `calculate_availability_preference_score`, `calculate_worker_side_suitability` |
| 2 | Jobs beyond `p` are removed before scoring. So `R` is always 100, or 50 without `p`, in every recommendation, and `match_outside_travel_radius` can hardly appear | `filter_active_jobs`, `filter_candidate_workers_for_job` |
| 3 | Jobs of employers who are no longer verified, or whose account is inactive, are still browsed, recommended and open to applications. Creating a job needs verification, editing it does not. `employer_commutes` checks it; `show_job_recommendations` only warns | `filter_active_jobs`, `ApplicationCreateSerializer`, `JobPostDetailView` |
| 4 | `worker_commutes` checks that the job is active, but not its employer | `commute_service._basis` |
| 5 | Workers with inactive accounts are still candidates | `filter_candidate_workers_for_job` |
| 6 | An employer gets recommendations for a closed job, for which routing would answer `not_allowed` | `JobWorkerRecommendationsView` |
| 7 | Employers receive `distance_km`, `distance_score`, `availability_preference_score`, `travel_radius_compatibility_score`, `worker_side_suitability`, `reciprocal_preference_score`, `final_score` and the reason `match_distance`. Each can be turned back into a distance | `recommendations/serializers.py` |
| 8 | Employers can filter by any `max_distance_km` and move their jobs freely: membership alone locates a home | `JobCandidatesView`, `JobPostSerializer` |
| 9 | Employers see `p`, which turns "inside the radius" into a circle | both worker serializers |
| 10 | Workers score every job before the list is cut to `K`. By road, that would spend the budget at once | `WorkerJobRecommendationsView`, `find_near_miss_jobs` |
| 11 | Both endpoints return a bare list, with no place to say that it is incomplete | `recommendations/views.py` |
| 12 | Browsing takes coordinates in the URL, which servers log, and lets a signed-in worker enter any origin | `ActiveJobBrowseView` |

E5 and Groq are not used in the ranking. This contract does not change that.

## 2. Scoring

```
N = 0.40 S + 0.15 E + 0.075 W + 0.10 L            0 to 72.5, no places
D = 100 x max(0, 1 - r / 20)
R = 100 if r <= p,  100 x max(0, 2 - r / p) if r > p,  50 if p is not set
C = 0.20 D + 0.075 R                              0 to 27.5
final_score = N + C                               only for a verified commute
score_without_commute = N / 0.725                 0 to 100, for every pair
```

- The weights and the 20 km stay as they are, provisionally until BGE. Only `d` becomes
  `r`. **All scores will fall:** in the live evaluation, roads were 1.13 to 1.97 times as
  long as the straight line. The 20 km were chosen for straight lines.
- `p` means road kilometres from now on. `p = 0` keeps its meaning (only `r = 0`).
- **An unknown commute has no `final_score`** (`null`). It gets `score_without_commute`
  and `score_range = [N, N + 27.5]`. The first may be higher than a verified
  `final_score`, so the two are never sorted or compared together.
- Duration is shown as "about, without traffic". It is never scored or filtered. Driving
  and motorcycle times were probably too short in the live evaluation, and equal.
- **Mutual fit** for workers keeps its formula, with `D` and `R` from the road. Without a
  verified commute, the worker side is the mean of `W` and the employer's reliability,
  marked `without_commute`. For employers it is always that one (section 5).

### Confidence

| `s` | Commute | Shown |
|---|---|---|
| 0 to 100 m | verified, `confidence: normal` | distance |
| above 100 to 250 m | verified, `confidence: reduced`, same score | "about", with a note |
| above 250 m | not verified: `imprecise` | no distance |
| missing | not verified: `snap_unknown` | no distance |

These limits are provisional. A missing `s` is never read as 0. All 22 pairs of the live
evaluation had one, so this should be rare. `s` is the larger of both ends, measured from
the rounded points. If `r` is within 0.66 km of `p` (section 4), the result says
`radius: borderline`, but `r` decides.

### Examples

`S=85, E=100, W=90, L=80`, so `N = 34 + 15 + 6.75 + 8 = 63.75`.

| Case | D | R | C | Result |
|---|---|---|---|---|
| `r=6, p=10` | 70 | 100 | 21.5 | `final_score` 85.25 |
| `r=6`, no `p` | 70 | 50 | 17.75 | 81.5 |
| `r=12, p=10` | 40 | 80 | 14 | outside the radius: not recommended (77.75 if scored directly) |
| no consent | - | - | - | `final_score` null, `score_without_commute` 87.93, range 63.75 to 91.25 |

Measured: Central Zoo to Changu Narayan is 12.47 km straight and 21.45 km by road. With
`p=15`, the job is recommended today with 78.78. By road it is outside the radius.

## 3. Eligibility and unknown routes

**Before anything is sent** (all in the database):

| Worker to job | Job to worker |
|---|---|
| Worker available, own profile | Requesting employer owns the job, is active and verified |
| Job active, deadline not passed, not applied to | Job active |
| Same subcategory as a skill, if there are any | Worker available, with a skill in the subcategory |
| **New:** employer active and verified | **New:** worker's account active |

The new rule for jobs also applies to browsing, the public page of a job, applying and
advice. Owners still see their own jobs. Existing applications
stay as they are and stay visible to both sides; only new ones are refused. In
`commute_service`, the same rule joins the checked basis of the worker side, with the
employer's rows locked in the existing order.

**After a lookup.** "Verified" and "not verified" are two separate lists.

| State | From | List | Text says |
|---|---|---|---|
| `verified` | `ok`, `s <= 250` | verified, if `r <= p` or no `p` | distance |
| outside the radius | `ok`, `s <= 250`, `r > p` | none | - |
| `no_route` | `no_route` | not verified | the map has no route for this way of travelling |
| `imprecise`, `snap_unknown` | `ok`, `s` too large or missing | not verified | the place is too far from a mapped road |
| `no_consent` | the same | not verified | how to allow routing |
| `no_location` | the same | not verified | how to add a location |
| `mode_unspecified`, `mode_unsupported` | the same | not verified | choose a way; public transport cannot be calculated |
| `budget_exhausted` | the same, and `quota_exceeded` | not verified | today's limit is used up |
| `temporarily_unavailable` | all other failures of `RouteStatus`, and `changed` | not verified | try again later |
| `too_far` | not looked up: `box` above 70 km, or refused by Geoapify (section 4) | not verified | too far to be calculated |
| `not_checked` | not looked up, ranking `limited` | not verified | not calculated yet |

`no_route` is an answer, but the map may be incomplete, so it neither becomes 0 points
nor removes a job. Nobody loses eligibility because of an unknown commute.

A job with `low > p` (section 4) is left out in every case, also without consent: no road
to it can be inside the radius. This is calculated here and sends nothing.

If all commutes are unknown for one reason (routing off, no consent, no location, no
mode), nothing is looked up. The second list then has all other jobs, by
`score_without_commute`, and is complete. So matching works without Geoapify.

## 4. Which pairs are looked up

### A lower bound for the road

A road is never shorter than the straight line between its ends. Those ends differ from
the real places by rounding and snapping. The largest rounding errors are 79 m (at the
equator; 75 m in Nepal) on the 0.001 degree grid and 747 m in Nepal on the 0.01 degree grid. Accepted ends are at most
250 m from the rounded point.

```
box = max( 111.19 x |difference of latitude|,
           111.19 x cos(larger latitude) x |2 sin(difference of longitude / 2)| )   in km
           (the sine is that of the angle, and its result is turned back into degrees)
low = max(0, 0.99 x box - margin)

margin, worker side   = 0.079 + 0.079 + 0.25 + 0.25 = 0.66 km
margin, employer side = 0.747 + 0.075 + 0.25 + 0.25 = 1.33 km
```

`box` is at most the straight line everywhere, also across 180 degrees of longitude and near
the poles, and 0.99 covers the shape of the earth. Therefore
**every verified commute has `r >= low`.** A pair with `low > p` is outside the radius, or
its route would be `imprecise`. In both cases it cannot be in the verified list. `low` is
only for skipping and ordering: it is never shown, scored or called a distance. (Checked with
120,000 random pairs in Nepal on the WGS84 ellipsoid, and since the review by tests with pairs
from everywhere.) The box
is also what the database query uses, so no straight-line distance is calculated.

### Ranking

`D` and `R` never grow with `r`, so `upper = N + C(low) + 0.02` is at least the final score
(0.02 for rounding). For the worker side:

1. Read the worker and all eligible jobs again, at one moment. Take the jobs with `low <= p`.
   Read **all** their stored commutes, with the usual checks, and score them.
2. Sort the others by `upper`, then ID. Look up the next 25 in one matrix, 1 x 25.
3. **Stop, complete:** `K` verified results exist, and the `K`th `final_score` is above the
   next `upper`. Or no job is left.
4. **Stop, incomplete:** after 2 requests, or at the first result that is not an answer.
   Never retry within the request. The remaining jobs go to the second list, with the
   state `not_checked` or that of the failure.

5. **Check everything once more,** also skipped jobs. If the worker, a job, its employer's
   profile, skills or an application has changed, start again at 1, at most twice. Before
   a request is sent and before a result is accepted, the same is compared under locks.
   This includes the subcategories of the skills. If the third attempt also finds a change,
   the result is `interrupted`, and every changed job counts in `not_checked`, also one that
   was closed and is no longer listed.

The 2 requests are for all attempts together. Every request that was given to the network
counts, also if it failed, if it is not certain that it arrived, or if its result could not be
used. The cache and a refusal before sending do not count; such a refusal starts a new attempt. After a failure nothing more is
sent, also not in a new attempt. Pairs with `box > 70` are never looked up: they can be 100 km apart, the
limit of Geoapify for walking, and one such pair makes it refuse the whole matrix. Near the
poles `box` can be small for a long straight line, so each pair is also compared with the limits
of the adapter (`geoapify_matrix.is_admitted`), without a change to `low` or `upper`.

Example: `K=2`, verified scores 85.25 and 81.5. The next job has `N=60`, no `p`, and is 18 km
away by `box`: `low = 17.17`, `upper = 60 + 2.83 + 3.75 + 0.02 = 66.60`. It and all
after it stay below 81.5, so the first two are certain.

| `ranking` | Meaning |
|---|---|
| `complete` | The verified list is exactly the best `K` of all eligible jobs, as far as commutes can be verified |
| `limited` | We stopped at our own limit. The results are right, but better ones may exist |
| `interrupted` | A lookup failed or the budget ended. As above |
| `without_commute` | No commute was looked up. Complete by `score_without_commute` |

The response also has `not_checked`, the number of jobs whose `upper` could still change
the list. Only `complete` may be shown as "best". It refers to the data at that moment, and
to the rounded places. The second list never claims to be complete, except with `without_commute`.

**Cost:** a cold matrix of 25 reserves 50 credits and then counts about 25. The 2000 daily
credits are therefore enough for only about 40 to 80 cold matrices. A lookup took 734 ms
in the median, so two take about 1.5 s. Measurements are kept for 7 days.

## 5. What an employer may learn

**Rule: everything an employer receives is a function of data without places and of one
yes-or-no label for each worker, which is information only.** Rounding and bands are not enough: moving a job until
a band changes finds the edge, and three edges find the home.

### The label is off: a conflict in this design

`EMPLOYER_COMMUTE_LABELS` in `config/settings.py` is `False` and not an environment variable.
Everybody is then `not_confirmed`, and nothing is sent for an employer. The reason, found in the
review of 3E.3: **what an employer sees of one worker must not depend on private data of
another one, and labels that are looked up during the request cannot guarantee that.**

A worker who has agreed causes a real lookup, and one who has not must not cause any. Lookups
share things that can run out or fail together, and so decide about the others:

- the daily credits, also those that this worker uses for their own recommendations;
- requests in a second and at a time (2 and 2): with three ways of travelling in a list,
  the third matrix is refused;
- one matrix for all workers with the same way: if one of them changes something at the last
  moment, or the provider refuses it, nobody in it gets an answer;
- stored routes, which workers in the same cell share.

Fixing the 25 workers (below) removes only the most visible case. Requests or credits for
nothing, to hide the difference, are ruled out. `test_why_the_label_is_off` shows it. Ways out,
to be decided:

1. **No label for employers.** Nothing remains to be inferred. The code, the table and the
   sentence in the notice would go.
2. **Labels prepared outside the request,** for a fixed number of workers at fixed times, one
   request for each worker, with credits, request rates and stored routes of their own
   that workers never use. This changes the approved limits, needs a scheduled job, and
   failures of the provider itself remain shared.

The rest of this section describes the label as it is built and tested.

### The label

`commute` is `workable` or `not_confirmed`, and nothing else.

- `workable`: verified for the home rounded to 0.01 degrees, `p` is not set or at least
  5, and `r <= p` (or 20 without `p`).
- `not_confirmed`: everything else. Too far, a radius below 5 km, no consent, withdrawn,
  no location, no mode, transit, no route, imprecise, budget, failure and not looked up
  are **not told apart**.
- **One label for each employer and worker, for the first job place it was asked for**
  (shown for jobs in its 0.01 degree cell, calculated only for exactly that place). The place
  is stored before anything is sent, so a failure or a second request at the same time does
  not free it. All other places of this employer get `not_confirmed` for this
  worker. Moving or adding jobs gives no second answer.
- Only the first 25 workers of a list are ever looked up. The place is stored for all of
  them, whether anything can be looked up or not, so that neither depends on private data.
- In the transaction that allows a request, the job must still be at the stored place.
  Otherwise nothing is sent.
- The label is calculated again only if the worker changes their home, way, radius or
  permission. The place stays the same, also after a withdrawal and a new agreement.

`workable` then says no more than "within an unknown radius of at least 5 road kilometres
of one place". With roads 1.4 times as long as the straight line, that is some 40 km2.

### Responses

| Now | In employer responses |
|---|---|
| `distance_km`, `distance_score`, duration, snapping, confidence, revisions | removed |
| `final_score` | `non_commute_compatibility`: the same formula as `score_without_commute`, but never called a match score |
| `availability_preference_score`, its parts | wage part only |
| `worker_side_suitability`, `reciprocal_preference_score` | without commute (section 2) |
| `profile_completeness` of the worker | only wage and skills, which employers see anyway. Not address, location or radius; the reliability score as well |
| `preferred_travel_radius_km` | removed |
| `match_distance`, `match_distance_unknown`, `match_outside_travel_radius` | `match_commute_workable`, `match_commute_not_confirmed` |
| Order | `non_commute_compatibility`, then ID. Never the label |
| `max_distance_km` | refused with the same coded error by both endpoints. There is no filter by the label |
| Format | still a plain list. It is always complete, because the commute has no part in the order |

An employer response has its own result type and serializer with a fixed list of fields,
so a new field cannot appear there by accident. Names, skills, experience, wage and
ratings stay. The CV is only available to its worker, and applications contain no place.
Exact and rounded homes never leave `commute_service`. Logs and errors name neither.

Which workers are looked up is decided by `score_without_commute` alone: the first 25,
with at most one matrix for each way of travelling.

### What remains, if the label is on

- The conflict described above.

- Several cooperating employers, each approved by an administrator, get one answer each.
- When a label changes, the employer learns that the worker changed something.
- The time of a response can show that something was looked up. Therefore a job that must be
  outside the radius (`low > p`) is looked up as well: skipping it would show, by the time,
  who lives far away. Only pairs with `box > 70` are not looked up.
- An employer whose profile is deleted and who is verified again by an administrator is a
  new employer, with a new first place.
- The worker is not shown who received a label.

The alternative without any remaining inference is to give employers no label at all.

**Withdrawal and moves:** the label becomes `not_confirmed` in the same transaction. Stored
worker results are checked with `is_current` before use. No recommendation is stored.

## 6. Browsing and advice

**Browsing** stays as it is without a distance. Changes:

- **Signed-in worker:** their profile and `worker_commutes`, so consent is needed. A
  `max_distance_km` selects verified jobs with `r` inside it. Jobs that could not be checked
  are counted, not silently dropped. Without a given distance, `p` no longer hides jobs
  whose commute is unknown.
- **Any other origin,** also for visitors: a separate `POST` with place, way and distance in
  the body, only after pressing a button next to a notice that the place goes to Geoapify.
  The origin is rounded to 0.01 degrees (it can be a home) and neither stored nor logged.
- `latitude`, `longitude` in the URL are refused with a coded error, not ignored.

Limits for visitors. An earlier plan asked for a separate budget, but I found no recorded
numbers, so these are proposals:

| Limit | Value |
|---|---|
| Part of the shared 2000 daily credits | at most 200. A ceiling, not a reservation: others may use all 2000 |
| One request | 1 matrix, 25 jobs, 30 km |
| For each address | 5 a minute, 20 a day; cached answers count too |
| When used up | jobs without distances, and a message |

The ledger must then know who a request was for: a new column in `RouteRequest`. Address
limits need the proxy setting of `DEPLOYMENT.md`.

**Advice** uses the same lookups as recommendations, never more. With `[low, high]` = 40 to 75:

- Verified: near miss if `final_score` is in the range, as today.
- Not looked up, but `N >= 40` and `upper <= 75`: a certain near miss. `N > 75` cannot
  happen (at most 72.5); `upper < 40` is certainly none. Both cost nothing.
- Unknown: near miss if `score_without_commute` is in the range, in a separate list.
- Missing skills are counted in both, with the two numbers given separately. If the ranking is
  not `complete`, the text says "among the jobs checked".

## 7. Texts and response format

Worker endpoints change from a list to `{ranking, not_checked, verified: [...],
not_verified: [...]}`, and the frontend with them. Each result has
`commute: {state, confidence, radius, distance_km, duration_minutes, mode}`. Numbers are
null unless `verified`.

Every state of section 3, `ranking` and employer label gets one message code, in the
existing way (`docs/API_MESSAGES.md`, `en` and `ne` catalogues). Nepali texts are drafts
until a person has reviewed them. `commute_consent_notice` must be read again before use:
if employers get a label, it must say so, and `POLICY_VERSION` must be raised.

## 8. Parts and tests

`ROAD_MATCHING_ENABLED`, off by default, keeps today's results until 3E.5. **The privacy
rules of 3E.3 do not depend on it.** Off never means a fallback during a request.

| Phase | Content | Files |
|---|---|---|
| 3E.2 | Scoring, states, bounds, eligibility, worker recommendations, mutual fit, advice | new `recommendations/commute_scoring.py`, `ranking.py`; `services.py`, `advisory.py`, `views.py`, `serializers.py`, `commute_service.py`; `jobs/services.py`, `jobs/views.py`; `applications/serializers.py`; `config/settings.py` |
| 3E.3 | Employer label, candidates, employer responses | new model for the label; `recommendations/views.py`, `serializers.py`, `signals.py`; `jobs/views.py`, `serializers.py`; the employer pages of the frontend, because fields disappear |
| 3E.4 | Browsing, visitor budget | `jobs/views.py`, `urls.py`; `route_service.py`, `RouteRequest` |
| 3E.5 | Texts, frontend, removal of the straight line, whole system | `config/api_messages.py`, catalogues; `RecommendationCard`, `ScoreBar`, `MutualFitBadge`, `JobFilterPanel`, `JobCard`, `Landing`, `Opportunities`; `prepare_defense_demo`, `show_job_recommendations`; docs |

All tests use a fake provider.

**3E.2**
1. Every example of section 2, and `s` at 100, 100.1, 250, 250.1 and missing.
2. Each state of section 3 gives its list, no number, and no neutral 50.
3. `low <= r` for random pairs across Nepal, moved by the largest rounding and snapping.
4. Against a full calculation of random jobs: whenever `ranking` is `complete`, the lists are
   equal, ties included. A provider with misleading distances must give `limited` in some cases.
5. Failure of the second matrix gives `interrupted`, keeps the first results, sends nothing again.
6. Nothing is sent for ineligible jobs, also if the employer loses verification between
   the choice and the permission to send.
7. Calling `haversine_distance_km` during a request with the flag on fails the test.
8. A change of duration alone changes no score, order or list.

**3E.3, inference**
1. **Same answers:** two homes with the same label give byte-equal responses from every employer
   endpoint, for all other data equal. Also with a home anywhere in the same cell.
2. **Attack by moving:** one employer moves and copies a job over 100 places around synthetic
   homes in every cell of the valley, with all limits. The homes may
   fall into at most two groups by everything seen, and the `workable` group must hold
   every cell within 5 road kilometres of the first place.
3. **Control:** the same attack on today's responses must find the home within 100 m.
   Otherwise the test proves nothing.
4. All reasons for `not_confirmed` give byte-equal responses.
5. Withdrawing and agreeing again, moving, deleting and creating jobs give no second place.
6. Every key and message code of employer responses is on a fixed list, also in errors.
7. Two employers get at most four groups. This records the remaining risk.
8. A withdrawal during a lookup never ends in `workable`.

**3E.4:** visitors never use more than their part, also at the same time; workers still have
theirs; limits by address; no coordinate in URL, log or database; without consent a
worker's profile place is never sent.

**3E.5:** each state in both languages; no distance on employer pages; no
`final_score` shown for unknown commutes; the whole flow with routing off, without
consent, and with the budget used up; no use of the straight line left in matching.

Before production: compare the credits of the live evaluation with the Geoapify dashboard
(still open), and test bounds and limits with places outside the Kathmandu valley.

## 9. Decisions needed

| # | Question | Proposal |
|---|---|---|
| 1 | What do employers learn about commutes? | One fixed label for each worker. Stricter: nothing |
| 2 | Order of employer results | Label first, then the score without commute |
| 3 | Jobs of unverified or inactive employers | Hide them everywhere, refuse applications |
| 4 | Unknown commute | Separate list, no `final_score`, instead of 13.75 points |
| 5 | 20 km for `D`, and `p`, now by road | Keep both, and say "by road" in the profile |
| 6 | Jobs verified outside `p` | Stay excluded, as today. `R` then only separates workers with and without `p` |
| 7 | Missing or large snapping | Not verified |
| 8 | Near misses with unknown commutes | Separate list, by the score without commute |
| 9 | At most 2 matrices of 25 for each request | Accept, with `limited` shown honestly |
| 10 | Visitors: 200 credits, 5 a minute, 20 a day | Accept, or leave visitors out at first |
| 11 | New response format | Change API and frontend together |

Not decided here: the final weights (after BGE) and whether E5 can be deployed.

## 10. Progress

**3E.3-R1, corrections after an independent review:** labels are off (section 5), the first 25
workers are fixed, the place is checked before sending, the address no longer counts for
employers, and both endpoints refuse `max_distance_km`. The attack of section 8 runs over 110
places against 693 homes, one in each cell from 27.60 to 27.80 north and 85.20 to 85.52 east.

**3E.3, employers:** `candidates.py` ranks without places and `commute_labels.py` adds the label.
The removal of places from both employer endpoints is **always active**; labels need
`ROAD_MATCHING_ENABLED` and `EMPLOYER_COMMUTE_LABELS` and are `not_confirmed` without it. The pages for employers still expect the
old fields (`final_score`, `distance_km`) and the old filter, so this must not be released
before Phase 3F. For a closed job, workers are still listed, but nothing is looked up.
The consent notice now mentions the label (`POLICY_VERSION` 2). `prepare_defense_demo`, a local
tool for administrators, still calculates straight lines until 3E.5.

**3E.2-R1, corrections after an independent review:** steps 1, 4 and 5 of the ranking (section
4), the lower bound outside Nepal, the full eligibility of section 3 before sending, and
applications (`applications.services.create_application`), which check the job and its
employer again under locks. Not compared during a ranking: ratings, completed jobs and the
contact verification of accounts. They are from the one moment at which the ranking was read.

**3E.2-R2, corrections after the second review:** a change found by the last check, the count of
requests, the subcategories of skills, the deadline at the moment of the permission, and pairs
that a matrix cannot have (all in section 4; locks in `GEOAPIFY_ROUTING.md`).

**3E.2, recommendations for workers:** built behind `ROAD_MATCHING_ENABLED`, which must stay off
until the frontend (Phase 3F) reads the new format. The rules for employers and
applications (section 3) are always active. **Advice (section 6) was postponed** and still
uses straight lines and the old scores, but gets the same eligible jobs. The names of the
fields are in `RoadRecommendationsSerializer`. Until there are texts for the states,
`reasons` and `warnings` say nothing about the way, and `commute.state` does.

## 11. Decisions made

Approved on 2026-12-27: all proposals of section 9, except for these amendments. The
sections above already contain them.

- **1:** The fixed label is provisional. The review of 3E.3 found that it cannot keep the rule
  of section 5 as designed, so it is off until this is decided again.
- **2:** Employer results are ordered by compatibility without commute only. The label is
  information. There is no `commute=workable` filter: the label belongs to one place, so
  it could hide suitable workers at the other places of an employer.
- **Names:** what employers see is `non_commute_compatibility`. `final_score` is only the
  overall match shown to a worker.
- **3:** Hidden jobs keep their applications and history. Only new applications are refused.
- **10:** The 200 credits of visitors are a ceiling inside the shared 2000, not a reservation.
