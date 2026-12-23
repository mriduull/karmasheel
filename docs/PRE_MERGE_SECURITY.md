# Pre-merge security task: vulnerable dependencies

**Open. Resolve before merging `feature/intelligent-matching` into `main`.**

CI's `pip-audit` step fails for the base requirements: 79 known vulnerabilities in 5 packages (run
50788683362, commit `2a5fd53`, 2026-12-21). The step also failed on the earlier commit `7a68ce0`.
The audit stays enabled and nothing is ignored.

| Package | Pinned | Findings | Lowest version listed as fixing all with a known fix |
|---|---|---|---|
| Pillow | 12.3.0 | 42 | 13.0.0 (major) |
| Django | 6.0.8 | 15 | 6.0.11 |
| PyJWT | 2.13.0 | 15 | 2.15.0; `PYSEC-2026-4146` lists no fix |
| djangorestframework | 3.17.1 | 5 | 3.18.2 |
| WeasyPrint | 69.0 | 2 | 70.0 (major) |

To do:

1. Upgrade in a separate change, starting with Django, DRF and PyJWT.
2. Check Pillow and WeasyPrint for breaking changes; they affect profile photos and CV export.
3. Assess whether `PYSEC-2026-4146` applies to how the project uses PyJWT.
4. Run the full backend suite, `pip check` and `pip-audit`.
5. Audit `requirements-embeddings.txt` too; CI does not cover it yet.

The later steps of the `backend` CI job (production settings and WSGI smoke test) do not run while
the audit fails.
