# DCM-CHAT-28 Shared MCP adapter for app chat actions

## A. Envelope

**Tier 3.** This changes authentication, authorization and protected disclosure in the shared backend.

### Goal and outcome

An app can opt in to a shared remote MCP endpoint. A named external client can invoke the same read actions as the app chat within an explicitly granted app scope. The first consumer is Cinevia staging through the Claude Desktop remote connector. [UCM-CHAT-25](../../ui-core-micha/work-orders/UCM-CHAT-25.md) supplies the browser surfaces. [CIN-UX-10](../../Cinevia/work-orders/CIN-UX-10.md) supplies the app catalogue and stages the pilot.

### Scope

- Use MCP over HTTPS and OAuth 2.1 Authorization Code with PKCE. Reuse the app's browser sign-in. Provide authorization discovery and a configured registration for the approved Claude client. Validate the exact redirect, one-time authorization code, PKCE and the MCP token audience. Staging and production authority must stay distinct.
- An authenticated user intentionally grants one app project and selected catalogue groups to one client. A new connection starts with no groups granted. Bind the grant to the user, app environment, client and project. Use short-lived access tokens. If renewal is supported, it remains bound to the same revocable grant. Refuse session cookies and unrelated application or provider tokens at the MCP endpoint.
- Discover and invoke only the read actions the app has offered for MCP. Each request enforces the active grant and current app and object rights. Invoke the same bounded app service and output projection used by the corresponding chat action. Hidden, ungranted and removed actions are refused even when called by name. A newly added catalogue action cannot expand an existing external grant without fresh approval.
- Allow a user to list and revoke their own connections through the app session. Revocation, account or project-access loss and removal of permission take effect on subsequent requests, including requests made using an issued token. Check current authority again before returning a result from long-running protected processing.
- Extend the DCM-PRIV-4 boundary to MCP output. Resolve the app-owned release and protection profile, then mask before creating any external result. Never restore names at MCP egress. If a required profile, release, or detector is unavailable or invalid, stop disclosure. Enforce the boundary for text, structured data, citations, error content and diagnostics. Keep credentials and raw protected inputs out of logs.
- The browser contract supplies a verified client name, the eligible scope choices, grouped catalogue display data, approval or denial, and current connections and revocation. It may report failures without exposing authorization codes, tokens or ungranted projects to the page.

### Existing capabilities

DCM already has a session-based app login, scoped chat tool catalogue and app authorization hooks, an internal Claude CLI MCP bridge and the DCM-PRIV-4 protected masking contract. The internal bridge informs the adapter but is scoped to DCM's own Claude process. The UCM workspace already has grouped chat grants.

### Exclusions and constraints

This is opt-in and defaults off. The pilot supports read tools only. App chat history, arbitrary API routing, raw files, bulk export, writing and production activation are outside scope. The external connector does not run DCM model inference. Existing app login, regular chat transport and protected provider routes retain their behavior. A client-required HTTPS reachability change or new dependency goes through its own approval before use.

### Risks

A token issued for another app or environment, a stale grant, a project identifier from the client or a raw result in an alternate output field could bypass the normal boundary. Masking is deterministic for covered typed values and detector-based for context. A synthetic context test does not guarantee recall for arbitrary prose.

### Required tests

- DCM-MCP-01. OAuth discovery and code flow with approved client, exact redirect, PKCE, replay denial, expiry, token audience and environment separation.
- DCM-MCP-02. Direct MCP listing and invocation with a missing, cross-project, revoked or stale grant. Include role loss, action addition after consent, one user's inability to manage another user's connection, and a race during protected processing. Prove the same application handler and data projection under equivalent chat and MCP access and refuse ungranted groups regardless of supplied identifiers.
- DCM-MCP-03. Capture actual MCP response bytes for Context masking with a typed or contextual synthetic protected value. Verify raw values are absent from all output surfaces, including diagnostic paths, after malformed or missing profile, revoked release or detector failure. Verify regular chat and CLI behavior is preserved.
- DCM-MCP-04. Verify the backend permission inventory covers the new routes.

## B. Implementation map

- App sign-in and REST defaults: `src/django_core_micha/auth/`, `src/django_core_micha/settings/settings_base.py` and `src/django_core_micha/urls.py`.
- Existing assistant scope, group and tool seams: `src/django_core_micha/assistant/`, especially `views.py`, `turns.py`, `cli_bridge.py` and `docs/design/assistant-chat.md`.
- Existing protected release and masking seams: `src/django_core_micha/assistant/`, `src/django_core_micha/ai_policy/` and `docs/design/assistant-masking.md`.
- Evidence areas: `src/django_core_micha/assistant/tests/` and the backend permission inventory.
- Pilot transport client: Claude Desktop custom remote connector. The production endpoint stays disabled.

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

Use the Tier 3 backend review with an independent security lens. Establish scoped assistant, OAuth, disclosure and permission inventory evidence before the shared release. Publish the versioned app and browser contracts for UCM and Cinevia.

## Gate record

Gate #1 approved by the operator 2026-12-01 (requested all three handover texts and explicitly asked to set Gate #1 in this chat).
## Completion

Implemented as 3.52.0: `mcp_*` modules, migration 0015, `docs/design/assistant-mcp.md` (app and browser contracts), tests in `assistant/tests/test_mcp_*.py`.

- Tier 3, implementer codex/gpt-6-luna; two fix dispatches codex/gpt-6.1-terra. Review: codex/gpt-6.1-terra + gpt-6-luna, lenses envelope, regression, duplication, tests, sec_review, two rounds. 16 raised, 15 accepted, worst accepted blocker, carried 0. Round 2 fixes (typed-field masking, consent catalogue, code redemption against current client registration, three test gaps) got no further review, per the round limit.
- Orchestrator pass: Part A met; no scope creep. Browser consent is a UCM page (`DCM_ASSISTANT_MCP_CONSENT_URL`); the JSON `/api/mcp/authorize/` is its contract; the form POST redirects straight to the client. Apps include `well_known_urlpatterns()` in their ROOT URLconf. Operator action for Cinevia: that include and the settings in the contract doc.
- Tests: backend gate GREEN, 2414 listed, 2414 green (tests.py, tree 80142ce+d53f7cbe). DCM-MCP-01..04 covered by test_mcp_oauth, test_mcp_actions, test_mcp_disclosure, test_mcp_permissions and test_mcp_transport_contract. The test venv `.venv-test` did not exist and was created on the operator's request.
- Found at the gate: `api_urls.py` included the MCP routes unconditionally and broke apps without the optional assistant app (test_optional_extras); now conditional on `apps.is_installed`.
- pre-existing red: open, DCM-DX-26 (test-management-disposal-proof scope lacks its proof-handles file).
- Part B: errors: it names `src/django_core_micha/urls.py`, which does not exist (found by the Orchestrator).
- Hook canary unverified for both workers (command not recognised in their shell).
- Staging activation, UCM-CHAT-25 browser surfaces and the Cinevia catalogue (CIN-UX-10) are separate WOs.
