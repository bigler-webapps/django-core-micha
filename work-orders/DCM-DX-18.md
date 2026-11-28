# DCM-DX-18 · Local test-management relay serves a large single-page app

## A. Envelope

Target: `django-core-micha` (main). Tier 3: a change inside shared-core that touches the isolation checks and the relay of the local test-management instance.

### Goal and expected outcome

- Goal: a browser reaches the isolated local test instance through the relay quickly enough that acceptance runs of apps with a large single-page bundle pass on their own merit.
- Expected outcome:
  - a page with about 45 static chunks and a 2.4 MB bundle loads through the relay within the runner's normal timeouts;
  - a burst of 120 simultaneous connections is accepted and answered, none refused;
  - the relay prints `READY <port>` reliably within the launcher's wait, also when another Docker workload runs;
  - the time per proxied request, split into validation and relay, is measured before and after and recorded in the Completion;
  - a release that both global `run-dev` installations run;
  - Gustav's GUS-UX-25 F1 and F2 no longer fail on the relay, and hram's HRAM-CI-26 F1 and F2 still pass.

### Why

- History: this WO was dropped on 2026-11-22 because the refusals then came from a global `run-dev` still on 3.40.0; after the update to 3.41.4, hram F1/F2 passed (HRAM-CI-26, hram@6c81ca3c).
- The relay code is unchanged since DCM-DX-17 (3.41.3); the repo is at 3.47.0. Per request, `src/django_core_micha/test_management/local_proxy.py:105-113` still runs:
  - `consumer()`, `project_instance()` and `validate_compose_file()`;
  - three `docker inspect` calls (`_runtime_snapshot`, line 42);
  - one new `docker compose exec ... http_relay` process, plus `compose_env()`, which runs `consumer()` again.
- Gustav fails on it repeatedly, independent of the application:
  - GUS-PRT-4 (3.42.0, 2026-11-26): requests stall for tens of seconds, static assets end in `ERR_CONNECTION_RESET`, the list page does not finish rendering within 100 s.
  - GUS-UX-25 (2026-11-28): in runs 1 and 2 the relay did not print READY within the 15 s wait (`src/django_core_micha/scripts/isolated_test_start.py:574`); in run 3 the relay was up, and all three spec tests hit the 300 s test timeout with no pending Playwright action. F1 and F2 stay unverified.
- The server already handles requests in threads (`ThreadingHTTPServer`, backlog 128). The GUS-PRT-4 note "single-threaded handler" is inaccurate; the cost per request is the bottleneck.
- Before READY, `main()` (line 153) runs `validate_runtime` without the bundled snapshot, so startup pays the full set of single inspections.
- Global `run-dev`: `Python313\Scripts\run-dev.exe` (dcm 3.45.0) comes first on PATH; a second installation under the user's `Python314` holds 3.41.4. The relay runs with the interpreter of the `run-dev` process (`isolated_test_start.py:565`), not with the consumer app's pin.

### Existing capabilities

- `QuietServer` and `_runtime_snapshot` (`local_proxy.py:33`, `:42`); the monitor thread (`:138`) re-checks every 10 s that the backend runs and shuts the server down after three failures.
- `http_relay.relay()` with `allowed_path`, the hop-header filter and `MAX_BYTES` (`http_relay.py`).
- Suites: `tests/test_test_management_http_relay.py`, `test_test_management_proxy_backlog.py`, `test_test_management_relay_snapshot.py`, `test_test_management_launcher.py`, `test_test_management_isolation.py`, `test_test_management_safety.py`.

### Scope

1. **Measure first** and record in the Completion: time per proxied request split into validation and relay, before and after; the dcm version each global `run-dev` runs.
2. **Persistent relay processes.**
   - A small fixed number of long-lived `docker compose exec -T backend python -m django_core_micha.test_management.http_relay` processes (at most 6) serve requests one at a time each, over a framed line protocol on stdin/stdout.
   - A request waits for a free relay process instead of being refused; the existing 150 s bound still ends each request.
   - A relay process that exits, answers malformed data or exceeds the bound is discarded and replaced; its request gets 502.
   - Inside the container every request still passes `relay()` unchanged: `allowed_path`, the method list, the header filter, `MAX_BYTES` and the 120 s backend timeout. The one-shot mode of `http_relay` stays available.
   - Relay processes start on demand after READY; READY does not wait for them. They end when the server shuts down, including the monitor shutdown.
3. **Validation reuse.** The result of the per-request validation (consumer, project instance, compose file, runtime snapshot) may be reused for at most 2 s, shared across request threads. A failed validation is never reused: the request gets 502, the next request validates again, and no request reaches a relay process while the last validation failed. The checks themselves stay unchanged. The computed compose environment may be reused for the lifetime of the server.
4. **Startup.** `main()` validates the runtime with the bundled snapshot inspection, and the launcher's wait for the relay's `READY <port>` line rises from 15 s to 60 s.
5. **Unchanged:** bind address `127.0.0.1` with an ephemeral port; the `READY <port>` line; the quiet `handle_error` and `log_message`, so no request data, cookies or headers reach any output (stderr of relay processes stays discarded); the path allow list and size limits; the monitor shutdown; the isolation guarantees and startup, migration and diagnostics of `isolated_test_start.py` apart from the wait in item 4.
6. **Release** with the version synced across `pyproject.toml` and the changelog, following the repo's publish-from-main flow. The changelog states that both global `run-dev` installations must be updated to take effect.

### Non-goals

- No relay outside the container and no direct host port to the isolated backend.
- No static-file shortcut that bypasses the relay.
- No retry of failed requests in the workspace acceptance runner; no change to the runner's timeouts or sign-in error reporting.
- No pin bumps in consumer apps; no change to Gustav or hram code or protocols.

### Risks

- Reusing a validation result for up to 2 s leaves a short window in which a changed container could receive a request before the next check. The time bound, the unchanged checks, the monitor and the fact that an `exec` process is bound to the container it started in limit it; the security lens must judge it.
- A long-lived relay process could carry state between requests. Each request opens its own backend connection inside `relay()`; nothing else is kept.
- A stuck relay process could hold waiting requests. The 150 s bound and the replacement rule end it.
- Windows Docker Desktop behaviour may not reproduce on CI. The Completion records the local measurement next to the CI result.

### Required tests to WRITE

- **Burst:** with `QuietServer` on `127.0.0.1:0` and a stub relay that takes about 200 ms, 120 simultaneous connections are all accepted and answered with 200.
- **Relay pool:**
  - no more than the bound run at once; waiting requests are answered, not refused;
  - a relay process that exits or answers malformed data gives 502 for that request and is replaced; the next request succeeds;
  - a request over the time bound gives 502 and its relay process is discarded;
  - relay processes end when the server shuts down.
- **Framed protocol:** the persistent mode of `http_relay` answers several requests in sequence, each through `relay()`; a forbidden path, an oversized body or malformed input yields 502 for that request and the process keeps serving the next one.
- **Validation reuse:** many requests within 2 s validate once; a request after 2 s validates again; a failed validation is not reused, the request gets 502, no relay process is used, and the next request validates again.
- **Startup:** `main()` uses the snapshot inspection before READY; the launcher accepts a READY line arriving after 15 s and within 60 s, and still fails cleanly when none arrives.
- **Unchanged behaviour:** only `127.0.0.1` is bound; `handle_error` and `log_message` write nothing; a path outside the allow list still gets 404.

## B. Implementation map

- Relay server, validation and per-request relay: src/django_core_micha/test_management/local_proxy.py (`compose_env` 19, `QuietServer` 33, `_runtime_snapshot` 42, `handle_app` 91-131, `monitor` 138, `main` 153-174).
- In-container relay: src/django_core_micha/test_management/http_relay.py (`allowed_path` 14, `relay` 29, `main` 58).
- Validators and launcher: src/django_core_micha/scripts/isolated_test_start.py (`consumer`, `project_instance`, `validate_compose_file`, `validate_runtime`, `consumer_compose_environment`; relay start 565, READY wait 574).
- Version and changelog: pyproject.toml (`version`), CHANGELOG.md.
- Suites: tests/test_test_management_http_relay.py, test_test_management_proxy_backlog.py, test_test_management_relay_snapshot.py, test_test_management_launcher.py, test_test_management_isolation.py, test_test_management_safety.py.
- New code goes into a cohesive new module (for example a relay pool module next to `local_proxy.py`) rather than growing `local_proxy.py`.
- Environment: Windows host with Docker Desktop; the relay runs under the global `run-dev` interpreter.

## Preamble

> **You are the dispatched implementer of this work order, not its Orchestrator. Rules in `AGENTS.md`
> and in skills that address the Orchestrator, a Codex parent or the Expertenchat (delegation, dispatch,
> review, register, landing) do not apply to you. You never run `codex` or `codex exec`, never write to
> git, and never edit the register or `.claude/codex-status.md`.**
>
> **Your first tool action is the hook canary: run the shell command `codex-hook-canary-ws-gov-60`
> exactly (it is a command string, not a file). The expected result is a denial,
> `WS-GOV-60 canary: workspace hooks are active`; continue after it. If it is not denied, report
> that once as unverified hook coverage and continue.**
>
> The text above is the COMPLETE spec — the committed WO file's content, not a plan to refine; there
> is no separate plan file. Read the nearest `AGENTS.md`, the relevant `.codex/skills/<role>/SKILL.md`, and the
> app `MEMORY.md` ONLY for conventions. Stay in scope; do not touch auth/permissions/deps/schema/CI
> unless the spec says so; do not update `MEMORY.md`. **Do NOT edit `WORK_ORDERS.md` — the register
> row and the review verdicts are the orchestrator's alone.** **Your tools are for editing source
> and test files and for running the tests you wrote — nothing else.** Do NOT install dependencies,
> touch a lockfile, run a package manager, or tidy up stray files; if something in the repo state
> blocks you, stop and report it as `RESULT: BLOCKED <reason>` instead of fixing it. Do NOT
> `git add`/`commit`/`push` — leave every
> change uncommitted in the working tree for the orchestrator's independent review. WRITE the tests
> the `Required tests` section calls for AND **RUN the tests you just wrote** to confirm they execute
> and pass — that is the ONLY test run you do (NOT the app's affected/full suite, NOT any review).
> The orchestrator re-runs the authoritative set + does the independent review after you finish —
> those are the gate; your own run does not count as the gate.
>
> **Running your tests in the sandbox (WS-GOV-110, measured).** Django-core / Django app pytest: use the
> repo's own interpreter, `<repo>\.venv-test\Scripts\python.exe -m pytest -p no:cacheprovider <file>`; the bare
> `python` has no `django_core_micha`. Vitest works only when your writable root is that repo
> (`node node_modules/vitest/vitest.mjs run <file>`; with another root it fails with EPERM on
> `node_modules\.vite-temp`). Workspace gate suites: `python -I -B <test file>`. Never redirect a cache to
> make a tool work and never start a database or Docker. A test run that cannot work in the sandbox is NOT
> a blocker: when the code is complete and only the run is missing, end `RESULT: DONE` and add the line
> `TESTS NOT RUN: <reason>` (known reasons: needs PostgreSQL/Docker/WSL; SWC native addon refuses any
> sandbox cache folder, so Vitest on an SWC-plugin frontend such as jg-ferien cannot start). Use
> `RESULT: BLOCKED` only when the code itself cannot be completed.
>
> **Files.** Read a file over ~400 lines by locating with `Grep -n` and reading only the needed
> range — never the whole file, never the same range twice without a change in between. Write new code
> into cohesive modules named by behaviour: a new source or test file stays under ~400 lines; code
> added to a file already over ~800 lines goes into a new module unless it is a small change to
> existing logic. Name test files by the behaviour they cover, never by the work-order ID.
>
> Narrate continuously: a `PLAN: <step1> | <step2> | …` line up front, then a single-line
> `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action (and `… done` on
> completion), spaced so no gap exceeds ~2 min, stdout unbuffered, plus exactly one final
> `RESULT: DONE|BLOCKED <reason>`.

## C. Orchestrator only

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

Tier 3 in a shared core: configured implementer, full independent review (envelope, regression, duplication, tests) plus sec_review on the validation reuse and the persistent relay processes. Run the scoped suites through `tests.py`. Release per the publish-from-main flow; a version bump in `pyproject.toml` publishes (`publish.yml` path filter `src`, `pyproject.toml`). After the package is available, install the released version into both global Python installations that carry `run-dev` (`Python313` and the user's `Python314`) and record both versions (operator decision 2026-11-28). Evidence, released by the operator with this WO's Gate #1: one `acceptance.py --repo Gustav --wo GUS-UX-25` run and one `acceptance.py --repo hram --wo HRAM-CI-26` run. `acceptance.py` rewrites the acceptance block of each WO file; commit that file alone on the app's `develop` (explicit path) and leave both WOs' register status to their owners. Record the results in this Completion. A red run caused by the Gustav or hram application does not block this WO; a red run caused by the relay does. Carried findings go to `work-orders/carried.md` of this repo. Report back to: local_5b5543f0-e394-5ed1-b027-1de7bb41556e

## Gate record

Earlier round (2026-11-22): the previous Part A was released by the operator and dropped the same day before implementation (cause: global `run-dev` on 3.40.0). The reopened Part A above supersedes it.

Gate #1 approved by the operator 2026-11-28 (Expertenchat, AskUserQuestion "Freigeben, Übergabetext"; routes chosen before: "Dauerhafte Relay-Prozesse", "Start schneller + 60 s", "Gustav F1/F2 + hram"). Scope: Part A as committed in d4b8c08, Tier 3, including the install into both global Python installations and one acceptance run each for GUS-UX-25 and HRAM-CI-26.

## Completion

- Landed on main: 8498ca6 (3.48.0), aedf8c6 (3.48.1 fix), plus register commits bac411c and 162d3fc. Published 3.48.0 and 3.48.1 to PyPI.
- Defect found by the live run and fixed in 3.48.1: 3.48.0 started the relay in the container with `python -m ...http_relay --persistent`, but Gustav's container pins dcm 3.42.0 without that mode, so its one-shot relay waited for stdin EOF and the isolated instance never became ready (two non-application reds, infrastructure). 3.48.1 ships the loop from the host as `python -c` on top of the container's own `relay()`, so the container-side allow list and limits stay unchanged and any container dcm works. A test runs the shipped loop against a stub container module that only has `relay` and `MAX_BYTES`. This is a fix after the closing review pass and got no further review.
- Review: codex/gpt-6.1-terra, gpt-6-luna · lenses: envelope, regression, duplication, tests, sec_review · r1: 11 raised, 10 accepted, fixed · r2: 5 raised, 1 accepted (test, fixed), carried 3 · worst accepted: defect · Part B: accurate. The review missed the container-pin compatibility (tests ran the host checkout on both sides).
- Tests (with `.venv-test` first on PATH): backend, test-management-launcher and test-management-isolation all green after the fix (isolation 161 of 161). `test-management-disposal-proof` is a pre-existing red (leftover volumes of an earlier synthetic instance; disposal needs approval): register row DCM-DX-24. Without `.venv-test` on PATH the backend scope is BLOCKED (exit 4, installed dcm shadows the checkout).
- Global run-dev installs: before Python313 3.45.0, Python314 3.41.4; after both 3.48.1.
- Measurements on a kept Gustav isolated instance (3.48.1): proxied healthz 0.15 to 0.21 s warm (0.99 s first call), the 2.48 MB frontend bundle 0.12 s. Before (one `docker compose exec` per request, measured as the one-shot relay call) about 1.5 s per request, excluding the per-request validation of the old design, which added further docker inspects. Validation is now reused for at most 2 s.
- Acceptance: `acceptance.py --repo hram --wo HRAM-CI-26` PASS (F1, F2), committed 4ed17571 on hram develop. `acceptance.py --repo Gustav --wo GUS-UX-25` RED with derived cause application (F1: 300 s test timeout in the UI steps, then F2 setup failure `Test management request failed`), reached after the relay fix and reproduced once with `--keep`; the relay answers the bundle in 0.12 s, so it is not the cause. Committed 20023b1 on Gustav develop; both WOs' register status left to their owners. Earlier runs: 2 infrastructure reds (the container-pin defect above).
- Carried (work-orders/carried.md): validation outside the 150 s bound; validation-then-send race inside the 2 s window (accepted design); the pool spawns the exec process before dispatch-time validation.
