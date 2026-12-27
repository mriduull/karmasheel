# Phase 3F handoff: road distances in the frontend

What the backend offers, for the bilingual frontend. **The pages were adapted in Phase 3F (section 14)**, so what
is called "today" below is the state before. The rules and
reasons are in [ROAD_MATCHING_INTEGRATION.md](ROAD_MATCHING_INTEGRATION.md), and operations in
[ROAD_ROUTING_ROLLOUT.md](ROAD_ROUTING_ROLLOUT.md).

## 1. What must change, with or without the flag

`ROAD_MATCHING_ENABLED` changes the answers for workers and visitors only. **The answers for employers have
already changed and do not depend on it.** Today's employer page reads fields that no longer exist, so
backend and frontend must be released together even if the flag stays off.

| | Flag off | Flag on |
|---|---|---|
| `GET /api/recommendations/jobs/` | list, as today | object with groups (section 4) |
| `GET /api/recommendations/opportunities/` | `{near_miss_jobs, missing_skills}`, as today | object with groups (section 5) |
| `GET /api/jobs/browse/` | list. The backend still accepts coordinates in the URL and filters by straight line: **do not use either** | list without a distance; object with `max_distance_km` (section 6) |
| `POST /api/jobs/browse/road/` | 503 `road_browse_off` | object with groups |
| Consent, `transport_preference`, commute confirmation, employer answers | **the same** | **the same** |

There is no request that tells the flag. **Support both formats and decide by the answer:** a list is the old
format, an object with `ranking` the new one. Then the flag can be switched, also back, without a new frontend.
This is about reading the answers. It is no permission to use straight lines when road distances are missing: see below.

### When road browsing is off or unavailable

This holds for 503 `road_browse_off`, any other 5xx, a timeout and no connection.

1. **Say that results by road distance are not available now** (`road_browse_off`, or an own text for a failed
   connection). Never change to another list without saying so.
2. **Offer jobs without a distance filter:** `GET /api/jobs/browse/` with `category`, `subcategory` and `work_type` only.
   Take the distance out of the shown filters, so that nobody thinks it still applies.
3. **Send this request without the access token** (`isPublic: true` in `apiFetch`). With the flag off, the backend filters the list of
   a signed-in worker by straight line and the saved radius, even if no distance was asked for. The jobs are the same
   objects for everybody, so nothing else is lost.
4. **Never put the entered place in a `GET`,** and never replace a road distance by a straight line, neither from
   the backend nor calculated in the browser. Forget the place, or keep it only in the open form.
5. Do not repeat the `POST` automatically. The person can press the button again.

**From the saved home** the flag can be off too: then `GET /api/jobs/browse/?max_distance_km=` answers with a *list*, filtered by straight line.
If a request with `max_distance_km` is answered with a list, **do not show it**. Go to step 1.

**With the flag on but routing switched off** the answer is 200 with `without_commute` or `interrupted`, and the jobs are in
`not_verified`. Show them with the text of the state. No second request is needed.

**Recommendations and advice** have no list without distances while the flag is off: their old format has straight lines in `distance_km` and
in the score. Label that distance as a straight line, never "by road", and do not ask for the old format as a replacement
when the new one fails.

## 2. Consent and way of travelling (workers)

**`transport_preference`** is a field of `GET` and `PATCH /api/profiles/worker/me/`: `unspecified` (default), `walk`,
`bicycle`, `motorcycle`, `drive`, `transit`. The last can be saved but not calculated.

**`/api/profiles/worker/me/commute-consent/`** answers `GET`, `POST` and `DELETE` with:

```
{granted, granted_policy_version, granted_at, withdrawn_at, current_policy_version, notice, notice_code}
```

- Show the notice and the **saved** location, and let the person confirm that they have checked it. Then
  `POST {"policy_version": <current_policy_version>, "reviewed_location": {address, latitude, longitude, profile_id, location_revision}}` (all from the profile, `profile_id` is its `id`, as shown at the check) only after they agree. 400
  `commute_consent_outdated`: get the state again, show the new notice, ask again. 409 `commute_consent_location_changed`: get
  the profile again, show its location, ask for a new check. A location that is not saved yet must not be sent.
- `granted: false` with a `granted_at` can also mean that an older version was accepted.
- `DELETE` withdraws. The saved location stays.
- Saving another location ends the consent. Get the state again after every save of the location.
- Saving a location, choosing a way of travelling or allowing the browser's location is **not** consent.
- This consent is for the **saved home** only: recommendations, advice, and browsing with `max_distance_km`. A search from
  another place has its own notice and needs no saved consent (section 6). Neither replaces the other.
- After consent, its withdrawal, a new location, way or radius: discard the cached recommendations, advice and browsing.

## 3. The commute object and its states

Used by recommendations, advice and browsing. **Never in anything for employers.**

```
commute: {state, mode, confidence, radius, distance_km, duration_minutes}
```

Everything except `state` and `mode` is null unless `state` is `verified`.

- `confidence`: `normal`, or `reduced` if a place is 100 to 250 m from the road that was used.
- `radius`: `inside`, `borderline` (so close to the limit that rounding could decide), `not_set`.
- `duration_minutes`: without traffic. Call it an estimate. It never changes a score.

Text for a state: `server.commute_state_<state>`; for a ranking: `server.commute_ranking_<ranking>`.

| `state` | Useful action |
|---|---|
| `verified` | show distance and time |
| `no_consent` | link to the consent in the profile |
| `no_location` | link to the location in the profile |
| `mode_unspecified`, `mode_unsupported` | choose another way of travelling |
| `no_route`, `imprecise`, `snap_unknown`, `too_far` | none; the job is not unsuitable because of it |
| `budget_exhausted`, `temporarily_unavailable` | try later; do not retry automatically |
| `not_checked` | loading the page again later checks more |
| `not_calculated` (browsing) | none: applied to already, or not available for work |
| `visitor_limit` (browsing) | wait `retry_after_seconds` |

| `ranking` | Meaning |
|---|---|
| `complete` | everything that could matter was checked. Only then say "best" |
| `limited` | our own limit was reached; there may be better ones |
| `interrupted` | a lookup failed or something changed; there may be better ones |
| `without_commute` | nothing was looked up. Not an error: show the jobs normally |

**Rules for every page**

- Show verified and unverified results as two groups with headings. Never mix or sort them together.
- Null is unknown, never 0, "far" or a neutral score. Never calculate a straight line as a replacement.
- All these states come with HTTP 200. The jobs are usable, so show them.
- For a new state or ranking that the page does not know, show the job without a distance.

## 4. Recommendations for workers (flag on)

`GET /api/recommendations/jobs/?limit=` gives `{ranking, not_checked, verified: [...], not_verified: [...]}`.
`not_checked` is the number of jobs that could still change `verified`.

| Field of a row | Note |
|---|---|
| `job` | as today |
| `commute` | section 3 |
| `score_basis` | `with_commute` or `without_commute` |
| `final_score` | **null in `not_verified`.** Then show `score_without_commute`, with a label that says so |
| `score_without_commute`, `score_range` | always there; the range is what the final score can be |
| `distance_score`, `travel_radius_compatibility_score`, `availability_preference_score` | null if unknown |
| `skill`, `experience_score`, `wage_compatibility_score`, `reliability_verification_score`, `reliability_sub_scores` | always there |
| `employer_side_suitability`, `worker_side_suitability`, `reciprocal_preference_score` | the last two use the commute only if `score_basis` says so |
| `reasons`, `warnings`, `reason_codes`, `warning_codes` | say nothing about the way; `commute.state` does |

`distance_km` and `availability_sub_scores` are gone from the row.

## 5. Advice (flag on)

`GET /api/recommendations/opportunities/`:

```
{ranking, not_checked, outside_radius, verified, not_verified, missing_skills}
```

- Rows are those of section 4 with `score_certain`: a near miss however long the way is.
- `missing_skills` rows have `verified_count` and `not_verified_count`; `missing_frequency` is their sum. `reason_code` can
  be the new `advisory_learn_skill_checked` ("Among the jobs checked, ...").
- `outside_radius`: jobs that were measured and are too far. Only a number.

## 6. Browsing (flag on)

**Without a distance:** `GET /api/jobs/browse/` with `category`, `subcategory`, `work_type`. A list for everybody. It needs no
location. `latitude` or `longitude` in the URL: 400 `query_not_supported`.

**From the saved home:** add `max_distance_km`. Workers with a profile only, otherwise 400 `query_distance_needs_profile`. Uses
consent and `transport_preference`. Any distance of 0 or more.

**From another place, also for visitors:** `POST /api/jobs/browse/road/`

```
{latitude, longitude, mode, max_distance_km, category?, subcategory?, work_type?}
```

- All of the first four are required. `max_distance_km` is at most **30**: today's choice of 50 km must go.
- `mode` has no default: ask for it. Do not fill in a saved one without showing it.
- Show `road_browse_notice` beside the button, and send only when it is pressed. Never while typing, on
  page load, or when the browser has found a location. Pressing it allows **this one search**. Another place, way or distance needs
  another press. The backend cannot see whether the notice was shown, so the page is responsible for it.
- Signed-in workers can do this without the consent of section 2, also after withdrawing it. Do not ask for that consent here,
  and do not record this search as consent.
- Do not save the place, put it in the address of the page, or write it to logs or analytics.
- 403 `workers_only` for employers: do not offer it to them. 400 with field errors for wrong values.

Both answer:

```
{ranking, not_checked, outside_radius, retry_after_seconds,
 verified: [{job, commute}], not_verified: [{job, commute}]}
```

`verified` is ordered by distance, `not_verified` by age. `job` is that of the ordinary list. The place is never repeated.
Five searches a minute and 20 a day for each address, cached ones too. Then: HTTP 200, jobs without distances, `visitor_limit`.

## 7. Employers

`GET /api/recommendations/jobs/<id>/workers/?limit=` is a list, for the verified owner. A row:

```
{worker, non_commute_compatibility, commute, skill, experience_score, wage_compatibility_score,
 reliability_verification_score, reliability_sub_scores, employer_side_suitability,
 worker_side_suitability, reciprocal_preference_score, reasons, warnings, reason_codes, warning_codes}
```

- **Gone:** `final_score`, `distance_km`, `distance_score`, `availability_preference_score`, `availability_sub_scores`, and
  `worker.preferred_travel_radius_km`.
- Show `non_commute_compatibility` with a label that says it leaves out the way. Not "match score".
- `commute` is a word, `confirmed` or `not_confirmed`, with the texts `commute_confirmed` and `commute_not_confirmed`. **Never
  present the second as "cannot travel", and do not sort or filter by it.**
- `GET /api/jobs/<id>/candidates/`: also without a place. 403 `job_candidates_owner_only`, also if the right is lost meanwhile;
  403 `verified_employers_only`.
- `max_distance_km` gives 400 `query_not_supported` in both.
- `GET /api/jobs/<id>/applications/` and `PATCH /api/applications/<id>/status/` have an **optional** `commute`. Missing means that this
  employer may not know: show nothing.

## 8. Commute confirmation (workers, one job)

| Request | Effect |
|---|---|
| `GET /api/jobs/<id>/commute-confirmation/` | the state; 404 if the job is hidden from this worker |
| `POST` there `{"workplace": <as received>}` | confirms |
| `DELETE` there | withdraws; 204, always possible |
| `GET /api/applications/commute-confirmations/` | all that were not withdrawn |

State: `job`, `job_title`, `employer_name`, `commute`, `confirmed_at`, `workplace_changed`, `can_confirm`, `workplace`
(`employer`, `address`, `latitude`, `longitude`, or null), `message`, `message_code`, `notice`, `notice_code`.

- Show `employer_name`, the address and the notice beside the button `commute_confirm_action`; withdraw with
  `commute_withdraw_action`.
- Send back `workplace` exactly as it was shown. 409 `commute_confirmation_place_changed`: get the state again, show the new
  workplace, and let the worker decide again. Never confirm again automatically.
- 400 `commute_confirmation_job_closed`.
- It is separate from the consent of section 2. Never tie one to the other, to applying, or to a distance.

## 9. Loading and errors

- **Loading:** a first request can send two matrices, about 1.5 s in all and up to 10 s each before it is given up. Show that
  distances are being worked out, and do not send it twice.
- **401** as today. **403, 404, 409, 400:** use `localization` (`API_MESSAGES.md`). **429:** `throttled_wait`.
- **No answer or 5xx when browsing by distance:** section 1, "When road browsing is off or unavailable".
- **Empty:** tell apart "no jobs", "no jobs within this distance" (`outside_radius` above 0) and "no distances known" (only `not_verified`).

## 10. Texts

In `frontend/src/i18n/locales/{en,ne}/server.ts` already. **All Nepali ones are drafts that nobody has
reviewed** (`NEPALI_TERMINOLOGY.md`).

| Use | Keys |
|---|---|
| Consent | `commute_consent_notice`, `commute_consent_outdated` |
| Browsing from a place | `road_browse_notice`, `road_browse_off`, `query_distance_needs_profile`, `query_not_supported` |
| States (13) and rankings (4) | `commute_state_*`, `commute_ranking_*` |
| Advice | `advisory_learn_skill`, `advisory_learn_skill_checked` |
| Confirmation | `commute_confirmation_notice`, `_active`, `_none`, `_workplace_changed`, `_place_changed`, `_job_closed`; `commute_confirm_action`, `commute_withdraw_action`; for employers `commute_confirmed`, `commute_not_confirmed` |

**Still to be written in both languages, as texts of the pages:** the headings of both groups, ways of travelling, "by road", "about N
minutes, without traffic", `reduced`, `borderline`, the number outside the radius, the labels of `score_without_commute` and
`non_commute_compatibility`, the buttons for consent, "straight line" beside the distance of the old format, and
road browsing that failed without an answer.

## 11. Attribution

Where a road distance or time is shown, also show "Powered by Geoapify" and "© OpenStreetMap contributors" with links. Today only
the map in `LocationPicker.tsx` (`GEOAPIFY_ATTRIBUTION`) names both. Compare the wording with Geoapify's current terms before the
rollout; this was not checked here.

## 12. Files to adapt

| File in `frontend/src` | Why |
|---|---|
| `types/recommendation.ts` | separate types for the old worker row, the road row, advice and employer row. One shared `RecommendationResultBase` no longer fits |
| `types/application.ts` | optional `commute` |
| `types/profile.ts`, `validation/workerProfile.ts`, `pages/worker/Profile.tsx` | `transport_preference`, consent, "by road" beside the radius |
| `types/job.ts`, `api/endpoints/jobs.ts` | `POST` for browsing by place; `buildJobBrowseSearchParams` puts coordinates in the URL and must stop doing so, with the flag off too; the ordinary list without a token (`browseJobs` sends it on purpose today); `fetchJobCandidates` has an old `max_distance_km` |
| `api/endpoints/recommendations.ts`, `hooks/useWorkerJobRecommendations.ts`, `useOpportunityAdvisory.ts`, `useJobWorkerRecommendations.ts` | new formats |
| `components/shared/RecommendationCard.tsx`, `MatchScoreBadge.tsx`, `ScoreBar.tsx`, `MutualFitBadge.tsx` | shared by workers and employers today. **For employers, `distance_km` is missing and not null, so `toFixed` fails** |
| `pages/employer/Recommendations.tsx`, `Candidates.tsx`, `JobApplications.tsx`; `components/shared/ApplicantCard.tsx`, `CandidateCard.tsx` | compatibility, confirmation, no distance |
| `pages/worker/Recommendations.tsx`, `Opportunities.tsx`; `components/shared/MissingSkillRow.tsx` | groups, coverage, states |
| `pages/shared/JobBrowse.tsx`, `components/shared/JobFilterPanel.tsx`, `JobCard.tsx`, `lib/useGeolocation.ts` | way of travelling, notice, button, at most 30 km, groups. `JobCard` shows no distance today |
| `pages/shared/JobDetail.tsx`, `pages/worker/Applications.tsx` | commute confirmation |
| `pages/public/Landing.tsx`, `components/landing/MatchlineHero.tsx` | examples say "km away" and that distance is always part of matching |
| `i18n/locales/*/recommendations.ts`, `profile.ts`, `jobs.ts`, `match.ts`, `landing.ts` | texts that say candidates are chosen by distance are wrong now |
| `test/fixtures.ts` and the tests of these pages | both formats |

## 13. Check before release

Every state in both languages; both formats; no distance and no `final_score` on employer pages; no invented value for
an unknown commute; no coordinate in any URL; nothing sent before a button is pressed; consent withdrawn while a page is open;
409 of the confirmation; phone width.

**With the flag off, and with the backend unreachable:** the page says that road distances are not available; the list shown is not filtered by distance, also
for a signed-in worker with a saved location and radius; no request has `latitude` or `longitude` in its URL; no list that
answers `max_distance_km` is shown; no straight line appears as a road distance.

## 14. As built in Phase 3F

| Part | Where in `frontend/src` |
|---|---|
| Format of an answer, texts of states and rankings | `lib/commute.ts`, `types/commute.ts` |
| Distance, both groups, coverage, attribution | `components/shared/RoadDistance.tsx`, `RoadGroups.tsx` |
| A job in either format; the card itself knows no format | `JobRecommendationCard.tsx`, `RecommendationCard.tsx` |
| Way of travelling, consent | `pages/worker/CommuteSections.tsx` |
| Search by road distance | `RoadSearchPanel.tsx`, `pages/shared/JobBrowse.tsx` |
| Confirmation of workers, what employers see | `CommuteConfirmationPanel.tsx`, `CommuteConfirmationList.tsx`, `EmployerCommuteLabel.tsx` |
| Texts of the pages | `i18n/locales/{en,ne}/commute.ts` |

- **A search by distance is sent once per press.** It is not a cached query: nothing repeats it, and the place is only in the memory of the open page.
  Choosing another category or type of work ends its result and shows all jobs; searching again needs another press.
- **A list that answers `max_distance_km` is refused in `browseJobsFromHome`,** before a page can see it. The ordinary list has no token and no distance.
- **The map for one search does not look up the address of the point,** because that would send the exact place. The map itself and typing in its
  search field still contact Geoapify or OpenStreetMap, which the page says. The pickers of the profile and of jobs are unchanged.
- **Changing the place, way of travelling, radius or consent drops** recommendations and advice that were loaded before.
- Recommendations and advice are not repeated automatically after an error, because each can cause lookups.
- **With the flag off** the search by road distance is still offered, because nothing tells the flag. It then says that it is not available.
- **The examples on the start page** are made up and show a distance by road. The text beside the full example says that a road distance is shown only when it is known.
