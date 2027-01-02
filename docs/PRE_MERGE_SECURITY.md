# Pre-merge security task: vulnerable dependencies

**Open. Resolve before merging `feature/intelligent-matching` into `main`.**

Checked with `pip-audit` and OSV on 2026-12-23, for the base install and with the optional E5
packages: one known advisory, in Pillow, accepted below. The base requirements had 79 findings in 5
packages. The audit stays enabled and ignores only that advisory. `npm audit` reports none for the
frontend; see below.

| Package | Was | Now | Status |
|---|---|---|---|
| Django | 6.0.8 | 6.0.11 | Done |
| djangorestframework | 3.17.1 | 3.18.3 | Done |
| PyJWT | 2.13.0 | 2.15.1 | Done |
| Pillow | 12.3.0 | 13.0.0 | Done |
| WeasyPrint | 69.0 | 70.0 | Done |
| sqlparse | 0.6.0 | 0.6.1 | Done; its final release, see "Still open" |
| brotli | 1.2.0, not pinned | 1.2.1 | Done; needed by WeasyPrint's fontTools |
| torch (optional) | 2.9.1 | 2.15.0 | Done |
| transformers (optional) | 4.57.6, not pinned | 5.27.1 | Done; 5.24.1 was tried and has CVE-2026-145808 |
| sentence-transformers (optional) | 5.1.2 | 6.3.0 | Done |

`constraints.txt` fixes every indirect dependency at the tested version.

## Accepted advisory: Pillow CVE-2026-137940

| | |
|---|---|
| Approved | 2026-12-22, temporary, for this advisory only (`GHSA-rr9w-vmjp-9cg9`) |
| Flaw | Integer division or modulo in `ImageMath` can crash the process on a crafted image |
| Fix | None. 13.0.0 is the newest release |

Why it is accepted:

- No use of `ImageMath` is found in the application or in any installed package. It was also not
  loaded in a process that normalized photos and rendered CVs with both PDF engines.
- Uploads are opened only as JPEG, PNG or WebP, and stored photos in CVs only as JPEG. The TIFF files
  named in the advisory are refused, also when renamed to `.jpg`.

### Conditions, checked on every audit

Until 2026-12-23 the audit only compared the package, version and advisory. Now
`scripts/audit_dependencies.py` refuses the exception, and fails, when any of these is true:

- The package, version or advisory differs from the approved one.
- OSV lists a fixed version, or a newer Pillow release on PyPI is not listed as affected. The advisory
  names only the last affected version, so waiting for a "fixed" entry alone could miss a fix.
- `scripts/imagemath_guard.py` finds a use of `ImageMath` or its compiled part, `_imagingmath`.
- The review deadline has passed; see below.
- The search is incomplete: a file or folder is unreadable, a file that names Pillow cannot be parsed,
  a package is an editable install, an archive is on the import path, or Pillow cannot be verified.

An audit service that fails also fails the audit.

The guard searches this repository and everything on Python's import path, Pillow included. In Python
code it finds imports, also renamed ones, attribute access, module names in text or byte strings, and PIL
modules chosen at run time, such as `import_module(f"PIL.{name}")`. In compiled libraries, `.pyc` and
`.pth` files it looks for the name. Comments, docstrings and sentences do not count. When in doubt, it
reports a use.

It leaves out only these, and no folder because of its name:

- **The guard itself, and Pillow's definition of the module:** `ImageMath.py` and the compiled
  `_imagingmath` library. They must be listed by the one installed Pillow, match its SHA-256
  checksums, and be identical to those of a reviewed official wheel; see below. The audit fails if Pillow
  is missing, installed twice or changed, or if another `PIL` is on the import path.
- **Separate virtual environments in the repository folder.** `pyvenv.cfg` is not enough: the folder must
  have an interpreter and `site-packages`, Git must track nothing in it, and it must not be the running
  environment. The audit prints each one. Folders on the import path are always searched in full.
- **A `__pycache__` file that is exactly what its source compiles to.** The source is searched instead.
  An outdated one that names `ImageMath` is reported; delete it if its source is clean.

**Trusted fingerprints.** A fabricated Pillow can bring its own files and a list of matching checksums. The
two files are therefore also compared with `scripts/pillow_fingerprints.json`, which holds their SHA-256
from the official wheel, with its URL and digest. The wheel was downloaded from PyPI on 2026-12-23 and its
digest compared with the one PyPI publishes before anything was read from it. No value comes from an
installed package, and nothing adds one automatically.

| Reviewed wheel of Pillow 13.0.0 | Used by |
|---|---|
| CPython 3.12, Linux x86_64 with glibc (`manylinux_2_27`/`2_28`) | Local environments, both audit jobs in CI |

`ImageMath.py` is the same in the ARM wheel that was compared, but the compiled library is not. Any other
Python version, system or processor, musl Linux, a build from source and any other Pillow version are
refused with a message that names the build. To add one, download its wheel from PyPI, compare its SHA-256
with the published one, take the two fingerprints from the wheel itself, and commit them with the
maintainer's review.

This only shows that the two files the search leaves out are Pillow's own. It is not a check of the whole
supply chain:

- Other files of Pillow, and other packages, are searched for `ImageMath` but not authenticated.
- PyPI, over HTTPS, is trusted for the wheel and its digest. Its signed build attestation was not verified.
- Someone who can change this repository, the audit, the Python that runs it, or files during the audit is
  out of scope.

**Limits.** This is a search of the code, not proof that `ImageMath` cannot run. It does not see:

- A module name that is fully computed, encoded, or read from data, a file or the network.
- Code that loads every module of a package, or that is downloaded or generated later.
- Files that are not Python, compiled or `.pth` files, such as scripts without an extension,
  notebooks and templates.
- The separate environments that it prints, and any environment other than the one that runs the audit.
  Render's build does not run the audit.

`pip-audit` in CI ignores the advisory without conditions, because it has no way to express them. The
guarded audit runs before it in both jobs, so a refused exception fails the job. `pip-audit` starts only
if the guarded audit and its own tests have passed. Running `pip-audit` alone is not enough.

When the exception is refused, upgrade Pillow or remove the use, then run the photo and CV tests. When
Pillow is fixed, delete the exception from `ACCEPTED` in the script and from `--ignore-vuln` in
`.github/workflows/ci.yml` (two jobs).

### Review deadline

| | |
|---|---|
| Last review | 2026-12-23 |
| Review deadline | 2027-01-22 |
| Longest interval | 30 days; the audit refuses a longer one |
| Reviewer | The designated human project maintainer |

Dates are UTC calendar dates, whatever the time zone of the machine:

| Date (UTC) | Audit |
|---|---|
| 2026-12-23 to 2027-01-15 | Accepts the exception |
| 2027-01-16 to 2027-01-22, the last 7 days | Accepts it with a warning, also shown on the GitHub run |
| From 2027-01-23 00:00 | Refuses it and fails |
| Before the review date, for example with a wrong clock | Refuses it and fails |

In Nepal the deadline passes at 05:45 on 2027-01-23. The dates are one more condition: valid dates never
make up for another condition that fails, and the audit reports every reason.

**Renewal is never automatic.** The maintainer must approve it explicitly. The renewal is its own
commit, which updates `reviewed`, `review_by` and `advisory_digest` in `ACCEPTED` and the table above.
Its message states who approved it, whether Pillow has a fix, and what was reassessed.

**Reassess before the deadline** in these cases:

- Before every production deployment. This is a manual step: nothing in the deployment checks it.
- When the advisory's severity, affected versions or description changes materially. The audit
  compares them with the reviewed text and warns about any change. It does not fail, because only the
  maintainer can judge whether a change is material.

## Auditing an environment

CI does this for the base install and for the install with the E5 packages:

```bash
python scripts/audit_dependencies.py
```

It checks every installed package with OSV, including pip and setuptools. `pip-audit` alone skips the
CPU build of torch, so both tools check it under its public version number. With the E5 packages it
takes about 40 to 70 seconds, mostly for the `ImageMath` search. Its tests need no network:

```bash
python -m unittest discover -s scripts
```

### In CI, also when application tests fail

Until 2026-12-23 a failed application test skipped the audits of its job. Now, in both backend jobs:

| Step | Runs if these steps succeeded |
|---|---|
| List the installed packages | Installation |
| Offline tests of the audit | Installation |
| OSV, with the guard | Installation, package list |
| `pip-audit`, which ignores the accepted advisory | Package list, offline tests, OSV, installation of `pip-audit` |
| Production settings and startup (`backend` only) | Installation |

Any failed step still fails its job, and nothing is skipped silently: a step is only skipped when one that
it needs failed, or when the run is cancelled. When OSV fails for any reason, also because the service is
down, `pip-audit` does not run, because nothing has then verified the exception that it applies.

A job that exceeds its time limit is cancelled, so tests that hang still prevent the audits.

`WorkflowTests` in `scripts/test_audit_dependencies.py` reads the conditions from `ci.yml` and follows them
through these cases. It simulates GitHub's rules and does not run the workflow.

It also fails when:

- A job is missing or gets a condition (`if` or `needs`). GitHub counts a skipped job as passed.
- The command of a security step in either backend job differs from the reviewed one. This covers
  `| cat`, `; true`, a missing `--strict` and a lower failure level in the production check.
- One of these steps gets another shell, or `continue-on-error`, `always()` or `||` appears.

This catches mistakes and simple weakenings, not every possible one. It does not see changes to the
actions, the runner, other files, or repository settings, and someone who can change the workflow can
change the tests too. Changes to `ci.yml` still need a review.

## Frontend packages

Fixed on 2026-12-22. `npm audit` had reported 10 vulnerable packages (1 critical, 5 high, 4 moderate),
3 of them in production dependencies. It now reports none, and no exception is approved.

| Package | Was | Now | Used in | Advisories resolved |
|---|---|---|---|---|
| react-router-dom, react-router | 7.18.2 | 7.18.5 | Browser | GHSA-2rq8-3rm6-2w8f, GHSA-qhgm-jj2j-75wj, GHSA-x8j4-g9rr-8j87, GHSA-mjj8-rxh9-q8f5, GHSA-7m2v-44vx-v55w, GHSA-8wpx-2pj4-ggvx |
| zod | 4.4.3 | 4.6.6 | Browser | GHSA-mrhx-c7xc-m3w5 |
| vite | 8.1.5 | 8.1.7 | Build | GHSA-p4f5-76q4-ffq7 (critical), GHSA-587h-7wmj-h5pm, GHSA-698v-4r3x-3vcv, GHSA-r825-w8mm-5pxw, GHSA-rq7h-c2jc-7f22, GHSA-9jrq-w75r-8gcw |
| vitest, @vitest/mocker | 4.1.10 | 4.1.12 | Tests | GHSA-82fw-gwwq-j7x9, GHSA-qxg6-89mg-rqv8 |
| undici | 7.29.0 | 7.30.5 | Tests, through jsdom | 18, the highest rated high |
| parse5 | 8.0.1 | 8.1.1 | Tests, through jsdom | GHSA-wp8c-jm64-5g84 |
| source-map-js | 1.2.1 | 1.3.0 | Build and tests, through postcss and jsdom | GHSA-68fv-2mgg-jv7q |
| postcss-selector-parser | 6.1.4 | 6.1.6 | Build, through tailwindcss | GHSA-rj75-hqrm-r3gf |

Only one was reachable in this application: a crafted link could freeze the visitor's own tab
(GHSA-x8j4-g9rr-8j87). The critical Vite flaw needs a dev server started with `--host`.

These upgrades also moved rolldown (1.1.5 to 1.1.8), the other `@vitest/*` packages (4.1.12) and
entities (8.0.0 to 9.0.0), and removed cssesc. Nothing else changed: React, TypeScript, Tailwind and
the application code are the same.

Checked with the new versions:

- All 344 tests pass, as before. Lint shows the same 2 warnings. Type-check and build pass.
- The JavaScript bundle grew from 801 kB to 823 kB (234 kB to 242 kB gzipped). CSS is unchanged.
- 18 browser checks pass on the production build and on the dev server, with synthetic data, AI
  disabled and no network: registration, login, guards, dashboards, profile forms, job browsing, job
  creation, navigation, and the skill assistant's confirmation and manual fallback.

CI runs two audits. Neither ignores anything, and both fail if the audit service cannot be reached:

- `npm audit --omit=dev --audit-level=low` fails on any advisory in a package shipped to the browser.
- `npm audit --audit-level=high` covers everything. It fails on high or critical, and prints the rest.

To roll back, revert the commit "fix(frontend): remediate dependency vulnerabilities and enforce CI
audits", then run `npm ci` in `frontend/`. This brings the advisories back and removes the CI audits.

## Fixed: job page crash for the job's owner

Fixed on 2026-12-22. `/jobs/<id>` crashed when the employer who owns the job opened it, with the old and
the new frontend packages. The API sends the owner a fuller response (`JobPostSerializer`), which
lacked `employer_verification_status`. The page needs it for the employer's badge.

- The owner's response now includes the stored status, read-only. It was the only missing field.
- `EmployerJobPost` in the frontend now extends `PublicJobPost`, and a backend test compares the two
  responses, so a field missing from only one of them fails a check.
- The page has no fallback for a missing status, so a future mismatch is not hidden.

Who can see a job did not change, and tests now cover it:

| Viewer | Active job | Closed job |
|---|---|---|
| Owner | Owner response | Owner response |
| Another employer, worker, visitor | Public fields only | 404 |

No response contains the employer's email, phone number or PAN/VAT number. If the organization name is
empty, the owner sees their own username as the employer name and everyone else sees "Employer". That
was already so.

Evidence: the new tests for the owner's response failed before the fix and pass after it. The tests for
access rules passed before and after. Browser checks with synthetic data and
no network covered all four viewers, an unverified owner, a closed job, a server error, and the owner's
links, edit and close actions.

## Fixed: server errors for invalid refresh tokens

Fixed on 2026-12-22. SimpleJWT 5.5.1 looks a refresh token up in the blacklist before it checks that the
token has an id, and reads `payload["jti"]` directly. A correctly signed token without `jti` raised
`KeyError`, which the view does not treat as a token error, so the refresh and logout endpoints returned
500. The tests found more cases:

| Refresh token | Before | Now |
|---|---|---|
| `jti` missing, or text the database cannot encode | 500 | 401 |
| `jti` empty, blank, over 255 characters, or with a NUL character | Accepted on SQLite | 401 |
| `user_id` malformed | 500 | 401 |
| Valid, but the account was deleted | 500 | 401, the same answer as for a disabled account |

Only the last case can happen without the signing key.

- `ValidatedRefreshToken` in `accounts/tokens.py` checks both claims before any query, then runs all of
  SimpleJWT's own checks. The refresh and logout endpoints use it. Library files are untouched. The
  `user_id` check was incomplete at first; see the next section.
- Only `User.DoesNotExist` is caught. A test confirms that unrelated errors are still a 500.
- Refresh answers 401 with SimpleJWT's usual `detail` and `code`. Logout still answers 400 for an
  invalid token. For a malformed `user_id` it used to answer 403.
- Refresh token rotation is still off. It was also tested switched on.

Evidence: the tests for these cases in `accounts/test_token_security.py` failed before the fix on
SQLite, and pass after it on SQLite and PostgreSQL. The same file covers valid, expired, wrongly signed, malformed, blacklisted and
access tokens sent to the refresh endpoint.

## Fixed: signed tokens with malformed claims

Fixed on 2026-12-22. Every case below needs a token signed with the server's key, so none can be used
by an outsider. All were reproduced on SQLite and PostgreSQL, except the expiry cases, which were
reproduced on SQLite only.

| Claim in a signed token | Protected endpoints before | Refresh before |
|---|---|---|
| `user_id` is text that is not a number, empty, a list, an object or NaN | 500 | 401 |
| `user_id` is infinity | 500 | 500, also on logout |
| `user_id` is `true` | Signed in as user 1 | New access token |
| `user_id` is a fraction such as 42.9 | Signed in as user 42 | New access token |
| `user_id` is a variant such as `" 42 "`, `"+42"`, `"042"`, `"4_2"` or non-ASCII digits | Signed in as user 42 | New access token |
| `user_id` is missing, null, `false` or 0 | 401 | New access token, which no endpoint accepts |
| `exp` is text, or beyond the range of dates | 500 | 500 |

All of these are now 401 (400 on logout). SimpleJWT passed the claims to Django and `datetime`
unchecked, and Django converts lookup values. The first refresh check used the same conversion, so it
missed the converted values and infinity.

- Both token types share `ClaimChecksMixin` in `accounts/tokens.py`. `user_id` must be a whole number
  from 1 to 2^63 - 1, written as SimpleJWT writes it: digits as text, or an integer as in older releases.
- `SIMPLE_JWT["AUTH_TOKEN_CLASSES"]` makes `JWTAuthentication` use the checked access token. Signature,
  expiry, token type, disabled and unknown user checks are still SimpleJWT's own.
- Database and other errors during the user lookup are still a 500, and a test confirms it.

Not a defect: `jti` in an access token is not used in any query, so only its presence is checked.

Evidence: the tests in `UserIdClaimTests` failed before the fix (72 cases) and pass after it, on SQLite
and PostgreSQL.

## Fixed: two timing-sensitive frontend tests

Fixed on 2026-12-23, in test code only. No application defect was found. The tests are "auto-selects
category and subcategory from employer-entered skills" (`JobForm.test.tsx`) and "renders the username
and organization name" (employer `Dashboard.test.tsx`).

**Cause.** Each test put a whole chain of work inside one Testing Library wait, which has a fixed limit
of 1,000 ms of real time:

- Dashboard: the first `getComputedStyle` call in a test file makes jsdom parse its built-in style
  sheet, which took 580 to 710 ms. Role queries need it, so the first `findByRole` paid for it while the
  mocked response waited.
- JobForm: the form's 350 ms delay, the category request, a render, the subcategory request and another
  render. This took 820 to 930 ms on an idle machine.

**Change.**

- `src/test/setup.ts` makes that first `getComputedStyle` call before the tests of each file.
- `watchForResponse()` in `src/test/utils.tsx` waits for a mocked response itself, not for a time limit.
  Only the render after it is still under the 1,000 ms limit. If no response comes, the test fails at
  the existing 15 s test timeout.
- When a test ends, passed or failed, the helper removes its listener and rejects a wait that is still
  open. `src/test/utils.test.tsx` checks this after a pass, a timeout and an early failure, including a
  late response in the next test. An earlier draft without this cleanup fails two of those checks.
- All assertions are kept, and JobForm has one more. No sleeps, retries, skips or longer timeouts.

**Evidence.** Failed runs, with the two tests always run at the same time, on 8 cores:

| Load | Original Dashboard | Original JobForm | Fixed Dashboard | Fixed JobForm |
|---|---|---|---|---|
| None added | 0 of 15 | 0 of 15 | 0 of 15 | 0 of 15 |
| 4 busy processes | 0 of 15 | 0 of 15 | 0 of 15 | 0 of 15 |
| 8 busy processes | 6 of 10 | 6 of 10 | 0 of 10 | 0 of 10 |

Only the last row shows a difference. All 12 failures were the original symptom. An interrupted
comparison the day before is not counted, because the helper changed afterwards; in it, the original
tests also failed 4 of 30 runs without added load.

Five deliberate faults in a copy of the application each failed on the matching assertion: organization
name missing, username missing, category not set, subcategory not set, and message missing. The full
suite passed twice with the CI configuration (358 tests, 2 of them meant to fail), and lint and
TypeScript are clean.

A machine slow enough to need over 1,000 ms for one render could still fail these tests.

## Fixed: unused photo files after a rollback

Fixed on 2026-12-23. A new photo is written to disk while its profile is being saved. When a
surrounding transaction rolled back, the database kept the old photo but the new file stayed. Old
photos were not lost this way. Django runs code after a commit but not after a rollback, so the model
cannot do this cleanup alone.

| Where photos are written | Before | Now |
|---|---|---|
| Worker profile API | Correct: the save was its own transaction | Same, and refuses to run inside another transaction |
| Django admin | Cleaned up after an exception, not after a rollback without one | Both |
| `normalize_profile_photos --apply` | No cleanup if its transaction failed | Cleaned up |

No other application code saves a photo. The demo data commands create profiles without one.

- The API relies on `WorkerProfile.save()`. The admin and the command use
  `discard_rolled_back_photos()` in `profiles/photo_storage.py`, which runs the transaction itself. If it
  rolls back, each photo written inside it that no profile refers to is deleted. This includes
  rolled-back savepoints.
- All three must be outside every other transaction, because a caller could still roll back later.
  Django's `durable` check enforces this with a `RuntimeError`, before anything is written. Setting
  `ATOMIC_REQUESTS` would therefore make worker profile writes fail clearly.

### When a commit gets no answer

If the connection is lost during a commit, the change may have been saved, and may become visible only
later. Asking the database is then not enough: the first version of this fix could delete a photo that a
profile was about to use. Now, if a commit fails for any reason other than a violated constraint, both the
new and the old photo are kept and the new file's name is logged as an error. The cost is that a real
rollback at that moment, such as a serialization failure, leaves an unused file.

Checking for references and deleting the file are still two steps. In the application's own code no other
transaction can add a reference in between: each upload gets a random name that only its own save writes,
and a save that waits for the row lock reads the current name again instead of writing back an old one.

### Evidence

The final photo storage tests, run on the code before the uncertain-commit fix, had 7 failures on SQLite
and 8 on PostgreSQL, counting each variant. All pass now. The `profiles` tests, which include photos and
CVs, pass on SQLite (211, 4 of them skipped because they need PostgreSQL or row locks) and on isolated
PostgreSQL 16 (211, none skipped).

- **Real PostgreSQL:** two concurrent replacements, a replacement that rolls back during another one, and
  an outdated save that waits for the row lock. These three passed five more times. In a fourth test the
  server ends the session just before the commit.
- **Simulated:** a commit that succeeds, or becomes visible only later, although the application got an
  error. The tests replace Django's `commit()`, because this timing cannot be forced reliably.

### Limits

A photo **can be lost** while a profile refers to it if code outside these paths:

- gives the same file name to several profiles, or writes a name with a queryset update,
  `bulk_update()` or SQL while its file is being removed;
- deletes or replaces files in the storage directly.

An **unused file can remain** after:

- a commit without an answer, as above;
- a write that fails halfway, for example on a full disk. The storage has not reported the file's name
  yet, so nothing can remove it. This is possible through the API;
- a process that is killed between writing the file and the cleanup, or a cleanup that fails;
- a rollback of a photo saved with `profile.profile_photo.save()`, `bulk_create()` or directly in the
  storage. These bypass `WorkerProfile.save()`. No application code uses them for photos;
- a rollback of a transaction that does not use `discard_rolled_back_photos()`, such as in a shell or a
  future command, or with autocommit turned off. The model cannot detect this. A test records it.

`python manage.py normalize_profile_photos` lists unused files. It does not delete them.

## Full verification on 2026-12-23

Commit `2e09525`, with nine local commits ahead of origin. Python 3.12.3, Node 24.18.0 (CI uses 22),
npm 11.16.0. **Everything passed except the backend dependency audit**, which found an advisory
published the day before: sqlparse 0.6.0, CVE-2026-112307 (GHSA-xmww-55xg-h3vc), moderate, fixed in
0.6.1. sqlparse was then upgraded, and every backend check below was repeated with 0.6.1. The frontend
did not change, so its results are from the first run.

| Check | Result |
|---|---|
| Backend tests, SQLite | 940 run: 939 passed, 1 skipped (needs row locks, which SQLite lacks) |
| Backend tests, isolated PostgreSQL 16 | 940 run, 940 passed, including the row-lock test |
| System check, migration drift | Clean on both databases |
| Migrations on an empty PostgreSQL database | All 43 applied, none pending |
| Installed Python packages | Both environments match the pinned versions (92 with E5, 57 base); `pip check` is clean |
| `scripts/audit_dependencies.py`, `pip-audit` | Failed on sqlparse 0.6.0. Pass with 0.6.1 in both environments; the accepted Pillow advisory is the only finding |
| `npm audit`, production and all packages | 0 vulnerabilities; the lockfile matches `package.json` |
| Frontend tests, CI configuration | 358 of 358, 2 of them meant to fail; the synchronization and cleanup tests pass |
| Lint, TypeScript, production build | No errors, the same 2 lint warnings |

- The backend suites were split by app, with the E5 packages installed. The counts equal Django's own
  test discovery. The CV PDF tools were required, not optional.
- Startup was checked from a clean checkout without `.env`, against the isolated database. Health,
  readiness, login, a protected endpoint, category inference and recommendations work under Gunicorn
  in production mode, with the base install, with E5 enabled, and with E5 enabled but not installed.
  They also work under `runserver`. Readiness returns 503 when the database is unreachable.
- `NLP_ENABLED`, `GEMINI_NLP_ENABLED` and `EMBEDDINGS_ENABLED` are off by default, and no AI library is
  imported at startup.
- Offline, the real E5 model reproduces the stored vectors and earlier rankings for 39 queries, apart
  from the order of ties. Model and index checksums are unchanged.
- A guard in every backend test and server process blocked and logged connections that leave the
  machine. There were none.
- The development database has the same schema and rows as before. It was only read.
- The sqlparse flaw was not reachable: it is in the PHP output format, which neither this project,
  Django nor narwhals (an E5 dependency) uses. The wheel matches the hash on PyPI, the code changes
  between the versions were reviewed, and no other package changed. The base environment was a new
  install from the pinned files.
- The nine commits contain no value from `.env`, no personal data, no generated files and no
  migrations. The tokens and passwords in tests are synthetic. The only deployment change is that
  `render.yaml` installs with `constraints.txt`.

## Still open

1. **sqlparse has no maintainer.** Its author states that 0.6.1 is the final release, without further
   security fixes. Django requires it, so it cannot be removed here. Watch for a Django release that
   replaces it. The audits will report any new advisory.
2. Pillow CVE-2026-137940, accepted temporarily; see above. Still no fix on 2026-12-23: 13.0.0 is the
   newest release, and no use of `ImageMath` is found. The maintainer must
   review the exception by 2027-01-22.
3. CI now installs Pango and fails if the WeasyPrint tests cannot run. Confirm on the first CI
   run, together with the dependency audits.
4. The deployment blockers listed in `docs/DEPLOYMENT.md`.
