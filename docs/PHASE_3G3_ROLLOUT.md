# Phase 3G.3: rollout on localhost and isolated live check

2026-12-27. What was really done. It differs from the plan in [PHASE_3G2_READINESS.md](PHASE_3G2_READINESS.md), section 6: **the flags were not switched on
in the primary installation**, because nothing there can restrict routing to chosen workers. Any worker who consents, also a new one, would be sent.

| | State |
|---|---|
| Primary installation, routing off | **done** |
| Live routing, in an isolated copy | **done**, 113 credits |
| Live routing in the browser | **pending.** Never tried. Needs a decision about who may use it, or a list of allowed workers in the application |
| Texts, attribution, production | **open**, see the end |

**Closed.** Codex accepted all five review areas independently at `636ffd4`, and approved sharing the development branch. This is not an
approval for release: everything in section 3 stays open.

## 1. Primary installation

`bd88f48` to `2e6f652`, fast-forward (accepted code `2aa5421`; the later commit has only documents). Services stopped first.

| Check | Result |
|---|---|
| Backup restored into a new database | all 35 tables equal |
| Migration tried on that copy, then on the primary | 11 migrations each time; `makemigrations --check` clean |
| Old rows, compared by hash | unchanged. Longer only: Django's lists of migrations, content types and permissions, and login tokens from the checks with demo accounts |
| `check_routing_setup --built-here` | nothing missing; the routing key is not the one of the frontend, for `vite` and `vite build` |
| Indexes | files unchanged, `corpus_content_hash` equal, readiness `ready` for E5 |
| Groq | configured, **not called** |
| API | 16 jobs, recommendations in the earlier format, employer answers without distance, Nepali and English skill search; the road search answers 503 `road_browse_off` |
| Browser, all outside hosts blocked | website, worker and employer pages in English and Nepali, CV as PDF in both. The admin was not opened |
| Routing tables | no request, distance, search or consent |

## 2. Isolated live check

One script without a web server, on a restored copy of the database, with the flags only in its own environment. Consent and way of travelling of
the 8 workers were set in the copy. A guard in the transport let out only one origin for each step, only the 16 jobs, never the same request
twice, nothing after a failure, and at most 300 credits (40 for the entered place).

**Offline first, same file, mock provider: 79 of 79 checks.** Approved places passed. Refused before the network: homes of two other workers, even
with consent; another entered place; a moved job; more than the budget; anything after a failure. Answers 500, 429 and 401, a timeout and a
broken connection each gave one request, no distance and a list of jobs. With either budget of the application used up, nothing was sent.

**Live, once:**

| | Requests | Pairs | Credits | Reserved |
|---|---|---|---|---|
| Homes of 7 workers (all four ways of travelling) | 7 | 98 | 98 | 196 |
| Entered place, by car | 1 | 15 | 15 | 30 |
| **Total** | **8** | **113** | **113** | **226** |

All HTTP 200, all pairs with a route. The eighth worker lives about 150 km away: nothing was sent. Recommendations and repeated searches came
from the cache. After a withdrawal no distance was shown and nothing sent. Places snapped at most 45 m to a road.

**Look at this one:** two workers at the same place and a job 243 m away got 3.5 km by bicycle and 3.8 km by car. The answers were accepted (snapped 7 m).
All other pairs were 1.0 to 2.5 times the straight line. The reason is not known; it may be a barrier, a one-way street, or the rounding of
places to about 100 m. Compare it on a map before relying on very short distances.

**Not checked live:** public browsing by real clients, the pages with distances, and failures of the real provider.

**Aggregate billing reconciliation: PASS.** Dashboard, reported by the owner, for November 27 to December 27, 2026 (UTC):

| | Requests | Credits |
|---|---|---|
| Before | 167 | 77 |
| Live check | 8 | 113 |
| Expected | 175 | 190 |
| **Seen** | **175** | **190** |

Active APIs: 4 of 14. Only the totals were compared, not single requests or APIs.

## 3. Still open

- **People:** none of the 112 texts and 4 attribution items is approved ([ROAD_TEXT_REVIEW.md](ROAD_TEXT_REVIEW.md)). The confirmation texts are in use
  with the flags off too, so they are needed before **any** release. All Nepali is an unreviewed draft.
- **Browser activation:** accounts of unknown origin exist in the primary database, two with places that nobody has confirmed as made up.
- **Production:** proxy count, daily pruning, recovery on the real host, Geoapify's terms ([ROAD_ROUTING_ROLLOUT.md](ROAD_ROUTING_ROLLOUT.md)).
