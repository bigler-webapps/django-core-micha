# DCM-CHAT-30 Mount the MCP routes only when MCP is enabled

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 3** (a change inside shared-core that changes what every consuming app exposes anonymously).

### Goal and outcome

Since 3.52.0, `django_core_micha.api_urls` appends the `mcp/` routes whenever `django_core_micha.assistant` is installed, although `DCM_ASSISTANT_MCP_ENABLED` defaults to `False`. `MCPTokenView` is `AllowAny`, which is correct for OAuth but makes every assistant app's permission inventory fail: maana's `test_permission_inventory.py::test_anonymous_endpoints_match_allowlist` reports `assistant-mcp-token -> api/mcp/token/` while MCP is off and the route answers 404 at runtime.

The expected outcome is that an app with the assistant installed and MCP disabled exposes no MCP route at all, so its inventory stays green without an allowlist entry, while an app that enables MCP keeps today's behaviour unchanged.

### Scope

- `api_urls` mounts the `mcp/` routes only when the assistant is installed **and** `DCM_ASSISTANT_MCP_ENABLED` is `True`.
- `well_known_urlpatterns()` returns no patterns when `DCM_ASSISTANT_MCP_ENABLED` is not `True`, so an app that includes it at the host root exposes no discovery route while MCP is off.
- Document in `docs/design/assistant-mcp.md` that the MCP and discovery routes exist only while MCP is enabled, that the setting is read when the URLconf loads, and that an app enabling MCP lists the anonymous MCP endpoints in its own permission inventory.
- Patch release with a changelog entry and the version bump.

### Non-goals

- No change to MCP behaviour, views, OAuth, consent, tokens or masking when MCP is enabled.
- No shared anonymous allowlist or inventory helper in dcm.
- No change in any consuming app (allowlist entries for apps that enable MCP stay in their own WOs, e.g. CIN-UX-10).
- No change to the runtime check inside `mcp_oauth.py`; it stays as defence in depth.

### Existing capabilities

`DCM_ASSISTANT_MCP_ENABLED` in `settings_base.py` and its runtime check in `mcp_oauth.py`; the existing MCP tests use their own `ROOT_URLCONF` (`mcp_test_support`) that includes `api_urls` and `well_known_urlpatterns()`.

### Risks

The setting is read when the URLconf is imported. Tests that enable MCP through a settings fixture after `api_urls` was first imported would lose their routes; the existing MCP suite must keep passing on routes that exist. An app that enables MCP in its production settings is unaffected because the setting is fixed before the URLconf loads.

### Required tests to write

- With the assistant installed and MCP disabled: `api_urls` resolves none of the `assistant-mcp*` names and `/api/mcp/token/` does not resolve; `well_known_urlpatterns()` is empty.
- With MCP enabled: the five `mcp/` routes and the two discovery routes resolve as before.
- Regression: the existing MCP OAuth, action and connection tests stay green.

## B. Implementation map

- Conditional mount: `src/django_core_micha/api_urls.py:84-86`.
- Discovery patterns: `src/django_core_micha/assistant/mcp_urls.py:24-31` (`well_known_urlpatterns`).
- Setting and runtime check: `src/django_core_micha/settings/settings_base.py:377`, `src/django_core_micha/assistant/mcp_oauth.py:32`.
- Test URLconf and fixtures that enable MCP: `src/django_core_micha/assistant/tests/mcp_test_support.py:18,74,96`; disabled case: `src/django_core_micha/assistant/tests/test_mcp_oauth.py:47`.
- Other suites that load `api_urls` as `ROOT_URLCONF`: `src/django_core_micha/activity/tests/test_views.py:37`.
- Docs and release: `docs/design/assistant-mcp.md`, `CHANGELOG.md`, `pyproject.toml`.
- Environment: PostgreSQL test database from `compose.test-db.yml`; the implementer does not start it.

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

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

The configured implementer (`run-worker.py`, models.local.json; Terra) writes the initial version. Codex was exhausted on the night of 2026-12-02 (worker-status until 04:50Z); if `run-worker.py` still finds no writing candidate, use the documented parent-implementation fallback and record it. Tier 3 backend flow with independent review including the security lens.

## Verification

Affected assistant MCP, activity and URL tests through `tests.py`; run the gate with `django-core-micha\.venv-test\Scripts` first on PATH in POSIX form (memory note dcm-gate-from-git-bash). After the release, confirm the published version.

## Register + commit

Register row, completion with review line and Part B accuracy, single-line commit, push to `main`; report version and commit to the coordination session so it can unblock MAANA-DEP-12 and inform CIN-UX-10 and jg-ferien.

## Gate record

Scope decision by the operator 2026-12-02 (coordination session): "Ja, DCM-Fix für den MCP-Mount als WO", choosing the DCM fix over per-app allowlist entries.

Gate #1 approved by the operator 2026-12-02 (chat in the coordination session: "Freigeben, starten").

## Completion

Released as 3.54.1. `api_urls` mounts `mcp/` only when the assistant is installed and `DCM_ASSISTANT_MCP_ENABLED is True`; `well_known_urlpatterns()` returns `[]` otherwise; docs and changelog updated; `mcp_oauth.py` runtime check untouched.

- Implementer: codex/gpt-6.1-terra high (run-worker, no fallback). One fix dispatch: codex/gpt-6.1-terra medium (tests lens defect, absent-setting case).
- Review round 1 (closing): envelope, regression, duplication, tests, sec_review. 1 raised (tests: disabled test never exercised an absent setting), 1 accepted, fixed, worst accepted: defect. No carried findings.
- Orchestrator pass: diff matches Part A, no extra scope beyond the test-URLconf rebuild in mcp_test_support (needed because the setting is read at URLconf load); sec pass: exposure only shrinks, check is strict and equal to the runtime check, a late-set flag fails closed (404).
- Tests: full backend gate 2491 green (tree b38144f+4bd4b260), changed test file rerun on the final tree 3 green.
- Parent: Terra and the lenses were blocked once by a Codex quota window (reset 08:38Z); round 1 was started again after the reset.
- Part B: accurate
