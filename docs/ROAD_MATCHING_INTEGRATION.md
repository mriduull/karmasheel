# Road distances in matching: the contract

**Status: approved on 2026-12-27 with the amendments of section 11.** The backend is built and was verified as a whole in 3E.5 (section 13); the pages were adapted in 3F. For the
pages see [PHASE_3F_HANDOFF.md](PHASE_3F_HANDOFF.md), for operations [ROAD_ROUTING_ROLLOUT.md](ROAD_ROUTING_ROLLOUT.md). It fixes how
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
| 3 | Jobs of employers who are no longer verified, or whose account is inactive, are still browsed, recommended and open to applications. Creating a job needs verification, editing it does not. The routing service checks it; `show_job_recommendations` only warns | `filter_active_jobs`, `ApplicationCreateSerializer`, `JobPostDetailView` |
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
equator; 75 m in Nepal) on the 0.001 degree grid. Accepted ends are at most
250 m from the rounded point.

```
box = max( 111.19 x |difference of latitude|,
           111.19 x cos(larger latitude) x |2 sin(difference of longitude / 2)| )   in km
           (the sine is that of the angle, and its result is turned back into degrees)
low = max(0, 0.99 x box - margin)

margin = 0.079 + 0.079 + 0.25 + 0.25 = 0.66 km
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
statement by each worker, which is information only.** Rounding and bands are not enough: moving a
job until a band changes finds the edge, and three edges find the home. A label that is looked up
is not enough either: lookups share credits, request rates, matrices and stored routes, so the
private data of one worker decided about the label of another (review of 3E.3).

### The commute confirmation

Approved on 2026-12-27 instead of automatic labels. **Only the worker decides:** they may
confirm that they can travel to the workplace of one job, and withdraw it at any time. Nothing else
creates, changes or ends a confirmation: no route, score, application or routing permission. The
code (`applications/commute_confirmations.py`) does not use routing at all, and needs no saved
place, no permission and no answer of the provider.

- **For one worker, job, employer and workplace.** `CommuteConfirmation` holds a copy of the
  address and coordinates of the job, which are public.
- **The worker confirms what they saw.** They send back the workplace that was shown, with its
  employer. If the job has moved or has another employer meanwhile, nothing is stored (409).
- **Another address, latitude, longitude or employer ends it,** in the transaction of the change
  (`applications/signals.py`), also for a small correction. Moving back does not restore it. Closing
  and opening a job or other edits keep it.
- **A deleted job** takes its confirmations with it. A new or copied job has none.
- **Withdrawing deletes the row.** Always possible, also for closed jobs. Applications stay.
- **Who may confirm:** a worker with an active account, for an active job of a verified, active
  employer. After the deadline only with an application that is applied, shortlisted, contacted or
  hired. Being a good match is not required, as for applying.
- **Locks:** `applications.services.lock_worker_and_job`, in the usual order, so a move either comes
  first and is seen, or waits and then ends the confirmation.

### API of the confirmation

| Request (workers only, always their own) | Effect |
|---|---|
| `GET /api/jobs/<id>/commute-confirmation/` | The state below. 404 `job_not_found` for hidden jobs without a confirmation or application |
| `POST` there, `{"workplace": {"employer", "address", "latitude", "longitude"}}` as received | Confirms, answers with the state. Again: no change. 409 `commute_confirmation_place_changed`, 400 `commute_confirmation_job_closed` (also for an unknown job), 400 without a valid value for each of the four |
| `DELETE` there | Withdraws. Always 204 |
| `GET /api/applications/commute-confirmations/` | A list of states: all that were not withdrawn |

State: `job`, `job_title`, `employer_name`, `commute` (`confirmed` or `not_confirmed`), `confirmed_at`,
`workplace_changed`, `can_confirm`, `workplace` (null if the job is not open to them), `message`,
`message_code`, `notice`, `notice_code`. Show the notice next to the button. Texts for the pages of
3F: `commute_confirm_action`, `commute_withdraw_action`, and for employers `commute_confirmed` and
`commute_not_confirmed`.

`workplace.employer` is the ID of the employer profile. `employer_name` says who will see the
confirmation; always show it with the address. It is the name of the organization or, without one,
`Employer <ID>`, never the name of a person. It is null for a job that is not open to the worker, unless they have
confirmed it. After a 409, get the state again and show it before the worker confirms.

**Employers** see `commute`, for their own jobs only: `confirmed` or `not_confirmed`. Never
confirmed, withdrawn, ended by a move and everything about routing are not told apart.

| Request of the employer | Where `commute` is |
|---|---|
| `GET /api/recommendations/jobs/<id>/workers/` | in each recommended worker |
| `GET /api/jobs/<id>/applications/` | in each application |
| `PATCH /api/applications/<id>/status/` | in the answer, which is one application |

All three use `confirmed_workers`, so they always agree. There is no other request for one
application. Closing a job changes nothing.

**Who may know** is decided only there, from the database: the present employer of the job, while their
account is active, has the role of an employer and is verified. Otherwise there are no
recommendations (403, also if the right is lost while the list is made), and applications come **without the field `commute`**. A former employer can still change
the status of old applications, as before, and gets the answer without it. Nothing filters or sorts by it, and no status needs or changes it.
**Workers** never get `commute` in applications: their own state is in the requests above. For 3F, the type
`Application` needs an optional `commute` field. If it is missing, show nothing; otherwise show `commute_confirmed` or `commute_not_confirmed`,
and never present the second as "cannot commute".

### Two separate decisions

| | Routing permission | Commute confirmation |
|---|---|---|
| Decides | whether approximate places are sent to Geoapify | whether one employer sees one word |
| For | all jobs, for the worker's own results | one job at one workplace |
| Employers see | nothing | `confirmed` |
| Withdrawing | stops all sending; confirmations stay | hides the word; routing goes on |

### Responses

| Now | In employer responses |
|---|---|
| `distance_km`, `distance_score`, duration, snapping, confidence, revisions | removed |
| `final_score` | `non_commute_compatibility`: the same formula as `score_without_commute`, but never called a match score |
| `availability_preference_score`, its parts | wage part only |
| `worker_side_suitability`, `reciprocal_preference_score` | without commute (section 2) |
| `profile_completeness` of the worker | only wage and skills, which employers see anyway. Not address, location or radius; the reliability score as well |
| `preferred_travel_radius_km` | removed |
| `match_distance`, `match_distance_unknown`, `match_outside_travel_radius` | removed; `commute` instead |
| Order | `non_commute_compatibility`, then ID. Never the confirmation |
| `max_distance_km` | refused with the same coded error by both endpoints. There is no filter by the confirmation |
| Format | still a plain list. It is always complete, because the commute has no part in the order |

An employer response has its own result type and serializer with a fixed list of fields,
so a new field cannot appear there by accident. Names, skills, experience, wage and
ratings stay. The CV is only available to its worker, and applications contain no place.
Exact and rounded homes never leave `commute_service`. Logs and errors name neither.

### What remains

- An employer who looks often sees when a confirmation appears or goes. If the job was not moved
  meanwhile, they can conclude that it was withdrawn. That is the worker's own statement, not their place.
- An employer can ask a worker to confirm several workplaces. Each answer is given knowingly.
- `QuerySet.update()` sends no signal. A place changed that way is not shown as confirmed,
  but if it is changed back by another `update()` before the job is saved, it is shown again. The API
  and the admin always save.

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

Every state of section 3, `ranking` and commute confirmation gets one message code, in the
existing way (`docs/API_MESSAGES.md`, `en` and `ne` catalogues). Nepali texts are drafts
until a person has reviewed them. `commute_consent_notice` is about routing only.
If it changes its meaning, `POLICY_VERSION` must be raised.

## 8. Parts and tests

`ROAD_MATCHING_ENABLED`, off by default, keeps today's results until the rollout. **The privacy
rules of 3E.3 do not depend on it.** Off never means a fallback during a request.

| Phase | Content | Files |
|---|---|---|
| 3E.2 | Scoring, states, bounds, eligibility, worker recommendations, mutual fit, advice | new `recommendations/commute_scoring.py`, `ranking.py`; `services.py`, `advisory.py`, `views.py`, `serializers.py`, `commute_service.py`; `jobs/services.py`, `jobs/views.py`; `applications/serializers.py`; `config/settings.py` |
| 3E.3 | Commute confirmation, candidates, employer responses | `applications/commute_confirmations.py` and its model; `recommendations/views.py`, `serializers.py`, `signals.py`; `jobs/views.py`, `serializers.py`; the employer pages of the frontend, because fields disappear |
| 3E.4 | Browsing, visitor budget | `jobs/views.py`, `urls.py`; `route_service.py`, `RouteRequest` |
| 3E.5, 3F | Whole system (3E.5); texts, frontend (3F); removal of the straight line (after the rollout) | `config/api_messages.py`, catalogues; `RecommendationCard`, `ScoreBar`, `MutualFitBadge`, `JobFilterPanel`, `JobCard`, `Landing`, `Opportunities`; `prepare_defense_demo`, `show_job_recommendations`; docs |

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
1. **Same answers:** any two homes, permissions and ways of travelling give byte-equal responses,
   for all other data equal, also when credits or requests run out or the provider fails.
2. **Attack by moving:** one employer moves and copies a job over 100 places around synthetic
   homes in every cell of the valley, with all limits. The homes may
   differ in nothing but who has confirmed, only at the confirmed place and not after a move back.
3. **Control:** the same attack on today's responses must find the home within 100 m.
   Otherwise the test proves nothing.
4. All reasons for `not_confirmed` give byte-equal responses.
5. Moving, copying, deleting and creating jobs never carries a confirmation over.
6. Every key and message code of employer responses is on a fixed list, also in errors.
7. Any use of the provider, the ledger, the cache or their tables by an employer endpoint fails the test.
8. Confirming, withdrawing and moving at the same time never leave a confirmation of an old place.

**3E.4:** visitors never use more than their part, also at the same time; workers still have
theirs; limits by address; no coordinate in URL, log or database; without consent a
worker's profile place is never sent.

**3E.5:** each state in both languages; no distance on employer pages; no
`final_score` shown for unknown commutes; the whole flow with routing off, without
consent, and with the budget used up; no use of the straight line left in matching.

The credits of the live evaluation agree with the Geoapify dashboard. Before production: test bounds and limits with places outside the Kathmandu valley.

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

**ROUTE-1B, approved wording:** the notice for the saved home was rewritten in both languages, so `POLICY_VERSION` is 4 and earlier
permissions do not count. The notice about the map now stands before the map is opened. See `ROAD_TEXT_REVIEW.md`.

**3E.3-R3, corrections after an independent review:** a confirmation names the employer that the worker
was shown, so a job that changes hands is refused. `confirmed_workers` checks who asks.

**3E.3-R2, confirmations instead of labels:** section 5. The automatic label, its setting and its
table are gone (`recommendations/0007`; its rows were not turned into confirmations). Confirmations do not
depend on `ROAD_MATCHING_ENABLED`. **The routing notice changed, so `POLICY_VERSION` is 3:** it no longer says that
homes are sent for employers or that they see whether a commute looks workable. Less is
processed than before, but the rule is that a permission belongs to the text that was read, so
earlier ones do not count and nothing is sent until the worker agrees again. Pages are part of 3F.
Then also removed: `employer_commutes`, its grid and its context, the last code that could route for an
employer (`recommendations/0008` deletes the stored results that were still linked; see `GEOAPIFY_ROUTING.md`, "Rounding"). Applications show the confirmation too.

**3E.3-R1, corrections after an independent review:** the address no longer counts for
employers, and both endpoints refuse `max_distance_km`. The attack of section 8 runs over 110
places against 693 homes, one in each cell from 27.60 to 27.80 north and 85.20 to 85.52 east.

**3E.3, employers:** `candidates.py` ranks without places. The removal of places from both employer
endpoints is **always active**. The pages for employers still expect the
old fields (`final_score`, `distance_km`) and the old filter, so this must not be released
before Phase 3F. For a closed job, workers are still listed.
`prepare_defense_demo`, a local
tool for administrators, still calculates straight lines (section 13).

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

- **1:** Replaced: no automatic label. Workers confirm a commute themselves, for one job
  (section 5). The proposal to keep automatic labels with separate credits and fixed turns was rejected.
- **2:** Employer results are ordered by compatibility without commute only. The confirmation is
  information. There is no filter by it: it is voluntary, so a filter would punish silence.
- **Names:** what employers see is `non_commute_compatibility`. `final_score` is only the
  overall match shown to a worker.
- **3:** Hidden jobs keep their applications and history. Only new applications are refused.
- **10:** The 200 credits of visitors are a ceiling inside the shared 2000, not a reservation.

## 12. Phase 3E.4 as built, for the frontend of 3F

All of this needs `ROAD_MATCHING_ENABLED`. Without it, browsing and advice are as before, with
straight lines and coordinates in the URL, because today's frontend uses them.

**Shared parts.** `ranking.check` does the lookups of recommendations, advice and browsing. `commute`
is `{state, mode, confidence, radius, distance_km, duration_minutes}`; everything but `state` and
`mode` is null unless `verified`. New states, only in browsing: `not_calculated` (applied to already,
or the worker is not available) and `visitor_limit`. `ranking` is `complete`, `limited`,
`interrupted` or `without_commute`.

**`GET /api/recommendations/opportunities/`**

```
{ranking, not_checked, outside_radius,
 verified: [...], not_verified: [...],
 missing_skills: [{skill, missing_frequency, verified_count, not_verified_count, required_frequency,
                   job_ids, reason, reason_code}]}
```

- Rows are those of recommendations and `score_certain`: the final score is in the near-miss range
  however long the way is. Show the row as a near miss, but never as a distance.
- `not_checked` counts jobs that a lookup could still add or remove. `complete` means that there are none.
- `outside_radius` is only a number: measured, and too far. `no_route` is in `not_verified`.
- `missing_frequency` is the sum of both counts. The order and the limit of 3 skills are as before.

**`GET /api/jobs/browse/`** is the same list as before without `max_distance_km`, for everybody, and the
radius of the profile hides nothing. `latitude` and `longitude` give 400
`query_not_supported`. With `max_distance_km`, a worker with a profile gets the answer below, by road
from their saved home, with consent and at most 2 requests. Anybody else gets 400 `query_distance_needs_profile`.

**`POST /api/jobs/browse/road/`**, for visitors and workers (employers: 403). Show `road_browse_notice`
and send only after a button was pressed.

```
{latitude, longitude, mode, max_distance_km (0 to 30), category?, subcategory?, work_type?}
```

`mode` is required and has the values of the profile. `unspecified` and `transit` are answered with
`mode_unspecified` and `mode_unsupported`; nothing is sent. Both endpoints answer:

```
{ranking, not_checked, outside_radius, retry_after_seconds,
 verified: [{job, commute}],       nearest first
 not_verified: [{job, commute}]}   newest first
```

- `job` is that of ordinary browsing. The entered place is never in an answer.
- `not_checked` counts rows of `not_verified` whose way was not measured. Those with `no_route`,
  `imprecise` and `snap_unknown` were measured.
- Jobs that are too far on any road are left out and not counted; those that were measured
  and are too far are counted in `outside_radius`.
- `radius` is `borderline` within 1.37 km of the limit, because the place was rounded by up to 0.79 km.
- After too many searches the status is still 200: jobs without distances, `visitor_limit`, and
  `retry_after_seconds`.
- 503 `road_browse_off` without the flag.

**Limits by address.** `VisitorSearch` holds a keyed fingerprint of the address and the time, for a day.
It is in the database because the processes of the server share no memory. IPv6 addresses count by
their /64 network. Every search that could use routing counts, cached ones too; refused ones, and
those with a way that has no routes, do not. People behind one address share the limit.
`API_NUM_PROXIES` must be right, or all visitors share one, or can invent addresses.

**Who may search, and which jobs** (3E.4-R1). A signed-in account must be an active worker until the answer is
ready, otherwise 403 `workers_only`. The account is checked before the search is counted. The account, the jobs and
their employers are checked when the jobs are read, under the locks of `commute_service.lock_subjects` when the request is allowed and when
a result is accepted (also one from the cache), and at the end. Nothing is locked while the request is
running. If the check fails before sending, nothing is sent or charged; a request that was
sent is charged. Since 3E.5 every list of jobs
closes a job at the very moment of its deadline, as applications do, with and without the flag.

**Decisions made while building, to confirm:** a signed-in worker who enters another place counts as a
visitor (credits and address), and their consent is not asked for, because the notice next to the button
covers that one search. Signed-in employers are refused.

## 13. Phase 3E.5, verification of the whole backend

Two inconsistencies with the rules for applications were confirmed and corrected:

- `GET /api/jobs/<id>/candidates/` checked the employer only at the start. If the right was lost while the
  list was made, workers were still listed. Now the same check as for recommendations
  (`commute_confirmations.is_present_employer`) is made last: 403 `job_candidates_owner_only`.
- Lists of jobs still showed a job at the very moment of its deadline, when applying was already refused. Now `active_jobs`
  closes it then, with and without the flag.

**Unchanged on purpose.** The page of one job (`GET /api/jobs/<id>/`) can still be opened after the deadline, for example from an
old link; applying is refused with a clear message. Workers are still listed for a closed job. Straight lines remain
for workers and visitors while the flag is off, and in `prepare_defense_demo` and
`show_job_recommendations`. They can go once the flag stays on.

**Tests.** All 53 modules on SQLite: 1,708 tests, 64 of them skipped there because they need PostgreSQL. One failed:
a migration test in `applications/test_commute_confirmations.py`, wrong since 3E.4: it measured a commute on an
earlier schema, which today's code does not
fit. Only the order in the test was changed. All 64 skipped tests were run on PostgreSQL.

### Running the tests with a fixed flag

`config/test_settings.py` and `config/ci_postgres_settings.py` switch off every outside provider, also Geoapify, whatever `.env` says. They do
**not** fix `ROAD_MATCHING_ENABLED`: it comes from the environment or `.env`. So always give it.

**Standard regression suite: `False`.** This is the one that has to pass, on both databases. From `backend/`:

```
ROAD_MATCHING_ENABLED=False python manage.py test --settings=config.test_settings
ROAD_MATCHING_ENABLED=False python manage.py test --settings=config.ci_postgres_settings   # needs DB_*, see ci_postgres_settings.py
```

**Tests of the road contract: also `False`.** They switch on the flag and a mocked Geoapify themselves where they need it, and some check
the answers without it. Run them on PostgreSQL too, because SQLite skips the tests of concurrent changes:

```
ROAD_MATCHING_ENABLED=False python manage.py test --settings=config.test_settings \
  recommendations.test_ranking recommendations.test_ranking_changes recommendations.test_ranking_limits \
  recommendations.test_road_advisory recommendations.test_browsing recommendations.test_candidates \
  recommendations.test_candidate_privacy recommendations.test_commute_service recommendations.test_route_service \
  recommendations.test_geoapify_matrix recommendations.test_geoapify_routing \
  applications.test_commute_confirmations profiles.test_commute_consent
```

**The general modules with `True` are an examination, not a suite that has to pass.** Tests of the earlier contract fail there. Two such runs are known:

| Run | Reported |
|---|---|
| 3E.5, by the developer | 597 tests in the modules `accounts.tests`, `applications.tests`, `applications.test_commute_confirmations`, `jobs.tests`, `recommendations.tests`, `recommendations.test_candidates`, `profiles.tests`, `profiles.test_commute_consent`, `profiles.test_cv_language`, `config.tests`, `config.test_api_messages`, `config.test_admin_language`: **20 did not pass**, listed below |
| Independent review of 3E.5 | **21 representative failures** |

**The two numbers have not been reconciled.** The review's list of tests is not in this repository, so it is not known which of them are the
same or why the numbers differ. The explanation below is only for the 20.

These 20 expect the earlier format, coordinates in the URL, or the saved radius in the ordinary list:

```
accounts.tests.SeedDemoRecommendationEndpointTests
    test_opportunity_advisory_endpoint_has_near_miss_and_missing_skill_demo_data
    test_primary_worker_top_three_recommendations_each_match_a_required_skill
    test_worker_job_recommendations_are_ordered_by_score_descending
    test_worker_job_recommendations_endpoint_has_demo_data
    test_worker_without_a_location_still_gets_an_actionable_near_miss
config.test_api_messages.EndpointTests
    test_recommendation_codes_are_the_sentences_beside_them
jobs.tests.ActiveJobBrowseFilterTests
    test_browse_filters_by_subcategory
    test_browse_only_returns_active_jobs_within_radius
    test_browsing_from_another_place_does_not_change_the_saved_location
    test_max_distance_km_query_param_overrides_profile_radius
jobs.tests.PublicJobAccessTests
    test_authenticated_worker_browse_behavior_unchanged
    test_public_browse_with_explicit_coordinates_filters_by_distance
recommendations.tests.OpportunityAdvisoryEndpointTests
    test_full_match_job_with_default_thresholds_is_not_a_near_miss
    test_job_already_applied_to_is_excluded_from_advisory
    test_job_scoring_just_below_the_window_is_excluded
    test_near_miss_job_and_its_missing_skill_are_surfaced
recommendations.tests.WorkerJobRecommendationEndpointTests
    test_closed_job_is_excluded
    test_job_already_applied_to_is_excluded
    test_limit_parameter_restricts_result_count
    test_worker_receives_ranked_jobs_with_explanation
```
