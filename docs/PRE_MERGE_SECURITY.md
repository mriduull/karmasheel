# Pre-merge security task: vulnerable dependencies

**Open. Resolve before merging `feature/intelligent-matching` into `main`.**

The base requirements have no known vulnerabilities (`pip-audit` and OSV, 2026-12-21). They had 79
findings in 5 packages. The audit stays enabled and nothing is ignored.

| Package | Was | Now | Status |
|---|---|---|---|
| Django | 6.0.8 | 6.0.11 | Done |
| djangorestframework | 3.17.1 | 3.18.3 | Done |
| PyJWT | 2.13.0 | 2.15.1 | Done |
| Pillow | 12.3.0 | 13.0.0 | Done |
| WeasyPrint | 69.0 | 70.0 | Done |
| brotli | 1.2.0, not pinned | 1.2.1 | Done; needed by WeasyPrint's fontTools |

## Still open

1. `requirements-embeddings.txt`: sentence-transformers 5.1.2 (1 advisory), transformers 4.57.6 (6)
   and torch 2.9.1 (4). CI does not audit this file, and `pip-audit` skips the CPU build of torch.
2. Frontend packages, and an `npm audit` step in CI.
3. SimpleJWT 5.5.1 returns 500 instead of 401 for a correctly signed refresh token without a `jti`
   claim. Creating one needs the signing key.
4. CI now installs Pango and fails if the WeasyPrint tests cannot run. Confirm on the first CI run.
5. The deployment blockers listed in `docs/DEPLOYMENT.md`.
