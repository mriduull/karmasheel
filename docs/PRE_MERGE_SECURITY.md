# Pre-merge security task: vulnerable dependencies

**Open. Resolve before merging `feature/intelligent-matching` into `main`.**

Checked with `pip-audit` and OSV on 2026-12-22, for the base install and with the optional E5
packages: one known advisory, in Pillow, accepted below. The base requirements had 79 findings in 5
packages. The audit stays enabled and ignores only that advisory.

| Package | Was | Now | Status |
|---|---|---|---|
| Django | 6.0.8 | 6.0.11 | Done |
| djangorestframework | 3.17.1 | 3.18.3 | Done |
| PyJWT | 2.13.0 | 2.15.1 | Done |
| Pillow | 12.3.0 | 13.0.0 | Done |
| WeasyPrint | 69.0 | 70.0 | Done |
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

Why it cannot be reached:

- No application code and no other installed package imports `ImageMath`. It was not loaded in a
  process that normalized photos and rendered CVs with both PDF engines.
- Uploads are opened only as JPEG, PNG or WebP, and stored photos in CVs only as JPEG. The TIFF files
  named in the advisory are refused, also when renamed to `.jpg`.

Remove the exception when any of these happens:

- Pillow publishes a fix. Upgrade, then run the photo and CV tests.
- Any code or dependency starts to use `ImageMath`.

It is listed twice: `ACCEPTED` in `scripts/audit_dependencies.py`, and `--ignore-vuln` in
`.github/workflows/ci.yml` (two jobs). The script prints the finding on every run and fails once OSV
lists a fixed version.

## Auditing an environment

CI does this for the base install and for the install with the E5 packages:

```bash
python scripts/audit_dependencies.py
```

It checks every installed package with OSV, including pip and setuptools. `pip-audit` alone skips the
CPU build of torch, so both tools check it under its public version number.

## Still open

1. Pillow CVE-2026-137940, accepted temporarily; see above.
2. Frontend packages, and an `npm audit` step in CI.
3. SimpleJWT 5.5.1 returns 500 instead of 401 for a correctly signed refresh token without a `jti`
   claim. Creating one needs the signing key.
4. CI now installs Pango and fails if the WeasyPrint tests cannot run. Confirm on the first CI run.
5. The deployment blockers listed in `docs/DEPLOYMENT.md`.
