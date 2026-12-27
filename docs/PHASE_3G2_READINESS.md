# Phase 3G.2: ready for operation?

2026-12-27, branch `feature/road-routing`, from `394c475`. Made-up data and temporary databases only. Nothing was sent to a provider, deployed,
scheduled or changed in the primary installation. The rules are in [ROAD_ROUTING_ROLLOUT.md](ROAD_ROUTING_ROLLOUT.md); this page says what was
prepared and what a person still has to do.

| | Localhost (3G.3) | Production |
|---|---|---|
| Recovery | tool and procedure rehearsed | **open:** how to stop the backend, and a rehearsal with the backups of that host |
| Key and secret | **open:** a person makes both | **open** |
| Proxy count | 0 is right without a proxy | **open:** not known, see below |
| Pruning | by hand is enough | **open:** where it runs |
| Billing | **pending:** expected 167 requests and 77 credits, not seen yet | **pending** |
| Texts and attribution | not needed with made-up people | **open:** [ROAD_TEXT_REVIEW.md](ROAD_TEXT_REVIEW.md) |

**Ready for localhost does not mean ready for release.**

## 1. Recovery

`python manage.py reconcile_restored_database` compares the restored database with the damaged one. How to use it, and what it cannot know, is in
`ROAD_ROUTING_ROLLOUT.md`, section 4. The logic is in `accounts/recovery.py`.

**Rehearsal:** `python scripts/rehearse_recovery.py` (needs a local PostgreSQL login that may create databases; about 2 minutes). It makes a
backup with `pg_dump`, lets nine made-up workers and an employer change things, damages the database, restores the backup into a
new one, and looks at the result also through the API. All checks passed on PostgreSQL 16:

| Situation | Result |
|---|---|
| The source has everything | everything withdrawn, deleted, removed or blocked is so again; all others keep consent, place and confirmation; nothing open |
| Profiles of a worker and an employer were deleted and made again | with a trace: the restored ones are deleted, the accounts work. Without: blocked and open until a record says `profile_deleted` |
| A job was closed later | closed again, not public |
| An account and a job are missing without a trace | account blocked, job closed, both open. **The employer still finds the blocked worker in the list of applications**, so the backend stays closed |
| The table of accounts is lost | the whole backend stays closed; consents and places are reconciled anyway |
| No damaged database | no consent and no confirmation counts; all accounts and places are open |
| Only a complete record of a person | applied; nothing open; still opens nothing |
| The backup is older than road routing | refused before `migrate`; works after it |
| Wrong name, same database, other installation, a flag on, backend still connected | refused, nothing changed |

It also confirmed: a second run changes nothing, the source is never written, and a new `DJANGO_SECRET_KEY` ends old sessions.

The last run, for 3G.2-R1 on 2026-12-27, had 40 checks. It made 13 databases and left none.

**Corrected in 3G.2-R1**, after the independent review:

- A profile that was deleted and made again by the same account counted as the restored one. Now its ID and time of creation are
  compared. With the deletion in the history of the administration, or a record `profile_deleted`, the restored one is deleted. Without, the
  account is blocked and stays open, also if a record says `kept`.
- A job that was closed after the backup became active again. Now it is closed. A record `kept` for a missing job does not say whether it was closed
  later, so it stays open until the record says `active` or `closed`. No job is ever opened.

**Found by the rehearsal and corrected:** places were at first not removed for accounts that are still open. **Found while writing:** the media folder must be
restored *before* the tool runs, because the tool deletes the photos of deleted workers. The old order would have brought them back.

## 2. Settings

`.env.example` lists all of them. Check them with this command, which sends nothing and shows no key:

```bash
python manage.py check_routing_setup      # from backend/; --frontend <folder> if it is not ../frontend
```

It says `MISSING` for what prevents routing and `CONFIRM` for what only a person can know. It also refuses the public key of the frontend.
For this the **installed Vite of the frontend** loads its own configuration; nothing in Python interprets those files. The contract is limited on purpose:

| | |
|---|---|
| Examined | development (`vite`) and production (`vite build`), each with the mode and `NODE_ENV` of that command; with `--mode staging` also `vite build --mode staging`. The output names them |
| Where | the folder of `--frontend`, in the environment of the command, with and without what the `.env` of the backend adds |
| `MISSING` | one of these publishes the routing key, under any name |
| `ok` | all of these have another key, **and** you gave `--built-here`: you confirm that the frontend is built in that folder and environment |
| `UNVERIFIED` | everything else: no `--built-here`, no Node or Vite, no key, a config that cannot be loaded (a build needs `VITE_API_BASE_URL`) or that chooses another mode. A person has to compare |
| **Never examined** | modes that were not named, also if there are files for them; other places; a frontend that was already built; plugins that put a key into the code in another way |

Name every mode that is used for a build. Do not use `--built-here` if the host builds the frontend, as Render does. A
complete configuration with made-up values and both flags off passed on PostgreSQL.

| Setting | Primary `.env` now | Needed |
|---|---|---|
| `GEOAPIFY_ROUTING_API_KEY` | not set | a separate key from Geoapify. The one of the evaluation can be used if the owner agrees |
| `ROUTE_CACHE_HMAC_KEY` | not set | made new: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `GEOAPIFY_ROUTING_ENABLED`, `ROAD_MATCHING_ENABLED` | not set, so off | stay off until step 8 of section 6 |
| `API_NUM_PROXIES` | not set, so 0 | right for localhost |
| limits, cache times, timeout | not set | the defaults are the approved values: 2000 credits a day, 200 of these for visitors, 2 requests a second, 2 at once |

Values outside the limits stop Django at the start. Tried for the secret, visitor credits, daily credits, matrix size, timeout, requests at once and proxy count.

## 3. Proxy

| | |
|---|---|
| **Confirmed from the code** | With `API_NUM_PROXIES=0`, `X-Forwarded-For` is ignored and all visitors behind a proxy share one limit. With N, the Nth address from the right counts. `render.yaml` does not set it |
| **Confirmed from the code** | `render.yaml` starts 2 processes. The general limits count for each process; the road search limits and the credits are in the database and count for all |
| **Assumed, from [a](https://community.render.com/t/missing-x-forwarded-for-header-on-api-rewrites-to-backend/24481) [few](https://community.render.com/t/accessing-client-ips-in-a-node-express-app/36282) [posts](https://feedback.render.com/features/p/send-the-correct-xforwardedfor)** | Render adds to the header and does not remove what a client sent; there may be more than one hop |
| **Not known** | the number of hops, whether it is always the same, and whether single paths can be blocked at the host |

Do not guess the number. Ask the host, or measure it on a test service with the check in `ROAD_ROUTING_ROLLOUT.md`, "Proxy count". Until then leave
0: visitors then share 5 searches a minute, which is inconvenient but safe.

## 4. Daily pruning

```bash
python backend/manage.py prune_routes     # --limit N for more than 1000 rows of each kind
```

Checked on PostgreSQL with rows one minute before and after each time (`recommendations/test_routing_operations.py`):

| Rows | Deleted | Kept |
|---|---|---|
| Cached distances | expired | still valid |
| Requests in the ledger | ended more than 48 hours ago, also if never sent | newer ones; **those that may have been sent but never finished, for good** |
| Links of a worker to a distance | older than the cache time (7 days) | newer ones |
| Counted searches of visitors | older than 24 hours | newer ones |
| Consents and confirmations | never | all, also very old ones |

A second run deletes nothing. A backlog of 5 with `--limit 2` needs 3 runs. The output names only the first two kinds.

**Example, not active anywhere.** For a host with cron, at 03:17 every day, with the same environment as the backend:

```cron
17 3 * * * cd <installation> && <virtual environment>/bin/python backend/manage.py prune_routes >> <log file> 2>&1
```

A failed run is no danger: the next one deletes the rest, and expired rows are not used. Look at the log once a week. On Render, cron
jobs are a separate paid service, at least 1 US dollar a month ([prices](https://render.com/docs/cronjobs)). A person decides about that, or
runs the command by hand from a local machine, as for migrations.

## 5. Geoapify bill: to be compared by hand

**Not reconciled. Pending.** The baseline below was read from the dashboard by the owner before the evaluation. When they looked again
later, the dashboard did not show the evaluation yet.

| | Requests | Credits | Source |
|---|---|---|---|
| Before the evaluation | 150 | 55 | dashboard, reported by the owner |
| Evaluation | 17 | 22, estimated | our stored report |
| **Expected now** | **167** | **77** | sum |

**These totals hold only if nothing else used the account, and if both readings cover the same period.** Our ledger reserved 44
credits, as the most expensive case; that would give 99.

The evaluation, from its report (`~/karmasheel-evaluation/routing-live/report.json`): 2026-12-26, 20:17:22 to 20:17:54 UTC, which is
**2026-12-27, 02:02 in Nepal**. 8 single routes and 9 matrices (4 with 1 x 1 pair, 5 with 1 x 2), all HTTP 200; 22 pairs, all with a
route, none longer than 500 km, one credit each.

Fill in, with the dashboard open:

| | Value | By, date |
|---|---|---|
| Period that is shown, and its time zone. The same as for the baseline? | | |
| Date and time when the baseline was read | | |
| Project and key of the evaluation. Is it the same account as the map key of the frontend? | | |
| Requests in total (expected 167) | | |
| Credits in total (expected 77) | | |
| Of these: routing and route matrix, if shown separately (expected 17 requests, 22 credits) | | |
| Other use since the baseline (map, address search, other keys) | | |
| Plan and daily limit (expected: free, 3000 credits) | | |

| Reading, without other use | Then |
|---|---|
| still 150 and 55 | the evaluation is not shown. Look at another period, project or key, and later again. **Not a sign that it was free** |
| 167 and 77 | as expected |
| 167 and 78 to 99 | dearer than expected, but inside the reservation. Find out why, and correct the calculation |
| 167 and more than 99 | do not switch routing on. Correct the calculation and lower `ROUTE_CREDITS_PER_DAY` first |
| other requests than 167 | look for the other use. If it cannot be separated, or the periods differ, write "not comparable", and compare again after the first requests of step 11 below |

Do not repeat the evaluation for this.

## 6. Checklist for 3G.3, on localhost

Only after 3G.3 was ordered. The primary installation is at `bd88f48` on `feature/bilingual-support`, with the database `karmasheel_db` and no
routing tables. **`git merge --ff-only feature/road-routing` is possible; dependencies, taxonomy and `render.yaml` do not differ.**

**Before**

- [ ] A person confirms that the database has only made-up people. If not, texts and attribution must be approved first.
- [ ] A person has made the routing key and the secret and put them into the primary `.env`. Flags stay `False`. The routing key differs
      from the key of the frontend: `check_routing_setup --built-here` in the shell that starts the frontend, or compared by a person.
- [ ] Bill compared (section 5), or "not comparable" accepted by a person.

**Steps**

1. [ ] Write down the commit, and the counts of users, profiles, jobs, applications, ratings, skills (376), Nepali names (376) and aliases.
2. [ ] Stop backend and frontend. Check that nothing else is connected to the database.
3. [ ] Back up the database, the media folder, `.env`, `frontend/.env*` and `backend/var/embeddings_index`, readable only by you (commands in
       `INTEGRATION_ROLLOUT.md`). `.env` contains secrets: keep it apart from the dump.
4. [ ] **Test the backup:** restore it into a new empty database, compare the counts, run `migrate` there and
       `check_routing_setup` against it. Stop here if anything differs.
5. [ ] Bring in the code (`git merge --ff-only`). Backend and frontend together, never one alone.
6. [ ] `python manage.py migrate`: exactly 11 migrations (`profiles` 1, `applications` 1, `recommendations` 9). **Do not** run
       `seed_demo`, `seed_taxonomy` or `load_nepali_aliases`; nothing in the taxonomy changes.
7. [ ] **Index:** do not rebuild. `build_embedding_index --corpus local_skill --dry-run` must give the `corpus_content_hash` of the stored
       `metadata.json`.
8. [ ] **Start with both flags off.** Counts as in step 1; `/api/readiness/` ready, no `skipped the local_skill index` in the log. Then:
       login; browsing without distances; employer pages without km; consent; confirm a commute and withdraw it; a Nepali skill
       search; one CV in Nepali.
9. [ ] `ROAD_MATCHING_ENABLED=True` alone, restart: jobs are shown, all distances unknown, no row in `RouteRequest`.
10. [ ] `check_routing_setup` without `MISSING`. Then `GEOAPIFY_ROUTING_ENABLED=True`, restart. **From here requests cost credits:** a person
        says yes and sets a number first.
11. [ ] "Check both paths" of `ROAD_ROUTING_ROLLOUT.md`, with test accounts and public places. After each step compare the credits in
        `RouteRequest` with the expected ones, and at the end with the dashboard.
12. [ ] `prune_routes` once by hand: it must delete nothing of today.
13. [ ] Decide whether the flags stay on.

**Go back when**

| | Do |
|---|---|
| Counts differ or `migrate` fails (steps 4 to 6) | leave the new state for examination; restore into a **new** database and set `DB_NAME`; earlier code only if the data is made up |
| A page or an employer answer is wrong with the flags off | stop. The earlier code only with made-up data: it shows employers distances to homes |
| Distances or credits are wrong, or it is not clear what is sent | `GEOAPIFY_ROUTING_ENABLED=False`, restart. No data is lost |
| Data was damaged after people used it | `ROAD_ROUTING_ROLLOUT.md`, section 4, with the tool |

After the migration, earlier code cannot delete workers, employers or jobs that have rows in the new tables.

**Only for production, not part of 3G.3:** proxy count, scheduled pruning, a way to stop the backend with a notice, the Render database and
its backups, storage for photos, all approvals of texts and attribution, Geoapify's terms, places outside the Kathmandu valley.

## 7. Checks of this phase

| Run | Tests | Result |
|---|---|---|
| PostgreSQL: accounts with the recovery tool, pruning, settings | 136 | pass |
| PostgreSQL: route service, commute confirmations | 86 | pass |
| SQLite: accounts, pruning, settings, route service | 191 | pass, 10 skipped (need PostgreSQL) |
| Tests of the scripts | 83 | pass |
| Rehearsal on PostgreSQL | 35 checks | pass |

System checks pass with road matching off and on; no migration is missing and none was added. The full suites of 3G.1 were not repeated: existing
application code was not changed, only new files were added.

**3G.2-R1:** recovery and settings tests again, 52 on PostgreSQL (pass) and 52 on SQLite (pass, 1 skipped); scripts 83; rehearsal 40 checks. On
`a28da41` the new tests fail. System checks pass and no migration is missing. The other tests above were not repeated.

**3G.2-R2:** the frontend key is now resolved by Vite itself, because Python read some lines differently (a name in quotes). The tests need the
installed packages of the frontend, or `FRONTEND_NODE_MODULES` with their folder. **Without them 12 tests are skipped, also in the CI jobs of the
backend.** Checked with Vite 8.1.7.

**3G.2-R3:** the contract above. Before, production was resolved with the `NODE_ENV` of development, and further modes were guessed from the files in the
root folder, which misses another `envDir`. Now each command has its own defaults, and further modes must be named. This project's own
configuration was checked for both commands with made-up values.
