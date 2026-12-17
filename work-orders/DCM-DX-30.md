# DCM-DX-30 — Isolated test instance serves large static files completely

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: an app started with `run-dev --test-management` (isolated test instance, DCM-DX-6) serves every static file completely, so acceptance V rows can render the app.
- Expected outcome: a static file of several hundred kilobytes (a typical SPA bundle) arrives complete through the local proxy; the page renders. Today the instance cuts static files near 146000 bytes (curl exit 56, browser `ERR_CONNECTION_RESET`), the page stays blank and V rows cannot be verified (Cinevia CIN-UX-11, 2026-12-08, four runs including after a clean Docker and WSL restart; formerly WS-GOV-235 in webapps).
- Existing capabilities: the local proxy (`ThreadingHTTPServer`) and the relay pool to the backend container; size limits `MAX_BYTES` in the relay modules.

## Scope + non-goals
- The cause is diagnosed and named in Completion before the fix (proxy write path, relay framing over the container pipe, socket timeout or size limit).
- Responses up to the existing documented limits arrive complete; a response above a limit fails with a clear error, never a silent cut.
- Carried: none
- Non-goals: raising limits beyond what the fix needs; other `run-dev` modes; the acceptance runner in webapps (WS-GOV-229).

## Tier · precondition / gate
- Tier: 2. Defect fix in local test tooling, published as a patch release; no change to auth, data or defaults of consuming apps.
- Effort: 3/10.
- Consumers pick it up by reinstalling the global `run-dev` from the new release.

## Risks
- The proxy and relay also carry API requests of the isolated instance; a change in framing must not break them.
- A fix that only raises a buffer can move the cut instead of removing it.

## Required evidence
- **DCM-DX-30-T1** A test sends a response of at least 2 MB through proxy and relay and receives it byte for byte; a response above the limit yields an explicit error.
- **DCM-DX-30-T2** Live, once after the release and reinstall: an isolated instance of an app with a large SPA bundle (Cinevia or another joined app) serves the bundle complete and the start page renders.
- Existing test-management tests stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Proxy: `src/django_core_micha/test_management/local_proxy.py:119-158` (`Handler.handle_app`, timeout 30 s, `wfile.write`).
- Relay: `src/django_core_micha/test_management/relay_pool.py`, `src/django_core_micha/test_management/http_relay.py:10, 49, 102` (`MAX_BYTES`, framing over stdin and stdout), `src/django_core_micha/test_management/local_bridge.py:24, 56, 72` (`_MAX_BYTES`).
- Start: `src/django_core_micha/scripts/isolated_test_start.py`, `src/django_core_micha/scripts/run_dev.py`.
- Response check: `src/django_core_micha/test_management/relay_response.py`.
- Tests: `tests/test_test_management_http_relay.py`, `tests/test_test_management_persistent_relay.py`, `tests/test_test_management_bridge.py`, `tests/test_test_management_isolation.py`.
- Environment: Windows host, Docker Desktop with WSL, Python 3.14; `run-dev` installed as a global tool.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

One implementer dispatch in django-core-micha (`main`), then review, scoped tests, patch release and the T2 live check.

## Review routing

Tier 2 with new logic: `reviewer` lenses (requirements, engineering, tests), independent. No frontend, no security lens.

## Verification

`tests.py --wo DCM-DX-30 --select` after the last fix; T2 live after release and reinstall of `run-dev`.

## Register + commit

`land.py` for the landing; register row via `wo.py`.

## Gate record

2026-12-17 · Expertenchat local_155f2119 — split out of WS-GOV-229 (operator-approved collection, 2026-12-16) because the cause lies in this repository.

Gate #1 approved by the operator 2026-12-17 (Expertenchat local_155f2119, "Ja, beide übergeben"). Tier 2.

## Completion
2026-12-18 · Dropped as not reproducible, decided by the operator ("Ja, schliessen", Expertenchat local_155f2119). The Orchestrator (local_ed12b2b6) checked on run-dev 3.77.0: Cinevia (822 kB bundle, start page renders) and cockpit (1.9 MB bundle, parallel fetches) are complete in isolated instances; proxy and relay pass byte for byte up to 2 MB, stub and real `docker exec` pipe. The relay code has not changed since 3.48.1 and no size cut was found. The 2026-12-08 failures predate the 2026-12-15 reinstall; the likely cause is host state. No code change, no release. If it recurs, reopen this ID with the new evidence. Side finding moved to DCM-DX-31 (HEAD reports Content-Length 0).
