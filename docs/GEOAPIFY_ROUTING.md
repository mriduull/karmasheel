# Geoapify road distances

Two backend adapters return road distance and travel time, and a guarded service in
front of them adds a cache, a credit budget and protection against duplicate
requests. All of it is disabled by default (`GEOAPIFY_ROUTING_ENABLED`). Only
recommendations, advice and browsing use it, and only with `ROAD_MATCHING_ENABLED`, which is off
by default as well (`ROAD_MATCHING_INTEGRATION.md`).

**For the home of a worker, use only `recommendations/commute_service.py`**, which
checks the worker's permission (see "Commutes of workers"). `guarded_route` and
`guarded_matrix` in `recommendations/route_service.py` know nothing about permissions,
and the adapters below them have no limits either.

| | One route | Matrix |
|---|---|---|
| Code | `recommendations/geoapify_routing.py`, `find_route` | `recommendations/geoapify_matrix.py`, `find_matrix` |
| Geoapify | `GET /v1/routing` | `POST /v1/routematrix` |
| Order of a coordinate | latitude, longitude | **longitude, latitude** |
| API key | in the URL | in the `x-api-key` header |
| No route | HTTP 400 with a message | `null` distance or time for that pair |

## Limits of the matrix

Read on 2026-12-26 from the [documentation](https://apidocs.geoapify.com/docs/route-matrix/)
and the OpenAPI file it links (version 1.1.2):

- At most 1000 pairs (sources x targets) in one request. Ours is lower:
  `GEOAPIFY_MATRIX_MAX_PAIRS`, 100 by default. Larger matrices are refused locally.
- At most 300,000 km for the sum of all distances.
- A largest distance for one pair, which depends on the mode. Only the one for
  walking is given, 100 km, and only in an example. **One pair that is too far makes
  Geoapify refuse the whole matrix** (`distance_limit_exceeded`), so candidates have
  to be reduced by area first.
- A rate limit exists, but its number is not documented.

The adapter checks the first two, and the third for walking, before it sends
anything. It compares straight lines, which are never longer than the road.

## Cost

Four different numbers:

1. **HTTP requests:** one for each call that passes the checks. Never retried.
2. **Pairs:** sources x destinations.
3. **Credits:** `max(sources, destinations) x min(sources, destinations, 10)`.
4. **Surcharge:** `floor(distance / 500 km)` credits "for every returned distance
   value". It is known only after the answer. The adapter uses no avoid options,
   which would cost more.

| Matrix | Requests | Pairs | Credits before the surcharge |
|---|---|---|---|
| 1 x 1 | 1 | 1 | 1 |
| 1 x 100 or 100 x 1 | 1 | 100 | 100 |
| 10 x 10 | 1 | 100 | 100 |
| 15 x 12 | 1 | 180 | 150 |
| 25 x 40 | 1 | 1000 | 400 |

One worker with many jobs, or one job with many workers, therefore costs the same
credits as single routes. It saves requests, not credits. Credits are saved only
when both sides have more than 10 points. The free plan has 3000 credits a day.

Not documented, so the ledger assumes the expensive case:

- whether pairs without a route, refused requests and errors cost credits;
- whether a timeout on our side is billed (Geoapify may have done the work);
- the surcharge is on the documentation page but not on the
  [pricing page](https://www.geoapify.com/pricing-details/).

## The guarded service

### Cache

One row for each direction between two points, whether a route or a matrix found it.
The key is an HMAC of both points (rounded to 5 decimals, as they are sent), the
mode, the provider and the request options, made with `ROUTE_CACHE_HMAC_KEY`. No
coordinate, request or answer is stored. A plain hash would not be enough: all places
in Nepal can be tried in a short time. Whoever has both the database and the secret
can do that here too, so the secret must not be kept with database backups.

Routes are kept for 7 days and "no route" for 1 hour. Failures are not cached.
`python manage.py prune_routes` deletes expired rows, 1000 at a time; nothing runs it
automatically. `forget_location(point)` deletes all routes of a place and stops
running lookups from storing theirs, for everybody who uses that place. Changes of one
worker or job do not use it; see "Commutes of workers".

### Credits

The ledger is shared by all processes that use the database, and does not start again
with a new key or a restart. The limits are ours, not those of Geoapify: 2000 credits
in any 24 hours, 2 requests a second and 2 at the same time.

0. **Life of a reservation:** reserved, authorized, finished. Each step happens once.
   The permission is given just before sending, and only if the reservation still
   exists, is younger than the timeout plus 30 seconds, and owns exactly its claims.
   Otherwise the lookup ends with `reservation_lost`, sends nothing and costs nothing.
   The permission is a random token for this one reservation. Only its holder can
   finish the request; a second time changes nothing.
1. **Reserved before sending:** the base cost of the matrix that is sent, and for
   each of its pairs `1 + floor(3 x straight line / 500 km)` for the surcharge.
2. **Corrected afterwards**, from the distances in the answer, down or up.
3. **Kept in full** after a timeout, an error, an unusable answer or a crash. Pairs
   without a route keep their part for the surcharge.
4. **Released** only if the adapter reports that it sent nothing.

So 1 x 100 needs 200 free credits and then costs 100. **The surcharge part is a wide
margin and not a proof:** no limit for the length of a road follows from the straight
line. A road of more than three times the straight line plus 500 km costs more than
was reserved. It is then counted in full, and the total can pass the limit by that
much. The alternative, reserving for the largest sum that Geoapify allows
(300,000 km, or 600 credits for each request), would leave three requests a day.

Credits count until 24 hours after the end of their request. A request also counts
towards the rate until one second after its end, so that delays cannot bunch requests
together. In practice this gives fewer than 2 requests a second.

**The frontend is not included.** Map tiles and address search use another key from
the browser, and this ledger cannot see them. If both keys belong to one Geoapify
account, they share its credits.

**Searches from an entered place** (`recommendations/browsing.py`) are marked `for_visitor` in the
ledger. Their requests of the last 24 hours, reservations included, may use
`ROUTE_VISITOR_CREDITS_PER_DAY` (200, and never more) of the shared credits. Both ceilings are checked
at the gate, so also for requests at the same time. Nothing is set aside for visitors.
A reservation is higher than the usual final cost (25 near jobs: 50, then 25), so a search can be refused
when fewer than 200 are spent.

### Duplicates and crashes

A lookup claims its unknown pairs in the same short transaction that reserves the
credits. A second lookup of a claimed pair gets `in_progress` at once; nothing waits
or tries again. No transaction is open during the request, and the service refuses to
run inside one. A claim ends with its request, or after the timeout plus 30 seconds
(counted again from the permission) if the process died. Whoever comes later may take
it over, and the first owner can then no longer store its result.

`prune_routes` deletes finished requests, and reservations that were never authorized,
after 48 hours. **A request that was authorized but never finished is never deleted
automatically**, because nobody knows whether it was sent. Each crash during a request
leaves one such row. Its credits count until 24 hours after its claim ended, so that
crashes do not use up the budget for ever.

**What remains possible:** the last check of the time is made in the adapter, after
the certificates are loaded and just before the connection is opened. No check can be
made in the same instant as the sending. A process, or a computer, that is suspended
exactly between that check and the end of the sending may still send its request when
it wakes up, however late. Then:

- there can be one request more at a time, or a second, than allowed;
- after more than 24 hours its credits no longer counted, so others may have used
  them. The budget can be passed by what was reserved for this request;
- its row still exists, and when it finishes, its cost counts in full from then on.

Only the provider could exclude this, by refusing requests that are too old.

### Matrices with known pairs

At most one request is sent: the smallest matrix that covers every unknown pair. If
A-X is known and A-Y, B-X, B-Y are not, all four are sent and paid for, and A-X keeps
its cached result. A matrix above the size limit is refused as a whole.

### Results

`ok` and `no_route` are answers, and `from_cache` tells where they come from. The
service adds these to the failures of the adapters: `budget_exhausted`,
`rate_limited`, `busy`, `in_progress`, `unavailable` (the database cannot be used) and
`reservation_lost` (it took too long to start, or its place was forgotten meanwhile).
In all of these nothing was sent, and every number is null.

## Commutes of workers

`worker_commutes(user, job_ids)` in `recommendations/commute_service.py` takes a worker's user and
job IDs, never coordinates.
`recommendations/ranking.py` uses `plan_commutes`, `cached_commutes` and `look_up_commutes`, which
work like `worker_commutes` and also stop if anything else that a ranking uses has changed.
There is no routing for employers: they only see what workers confirm themselves
(`ROAD_MATCHING_INTEGRATION.md`, section 5). All refuse jobs of employers who are inactive or not
verified, workers who are not available, and jobs whose deadline has passed or that the worker has
applied to.

### Permission

Routing sends locations to Geoapify, an outside company. It is off for every worker
until they agree. A saved address, a complete profile or the location permission of
the browser is not an agreement.

`/api/profiles/worker/me/commute-consent/`, for workers and only for their own profile:

| Request | Effect |
|---|---|
| `GET` | State, dates, the current version and the notice to show |
| `POST {"policy_version": 4, "reviewed_location": {"address", "latitude", "longitude", "profile_id", "location_revision"}}` | Agrees to that version, for the saved location the worker has checked. 400 `commute_consent_outdated` if the version is not the current one. 409 `commute_consent_location_changed` if the location has been changed since, none is saved, or the profile has been deleted or replaced. The location is only compared, under a lock of the profile |
| `DELETE` | Withdraws. The saved location stays |

Saving another address, latitude or longitude in the profile, or none, also ends the permission (`profiles/signals.py`). The same values, and
other fields such as `transport_preference`, do not.

Each such change adds one to `location_revision` of the profile, in the same transaction. The profile API shows it to the worker and ignores it as
input. It binds the check of the location to one revision, so a check from before a change is refused with 409 even if the first location was
saved again. The count starts again with a new profile, so the check also names the `id` of the profile. `RoutingRevision` cannot serve for this: it also counts the way of travelling and the permission, and not the address.

All three answer with `granted`, `granted_policy_version`, `granted_at`,
`withdrawn_at`, `current_policy_version`, `notice` and `notice_code`.

If the notice (`commute_consent_notice`) changes its meaning, raise `POLICY_VERSION` in
`profiles/commute_consent.py`. All workers then have to be asked again. Each agreement
is a row of its own in `CommuteConsent`; withdrawn ones stay as a record until the
profile is deleted. The admin does not show or change them.

A commute that a worker confirms to an employer is a separate decision. Neither one gives or ends the
other.

Without permission there is no commute and no number. That must never lower a score.

### Way of travelling

`transport_preference` of the worker profile: `walk`, `bicycle`, `motorcycle`, `drive`,
`transit` or `unspecified` (the default). The last two are valid but cannot be routed
(`mode_unsupported`, `mode_unspecified`). No other way is used instead.

### Measurements and links

A measurement (`CachedRoute`) belongs to nobody, and workers with the same rounded
home share it. `CommuteUse` links one worker and one job to it, with the
agreement, the way of travelling and the revisions it was based on. It has no
coordinates, only a fingerprint of the whole basis with both exact places, made with
`ROUTE_CACHE_HMAC_KEY` and different for each worker and job. Neither is a permission: every lookup checks the current state, also
when the answer is in the cache.

`RoutingRevision` counts changes of the location or way of travelling of a worker, of
their permission, and of the location or status of a job. Each such change deletes the
links of this worker or job in the same transaction, and afterwards the measurements
that nobody else uses. This covers the API, the admin, commands and deletions.
`QuerySet.update()` skips the count, but location, way, status and permission are also
compared directly, so an old result is still refused. Places are compared exactly, not
as rounded for routing, so a move of less than the grid counts too. Only a change there
and back again by such updates is not noticed; the result is then right again.

The permission, the owner, the state and the revisions are checked:

1. before the lookup;
2. in the transaction that allows the request, with the rows locked. If anything
   changed, nothing is sent. Other jobs of the same matrix then get
   `reservation_lost`;
3. in the transaction that accepts the answer, with the rows locked again. If something
   changed, the answer is dropped (`changed`, or the new reason), together with the
   link of exactly this basis. The link of a newer lookup stays.

Rows are locked in one order: workers, permissions, jobs, the profiles of the employers
of these jobs, then the accounts of everybody involved, then the gate of the ledger;
rows of one kind in the order of their IDs. A withdrawal, or the end of an account or of
an employer's verification, therefore either ends before the permission to send, and nothing is sent, or
waits until it has been given. An application locks its worker, job, employer and accounts in
the same order (`applications/services.py`). Nothing is locked while the request is running.

A ranking also locks the worker's skills, after the accounts and before the gate, because their
subcategories decide which jobs are eligible. This lock is shared and never waits: if somebody
is changing one of these skills, nothing is sent, and the ranking starts again. So the
administration may lock skills in any order. It waits for a ranking only until the permission is given.

Waiting for the gate takes time, so deadlines of jobs are compared once more at the gate,
as the last thing before the permission (`final_check`). This reads and locks nothing else.

`is_current(commute)` checks a result that was kept, just before it is used.

**A request that was sent cannot be called back.** A withdrawal between step 2 and the
sending, normally a moment, comes too late as well; so does one during the suspension
described under "Duplicates and crashes". The result is then not used, but Geoapify
has received the rounded location. Its own storage is outside our control.

### Rounding

Homes and jobs are rounded to 0.001 degrees, about 100 m, before the cache is asked and before
anything is sent. **A rounded home is not anonymous.** In a village it can mean one house, and
distances to several jobs narrow it down further. So results are only for the worker themselves.

**Retired:** until 3E.3-R2 there was also an employer side, with homes rounded to 0.01 degrees (about
1 km) and its own cache keys. The keys of worker results are unchanged, so these stay valid.

`recommendations/0008` deletes its links and the measurements that these name. **A measurement without a
link may stay**, for example after a withdrawal just before its transaction could clean up. It
cannot be told apart: the side is only inside the keyed fingerprint, and valid measurements of
workers can be without a link too. Finding it would mean trying possible homes, and deleting
everything without a link would delete paid results of workers. So it stays until its usual end:

- Nothing asks for keys of the employer side any more, so it is never read, used or written again.
- Only storing the same key again could renew it. It expires at most 7 days after it was
  stored (`ROUTE_TTL_SECONDS`; "no route" after an hour).
- The next `prune_routes` then deletes it. **Nothing runs that automatically:** until it is run, the
  expired row stays in the table, without any coordinate or person.

## Evaluation

`scripts/evaluate_routing.py` checks the adapters, the guarded service and the commutes
against Geoapify, between eight public landmarks in Kathmandu, Lalitpur and Bhaktapur.
The workers, employers and jobs are made up. The fixed plan and the landmarks with their
sources are in `recommendations/routing_evaluation.py`.

```
python scripts/evaluate_routing.py                               # dry run, nothing is sent
python scripts/evaluate_routing.py --live --confirm-credits 44   # real requests, only once
```

The dry run uses a fake provider. **Its distances and times are made up.**

| Part | Requests | Pairs | Reserved credits |
|---|---|---|---|
| Single routes: 4 modes, a short and a long way | 8 | 8 | 16 |
| Matrix 1 x 2 of the same pairs, 4 modes | 4 | 8 | 16 |
| `worker_commutes`: 1 driver, 2 jobs | 1 | 2 | 4 |
| `worker_commutes`: 1 job, 4 workers with one mode each | 4 | 4 | 8 |
| Cache, transit, unspecified, no consent, withdrawn consent | 0 | 0 | 0 |
| **Total** | **17** | **22** | **44** of at most 50 |

**The live run of 3D had an earlier plan.** Its last four requests are called `employer-*` in the
report and its database. They measured the retired employer side: one job, homes rounded to about
1 km. They say nothing about what the application does now. The report is kept unchanged. Today's
plan asks for the same four pairs as the workers themselves (`commute-*`, homes rounded to about
100 m). It has only been run offline.

About 22 credits were expected to be billed. The dashboard of Geoapify showed 150 requests and 55 credits before
the run, and 167 and 77 after it: the totals agree
([PHASE_3G2_READINESS.md](PHASE_3G2_READINESS.md), section 5).

- **Database:** SQLite, in memory or in the folder of the live run. The script cannot
  open the database of the application, so its ledger is separate too: these credits are
  not part of the 2000 of the application.
- **Key:** `GEOAPIFY_ROUTING_API_KEY` in `~/karmasheel-evaluation/routing.env`, readable
  only by you (`chmod 600`). The key of the frontend is refused. The `.env` of the
  application is not needed and needs no change.
- **Stops** at the first result that is not `ok` or `no_route`, or if a request, the
  ledger or a check differs from the plan. Nothing is sent again.
- **Once:** a live run creates `~/karmasheel-evaluation/routing-live/`, with the database
  and `report.json`, and does not start if that folder exists.

The report holds distance, duration, speed, snapping, HTTP status, latency, the
differences between the two APIs, cache results and credits. It has no key, no request
and no raw answer. For `worker` and `commute`, the places are rounded before they are
sent, as for real commutes, so `times_straight_line` and snapping are less exact there.
