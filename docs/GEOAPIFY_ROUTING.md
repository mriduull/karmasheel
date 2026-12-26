# Geoapify road distances

Two backend adapters return road distance and travel time. Both are disabled by
default (`GEOAPIFY_ROUTING_ENABLED`), and nothing in the application uses them yet.
They have no cache, no quota ledger and no worker consent; all three must exist
before they are switched on.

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

## Cost, for the quota ledger of Phase 3C.2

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

Not documented, so the ledger should assume the expensive case:

- whether pairs without a route, refused requests and errors cost credits;
- whether a timeout on our side is billed (Geoapify may have done the work);
- the surcharge is on the documentation page but not on the
  [pricing page](https://www.geoapify.com/pricing-details/).
