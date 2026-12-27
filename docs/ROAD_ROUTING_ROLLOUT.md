# Rollout of road distances

What is still needed before road distances can be used. The development installation has the code and the migrations since
2026-12-27, with both flags off ([PHASE_3G3_ROLLOUT.md](PHASE_3G3_ROLLOUT.md)). Nothing has been done on Render or with real workers. First follow [INTEGRATION_ROLLOUT.md](INTEGRATION_ROLLOUT.md) for everything before this.

## Who has to do what

| Area | Open | Blocks |
|---|---|---|
| Backend | nothing known | - |
| Frontend | nothing known; built in Phase 3F ([PHASE_3F_HANDOFF.md](PHASE_3F_HANDOFF.md)), verified with the backend in 3G.1. **Release it together with the backend**, also with the flags off | - |
| Recovery | the tool exists and was rehearsed locally in Phase 3G.2 ("Going back", section 4). Open: a rehearsal with the backups of the real host, and how to stop its backend | **any** production release |
| Deployment | proxy count, routing key, cache secret, pruning, all below | switching routing on |
| People | approval of texts and attribution ([ROAD_TEXT_REVIEW.md](ROAD_TEXT_REVIEW.md)) | switching routing on for real workers. The confirmation texts: **any** release |

## Settings

All in `.env.example`. A change needs a restart of all processes. `python manage.py check_routing_setup` says what is missing, without sending
anything or showing a key.

| Setting | Value |
|---|---|
| `GEOAPIFY_ROUTING_ENABLED` | `False` until the last step. **The switch that stops all routing requests of the backend** (not the map and address search of the browser) |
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

The results of the integrated verification are in [PHASE_3G1_VERIFICATION.md](PHASE_3G1_VERIFICATION.md). What was prepared for operation, and the
checklists for localhost, pruning and the bill, are in [PHASE_3G2_READINESS.md](PHASE_3G2_READINESS.md).

1. **Stop the backend and back up** the database and the media folder. Restore the backup into an empty database and compare the
   counts. Write down the commits of the backend and frontend that run (see "Going back").
2. **Migrate** before the new code starts:

   | Migration | Effect |
   |---|---|
   | `profiles/0004` | column `transport_preference` with the default `unspecified`; table of consents |
   | `applications/0004` | table of commute confirmations |
   | `recommendations/0001` to `0009` | routing tables. 0006 is undone by 0007; 0008 deletes nothing in a new database |

   Nothing else changes. Rehearsed on 2026-12-27 on PostgreSQL from `bd88f48`, with made-up rows in all 35 tables: every old
   row, column, constraint and index stayed the same. `bd88f48` also ran on the new schema there. That shows only that the
   schema is compatible. **It does not make that code acceptable for production** (see "Going back").
3. **Release backend and frontend together**, with both flags off. Check employer pages, consent and confirmations, and
   that browsing says road distances are not available and shows a list without a distance filter.
4. **Schedule** `python backend/manage.py prune_routes` once a day. Nothing else deletes old measurements and requests.
   It handles 1000 rows of each kind; use `--limit` if more expire in a day.
5. **Set the proxy count** and check it.
6. **Compare the bill:** done for the live evaluation and the live check of 3G.3. The dashboard shows 175 requests and 190 credits, as
   expected (`PHASE_3G3_ROLLOUT.md`, section 2). Compare again after the first real use. If Geoapify counts more, lower `ROUTE_CREDITS_PER_DAY` first. Map and address search of the browser may use the same account
   and are not in our ledger.
7. **Set key and secret, then** `GEOAPIFY_ROUTING_ENABLED=True` and `ROAD_MATCHING_ENABLED=True`. With only the second, everything
   works and all commutes are unknown: a good test of the pages without sending anything. Then check both paths below.
8. **Watch** the outcomes in `RouteRequest`, the credits of the last 24 hours, and rows without `finished_at`
   (a crash during a request; see `GEOAPIFY_ROUTING.md`).

## Two permissions to send a place

They are separate. Neither replaces the other, and neither has to do with the commute confirmation for an employer.

| | From the saved home | From an entered place |
|---|---|---|
| Used by | recommendations, advice, browsing with `max_distance_km` | `POST /api/jobs/browse/road/` |
| Who | signed-in workers | visitors and signed-in active workers. Employers are refused |
| Permission | saved consent to the **current** `POLICY_VERSION` (4), after `commute_consent_notice` | pressing the button beside `road_browse_notice`, for **that one search** |
| Stored | a row in `CommuteConsent`; can be withdrawn at any time | no consent and no place. Only a keyed fingerprint of the address, to limit searches |
| Checked by | the backend, before sending and again before a result is accepted | **the page.** The backend takes the request itself as the permission and cannot see whether the notice was shown |
| Without it | nothing is sent; jobs are shown with `no_consent` | the page does not send the request |
| Limit | the shared credits | 200 of these, 5 searches a minute and 20 a day for each address |

- **A worker without consent, or who has withdrawn it, can still search from an entered place.** The saved home is not used for that.
- **Agreeing needs a check of the saved location** (ROUTE-1C), because the old Nepali label could be read as the place where one wants to
  work. A backend with this refuses the agreement of an older frontend (400), so release both together. **Saving another
  address or place, or none, ends the agreement** in the same transaction, also from the admin. Going back to the earlier place does not
  restore it: the worker checks and agrees again. A check from before the change is refused too (`location_revision`). This needs the migration
  `profiles.0005`, which only adds a column with the value 0.
- **Do not change a worker's address, latitude or longitude directly in the database** (`QuerySet.update()`, `bulk_update()`, SQL, a data
  import or a repair script). That neither ends the agreement nor counts the change, so routing would use a place that the worker has not checked. Use the admin or
  `WorkerProfile.save()`. If a direct change cannot be avoided, turn `GEOAPIFY_ROUTING_ENABLED` off first, and end the active agreements of
  exactly these workers with `commute_consent.withdraw(worker)` in the same transaction. Never delete the records.
- **The maps of the profiles and the job form** contact Geoapify or OpenStreetMap from the browser only after the button below their
  notice. This does not depend on the two flags. Checked offline on 2026-12-27 on the three pages, in both languages, at 360 and 1280 px: no
  outside request before the button, and opening and closing changed no place.
- After the rollout nothing is sent for a saved home until its worker agrees. **Searches from an entered place can send at once**, also
  for visitors, as soon as both flags are on.
- If the meaning of `commute_consent_notice` changes, also in the review of its Nepali text, raise `POLICY_VERSION` **before** workers are
  asked. All have to agree again after every change of the version.
- `road_browse_notice` has no version, because nothing is kept: a new text counts from the next search. Both
  languages must be reviewed before the flags are turned on.

### Check both paths

With test accounts and public places, never a real home. Steps marked * send requests and cost credits: a person decides when.

**Saved home:**
1. Worker with location and way of travelling, without consent: `no_consent`, no new row in `RouteRequest`.
2. "I agree" cannot be pressed before the saved location is checked. Choose another place without saving, then save it: the check is asked for
   again both times. Then agree*: distances appear.
3. Withdraw: `no_consent` again, no new row, known distances are not shown.
4. Consent to an earlier version (in a test database): treated as no consent, and the page asks again.

**Entered place:**
1. Open the page, type a place, allow the browser's location: no request before the button is pressed. The notice is beside it, in both languages.
2. Visitor presses the button*: result, and no row in `CommuteConsent`.
3. Worker without consent, and one who has withdrawn it*: the same, and their consent has not changed.
4. Employer: 403 `workers_only`, and the page does not offer it.
5. The place is in no URL, no server log and no table.

## Going back

**The rule:** nothing that is started again may show employers what the accepted privacy rules forbid. Employers never see a
distance, a score that contains one, or a worker's travel radius, and cannot filter by distance. Going back must not undo a
worker's withdrawal either. Being offline for a while is better than breaking this rule.

Use the first of these that solves the problem.

| | When | Data |
|---|---|---|
| 1. Switch routing off | costs, wrong distances, doubt about what is sent | everything stays |
| 2. Compatible earlier release | a fault in the new code | everything stays |
| 3. Suspend what is affected | no compatible release, or not clear what is affected | everything stays |
| 4. Restore the database | data is damaged or lost | **everything written since the backup is lost** |
| 5. Reverse migrations | not a way of going back | **consents, confirmations and the ledger are deleted** |

### 1. Switch routing off

`GEOAPIFY_ROUTING_ENABLED=False` and restart all processes. This stops new routing requests for **both** paths. Known distances are not
shown either; jobs are. Consents stay and can be withdrawn. Requests that were already sent cannot be called back.

`ROAD_MATCHING_ENABLED=False` is a second, separate step, only if the new format itself is the problem. The recommendations and advice of
workers then use the older straight-line calculation, which must be labelled so. Browsing follows "When road browsing is off or
unavailable" in the handoff. Employer answers do not change with either flag.

### 2. Compatible earlier release

An earlier pair of backend and frontend is compatible only if all of this is true:

- It was accepted **as a pair**, and has run on the present schema.
- Its backend is `353368b` or a later accepted one, so the employer answers keep the rule above.
- Its frontend is from Phase 3F or later and knows both formats.
- Its consent notice has the present meaning and `POLICY_VERSION`.

**No such pair exists before the first release of Phase 3F.** Until a second one has been accepted, a fault is handled by 1 or 3 and
a corrected version. Write down the commits of every accepted pair, and return both together. Leave the schema as it is.

**`bd88f48`, the bilingual version before routing, is not a rollback target for production.** The same is true for everything
earlier, and for the commits of this branch before `353368b`, which were corrected later.

- `bd88f48` gives employers the straight-line distance to a worker's home (`distance_km`), scores that contain it and the travel radius, and lets
  them filter candidates by distance. With several jobs that can reveal where a worker lives.
- It does not know consents or confirmations: workers cannot withdraw them, and a job that moves does not end a
  confirmation. Deleting a worker, job or employer that has rows in the new tables fails with a database error.

It ran in the rehearsal with made-up data. Use it only there, or in development without real workers.

### 3. Suspend what is affected

There is no switch in the application for this. Block the paths at the proxy with a 503:

| Affected | Block |
|---|---|
| Road browsing or distances for workers | nothing: use 1 |
| What employers see of workers | `/api/recommendations/jobs/<id>/workers/`, `/api/jobs/<id>/candidates/`; if `commute` is wrong, also `/api/jobs/<id>/applications/` and `/api/applications/<id>/status/` |
| Confirmations | `POST /api/jobs/<id>/commute-confirmation/` |
| Not clear, or the proxy cannot block single paths | the whole backend, with a notice on the frontend |

**Keep withdrawing possible** if the backend runs: `DELETE` for the consent and for confirmations. Whether the host can block single paths
was not checked. Lift the block only after a corrected version has been accepted.

### 4. Restore the database

**Needed only if the data itself is wrong or lost:** damaged storage, a migration that failed half way and cannot be completed, or rows that were
wrongly changed or deleted and cannot be repaired. **Not** for a fault in the code, a wrong distance or an unwanted feature. If only a few rows are
affected, repair them with a reviewed correction instead.

**What happens to later writes.** Everything since the backup is gone: accounts, profiles, jobs, applications and their states, ratings, and
photos no longer match their files. Some losses are worse than missing rows:

| Lost since the backup | Effect |
|---|---|
| withdrawal of a consent | **the consent counts again** |
| withdrawal of a confirmation, or its end after a job moved | **employers see it again** |
| deleted accounts, removed locations | **they are back: employers see the worker again, and the place is used for matching again** |
| ended sessions | old refresh tokens can work again until they expire |
| routing requests | the ledger counts too few credits, so more than the limit can be spent |

**Procedure.** Rehearsed with made-up data on a local PostgreSQL ([PHASE_3G2_READINESS.md](PHASE_3G2_READINESS.md)), **not on Render or any other
host**. A named person decides, after the loss has been explained.

1. Stop the backend, and everything else that writes. Set both flags to `False`.
2. Back up the damaged database too, and keep it. It is the only source of the later writes.
3. Restore the backup into a **new, empty** database. Do not overwrite the damaged one. Compare the counts.
4. Bring its schema forward with `migrate`, to that of an accepted compatible release. Never fit the code to an old backup by
   starting `bd88f48`.
5. Restore the media folder of the same time. **Before the next step,** which deletes the photos of deleted workers again.
6. **Reconcile the later writes** with the tool, below.
7. End all sessions by changing `DJANGO_SECRET_KEY`, which signs the tokens. Everybody has to log in again. An old token could
   otherwise even open the account of somebody who gets the same number later.
8. **Decide what may open again.** A named person confirms in writing, for deleted accounts and for removed locations separately, that
   step 6 is complete for the whole time since the backup. **Whatever is not confirmed stays suspended**, for as long as it takes (table below).
   Then check the employer answers against the rule above, start with both flags off, and tell people what was lost.
9. Leave routing off until at least 24 hours after the last request that was sent, because the ledger counts the last 24 hours. The tool
   names the time, if the source has it. Compare with Geoapify's dashboard before switching it on. It also stays off while
   removed locations are not reconciled.

**The tool.** From `backend/`, with `DB_NAME` set to the restored database:

```bash
python manage.py reconcile_restored_database --source-name <damaged database>                             # only a report
python manage.py reconcile_restored_database --source-name <damaged database> --apply <restored database>
```

- **It only takes away.** A consent or confirmation counts only if the damaged database has the very same one, still valid. Deleted
  accounts are deleted again if the history of the administration or a record of a person shows the deletion. Accounts that are only missing are
  blocked. The same goes for profiles; one that was replaced by a new one of the same account does not count as the same. Removed or
  changed places are removed; jobs that moved get their later workplace, because that is public.
- **A job that was closed later is closed again. None is opened,** even if it is active in the damaged database: the tool names it.
- **It never opens anything.** Exit code 0 means: written or reported, no open item. 3: open items. 1: refused, nothing changed.
- It refuses to run with a flag on, before `migrate`, with the wrong name, and to write while others are connected.
- Damaged database on another server: `--source-from-env`, with the address in `RECOVERY_SOURCE_URL`. None at all: `--no-source`. If its last
  writes may be missing: `--assume-withdrawn`, so that no consent and no confirmation counts. The source is opened read-only.
- The output has only numbers of rows, no names or places. Keep it with the written decision.

**Records of a person** settle what the databases cannot show. A file for `--records`, with the numbers of users and jobs:

```json
{
  "accounts": {"12": "deleted", "15": "profile_deleted", "17": "kept"},
  "locations": {"17": "removed", "21": "kept"},
  "jobs": {"5": "deleted", "8": "closed", "9": "active"},
  "complete": ["accounts"]
}
```

`complete` counts only where the source has no readable table: it states that the file names **every** deletion and removal of this kind, for jobs also
**every closure**. Write down who said so and how they know. A job that is only "kept" stays open, because it may have been closed later. "Kept" against a deletion in the history stays open. An account that was blocked and turns out to be kept
must be activated in the administration by hand, and so must a job that was closed and should be active: the
application does not let employers reopen one. "Kept" does not settle a profile that was replaced; "profile_deleted" does.

| Not reconciled | Stays suspended |
|---|---|
| Deleted accounts | everything that shows, matches or logs in restored accounts. The application cannot tell which ones were deleted, so in practice **the whole backend**. Blocking an account is not enough: employers still find the worker in earlier applications |
| Removed locations | everything that uses or shows a saved location: both flags, and with them off also the recommendations and advice of workers (`/api/recommendations/jobs/`, `/api/recommendations/opportunities/`), browsing with an access token, and public jobs whose workplace may have been removed. If these cannot be blocked one by one, **the whole backend** |
| Withdrawals | nothing more, after step 6: what is not certain counts as withdrawn |

**What the tool cannot do. A person has to:**

- **Know until when the damaged database is complete.** A row that is there does not prove that nothing was removed after it was written. "No
  open item" is therefore no proof, and the confirmation of step 8 is always needed.
- **Tell people about other lost changes.** It does not bring back new accounts, jobs, applications, ratings and photos, nor changes of
  **passwords, phone numbers, availability, profile texts and states of applications**: an old password works again, a worker who took back an application appears
  as an applicant again, and one who stopped looking for work is listed again. If one of these matters, for example after a stolen password,
  settle it by hand before step 8.
- **Look at employers whose verification was taken back.** The tool names them and changes nothing.
- **Remove single people from single functions.** There is no switch for this. Only stopping the whole backend is confirmed.

### 5. Reversing migrations

**Not part of any routine.** It would delete:

- all consents **with their withdrawals**, so the record of what each worker agreed to
- all commute confirmations and ways of travelling
- the ledger, so credits that were spent are forgotten and could be spent again

It also gains nothing. The new schema only adds tables and one column, so it is in nobody's way, and the code that would fit the old
schema is not acceptable for production. Reversing was rehearsed with made-up data only; that shows that it works, not that it is safe.
If it ever seems necessary, treat it like a restoration: routing off, backend stopped, a tested backup, and a named person who
accepts the loss.

## Reviews by people

- **Nepali:** all new texts are drafts (`NEPALI_TERMINOLOGY.md`). First the two notices about places being sent to a company, and
  the notice about confirming a commute: people decide by them.
- **Attribution** and data handling: Geoapify's current terms.
- **Limits outside the Kathmandu valley** were only tested with made-up places.
