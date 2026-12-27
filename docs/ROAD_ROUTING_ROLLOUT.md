# Rollout of road distances

What is still needed before road distances can be used. Nothing here has been done on the development database, on
Render or with real workers. First follow [INTEGRATION_ROLLOUT.md](INTEGRATION_ROLLOUT.md) for everything before this.

## Who has to do what

| Area | Open | Blocks |
|---|---|---|
| Backend | nothing known | - |
| Frontend | Phase 3F ([PHASE_3F_HANDOFF.md](PHASE_3F_HANDOFF.md)) | **any** release of this branch, also with the flags off: the employer pages need it |
| Deployment | proxy count, routing key, cache secret, pruning, all below | switching routing on |
| People | review of the Nepali texts, billing comparison, wording of the attribution | switching routing on for real workers |

## Settings

All in `.env.example`. A change needs a restart of all processes.

| Setting | Value |
|---|---|
| `GEOAPIFY_ROUTING_ENABLED` | `False` until the last step. **The switch that stops all sending** |
| `GEOAPIFY_ROUTING_API_KEY` | a key only for the backend. Never the `VITE_` key, which every visitor can read |
| `ROUTE_CACHE_HMAC_KEY` | at least 32 random characters, used for nothing else, the same in all processes. Not kept with database backups |
| `ROUTE_CREDITS_PER_DAY`, `ROUTE_VISITOR_CREDITS_PER_DAY` | 2000, and 200 of these. The second cannot be raised |
| `ROAD_MATCHING_ENABLED` | `False` by default. Changes the format of the answers for workers and visitors |
| `API_NUM_PROXIES` | see below |

**Proxy count.** The number of trusted proxies that add to `X-Forwarded-For`. `render.yaml` does not set it. With 0 behind a proxy,
all visitors share 5 searches a minute and 20 a day. Too high, and a client can invent addresses; the 200 credits then still
hold. To confirm it: from two networks, use up the limit in one, and check that the other still works; then send an invented
`X-Forwarded-For` from the first and check that it stays limited.

**Database connections.** The gate of the ledger needs PostgreSQL row locks. All processes must use the same database.

## Order

1. **Back up**, restore the backup into an empty database, compare the counts.
2. **Migrate** before the new code starts:

   | Migration | Effect |
   |---|---|
   | `profiles/0004` | column `transport_preference` with the default `unspecified`; table of consents |
   | `applications/0004` | table of commute confirmations |
   | `recommendations/0001` to `0009` | routing tables. 0006 is undone by 0007; 0008 deletes nothing in a new database |

   Nothing else changes. Rehearsed on 2026-12-27 on PostgreSQL from `bd88f48`, with made-up rows in all 35 tables: every old
   row, column, constraint and index stayed the same. The code of `bd88f48` also works on the new schema, so there
   is no hurry between this step and the next.
3. **Release backend and frontend together**, with both flags off. Check employer pages, consent and confirmations.
4. **Schedule** `python backend/manage.py prune_routes` once a day. Nothing else deletes old measurements and requests.
   It handles 1000 rows of each kind; use `--limit` if more expire in a day.
5. **Set the proxy count** and check it.
6. **Compare the bill:** the live evaluation expected about 22 credits. Compare with Geoapify's dashboard for that day. If Geoapify
   counts more, lower `ROUTE_CREDITS_PER_DAY` first. Map and address search of the browser may use the same account
   and are not in our ledger.
7. **Set key and secret, then** `GEOAPIFY_ROUTING_ENABLED=True` and `ROAD_MATCHING_ENABLED=True`. With only the second, everything
   works and all commutes are unknown: a good test of the pages without sending anything.
8. **Watch** the outcomes in `RouteRequest`, the credits of the last 24 hours, and rows without `finished_at`
   (a crash during a request; see `GEOAPIFY_ROUTING.md`).

## Consent

`POLICY_VERSION` is 3. No worker has agreed to anything before the rollout, so nothing is sent until they do. If the meaning of
`commute_consent_notice` changes, also in the review of its Nepali text, raise the version **before** workers are asked. All have to agree again after
every change of the version.

## Going back

| Problem | Do |
|---|---|
| Costs, wrong distances, privacy question | `GEOAPIFY_ROUTING_ENABLED=False`. Nothing is sent any more. Known distances are not shown either; jobs are |
| The new pages or format | also `ROAD_MATCHING_ENABLED=False`. Workers get straight lines again. Needs a frontend that supports both formats |
| The release as a whole | earlier backend and frontend together. **Leave the schema as it is** |

- **Avoid reversing the migrations.** It works (rehearsed), but deletes all consents, confirmations, ways of travelling and the
  ledger. Workers must then be asked again, and spent credits are forgotten.
- Earlier code does not know the new tables. While it runs on the new schema, deleting a worker, job or employer that has rows there
  fails with a database error, and jobs that move do not end confirmations. Do not delete such records until the new
  code runs again.
- Requests that were sent cannot be called back.

## Reviews by people

- **Nepali:** all new texts are drafts (`NEPALI_TERMINOLOGY.md`). First the two notices about places being sent to a company, and
  the notice about confirming a commute: people decide by them.
- **Attribution** and data handling: Geoapify's current terms.
- **Limits outside the Kathmandu valley** were only tested with made-up places.
