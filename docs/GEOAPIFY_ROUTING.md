# Geoapify road distances

Two backend adapters return road distance and travel time, and a guarded service in
front of them adds a cache, a credit budget and protection against duplicate
requests. All of it is disabled by default (`GEOAPIFY_ROUTING_ENABLED`), and nothing
in the application uses it yet. **It knows nothing about worker consent, so no real
home may be passed to it before Phase 3C.3.**

Use only the service: `guarded_route` and `guarded_matrix` in
`recommendations/route_service.py`. The adapters below it have no limits.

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
running lookups from storing theirs. Phase 3C.3 needs it with the old coordinates,
before they are overwritten.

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
