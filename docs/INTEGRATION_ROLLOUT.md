# Integration rollout

How to bring the merged teammate work (`integration/teammates`) into an existing database, and what is
still open. The steps were rehearsed on a copy of the development database on 2026-12-26. They have
not been run on the development database or on Render.

## What changes

| | Before | After |
|---|---|---|
| Categories | 12 | 15 |
| Subcategories | 53 | 61 |
| Skills | 330 | 376 |
| Aliases | 436 | 536 |

The "before" counts are those of the development database. It lacked Electrical Safety and ten aliases
that the taxonomy file already had, so 46 skills and 100 aliases are created there.

- **Migration:** `taxonomy/0006_normalize_taxonomy_labels`. It cleans label spacing and adds
  case-insensitive uniqueness. If labels conflict it stops, lists their IDs and changes nothing. In the
  rehearsal it changed no rows. It is reversible.
- **Seeding:** `seed_taxonomy` adds the new entries. In the rehearsal all existing rows, IDs, ESCO
  mappings, worker skills, job skills, applications and ratings stayed the same, and a second run
  changed nothing.
- **Local embedding index:** must be rebuilt after seeding. Until then semantic retrieval skips local
  skills and uses ESCO only.
- **ESCO indexes:** reused as they are. Their content hashes and IDs match. Do not rebuild them.
- **Dependencies:** none changed.

### Registration API

This breaks clients that register with the old request.

- `full_name` is required. A request without it gets HTTP 400.
- `username` in the request is ignored. The server creates an internal `account-<uuid>` name.
- Login still sends the identifier in the `username` field. It accepts an existing username or a phone
  number. An exact username wins.
- Existing accounts keep their usernames and passwords.
- `/api/auth/me/` also returns `full_name` and `display_name`.

Release the backend and frontend together.

## Rollout

For the development installation. Run from `backend/` with the installation's virtual environment.
Use the same order elsewhere, with that environment's own backup tools.

1. **Record the starting point.** Note the commit, and the counts of users, profiles, jobs,
   applications, ratings, skills and aliases.
2. **Stop the backend,** so that nothing is written after the backup.
3. **Back up,** into a folder that only you can read. The dump contains personal data.

   ```bash
   umask 077
   mkdir -p ~/karmasheel-backup
   pg_dump -h <host> -U <user> -Fc --no-owner -f ~/karmasheel-backup/before.dump <database>
   cp -r var/embeddings_index/local_skill ~/karmasheel-backup/local_skill
   ```

   Also copy the media folder. Restore the dump into a new, empty database and compare the counts. A
   backup that has not been restored is not verified.
4. **Update the code** to the approved commit.
5. **Check the target.** This must print the intended database:

   ```bash
   python manage.py shell -c "from django.db import connection as c; print(c.settings_dict['HOST'], c.settings_dict['NAME'])"
   ```

6. **Migrate and seed.** The second seeding must report 0 created and 0 updated.

   ```bash
   python manage.py migrate --noinput
   python manage.py seed_taxonomy
   python manage.py seed_taxonomy
   ```

7. **Rebuild the local index** (about one minute). Files are replaced atomically.

   ```bash
   HF_HUB_OFFLINE=1 python manage.py build_embedding_index --corpus local_skill
   python manage.py build_embedding_index --corpus local_skill --dry-run
   ```

   The `corpus_content_hash` from the second command must equal the one in
   `var/embeddings_index/local_skill/metadata.json`. Expect 912 passages and 376 concepts.
8. **Start the backend and frontend, then verify:**
   - `/api/readiness/` returns 200, and `semantic` goes from `loading` to `ready` (about 45 seconds).
     `ready` alone is not enough, because the ESCO index alone also gives it. The log must not contain
     `Semantic retrieval skipped the local_skill index`.
   - The counts match the table above, and the other counts from step 1 are unchanged.
   - An existing user can log in with a username and with a phone number.
   - In a worker profile, "wiring ghar" offers House Wiring, and a saved skill is still there after a reload.

Never run `seed_demo` as part of a rollout.

### On Render

E5 is not installed there, so skip step 7. Migrations and seeding are run by hand from a local machine.
Set `API_NUM_PROXIES` first, and settle the database question below.

## Rollback

Only for this integration, before road distances are released. Afterwards use "Going back" in
[ROAD_ROUTING_ROLLOUT.md](ROAD_ROUTING_ROLLOUT.md): the earlier commits show employers distances to workers' homes.

Choose by whether data written since the backup matters.

- **Nothing to keep:** stop the backend. Restore `before.dump` into a new, empty database and point
  `DB_NAME` at it. Restore the saved `local_skill` index and media, return to the earlier commit, and start.
  Keep the failed database until the cause is known.
- **New data to keep:** return to the earlier commit and keep the database. The added skills are
  ordinary rows, and people may already have chosen them, so do not delete them. If needed, undo the
  new constraints with `python manage.py migrate taxonomy 0005` **before** switching the code. Then
  rebuild the local index, because the saved one no longer matches. This path was not rehearsed as a
  whole; only the reverse migration was.

Return the backend and frontend together, because the registration request differs. Accounts created
since the rollout can then log in only with their internal username, not with a phone number.

## Production settings

`API_NUM_PROXIES` must be set to the number of trusted proxies that write `X-Forwarded-For`. The
default, 0, makes all anonymous visitors behind the proxy share one request limit. Too high a value
lets clients choose their own address and avoid the limits. `render.yaml` does not set it: confirm the
number for the host first. The limits are listed in [DEPLOYMENT.md](DEPLOYMENT.md).

## Open decisions

1. **Release blocker: workers' home locations can be inferred** from the distances and scores that
   employers see. See [DEPLOYMENT.md](DEPLOYMENT.md#open-deployment-blockers), item 5.
2. **Render database.** `main` has a `render.yaml` that uses a separately managed database and a
   recovery guide. This branch keeps the verified version, in which the Blueprint creates the database.
   Confirm which arrangement is in use before a Blueprint sync or a merge into `main`.
3. **Proposal PDF.** `main` deleted `7 8 5 proposal Final.pdf`. This branch keeps it until the
   deletion is confirmed as intended.
4. **Taxonomy wording,** for a fluent Nepali speaker to decide. Nothing was changed.

   | Entry | Question |
   |---|---|
   | "ghans katne" → Lawn Mowing | Often means cutting fodder, which is now a separate skill |
   | "dhal kholne" → Drain Unclogging | "dhal" can also be read as lentils |
   | "animal fodder chopping" → Livestock Fodder Cutting | Chopping and cutting are different tasks |
   | Dairy Cattle Milking | Has a cow alias but none for buffalo |
   | Home Appliance Repair, and HVAC & Refrigeration Support | Appliance work is split between them |
   | "tank cleaning" | Fuzzy-matches Stain Removal (89%), not Water Tank Cleaning. Not new |

## Known limitations

- **Live AI:** the integrated code was checked with scripted provider answers only, not with Groq or Gemini.
- **Retrieval:** on 36 annotated queries, top-3 results are unchanged (89% original wording, 100%
  English). First place for the English wording fell from 92% to 83%, all from the phrase
  "fit water pipes", where Water Purifier Installation now ranks above Pipe Fitting. The set is
  small and was used during development.
- **Devanagari:** some new skills are found poorly from Nepali script alone, such as "गाई दुहुने". They
  have no Devanagari aliases.
- **Wrong provider answers** can still be offered for confirmation, such as Arc Welding for
  "welding". A person must confirm every skill.
- **"wiring at house"** matches House Wiring in the skill box, but text analysis refuses it, because "at
  house" is read as a place.
- **Phone navigation:** the five bottom tabs are crowded at 375 px and do not include Profile, CV or
  Ratings. This is not new. Some page links lead to the profile.
- **Text analysis** is limited to 6 requests per minute per user, also in development.
- **Pillow exception:** must be reviewed by 2027-01-22. See [PRE_MERGE_SECURITY.md](PRE_MERGE_SECURITY.md).
- **Render:** photos are not kept and Nepali CVs cannot be downloaded as PDF. See [DEPLOYMENT.md](DEPLOYMENT.md).
