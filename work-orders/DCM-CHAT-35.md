# DCM-CHAT-35 · MCP client compatibility II: tolerant request params, refresh tokens, partial consent

# A. Envelope

## Goal and expected outcome

- Ziel: Claude and ChatGPT list and call an app's MCP tools after connecting, stay signed in for weeks, and a user can grant a subset of the offered groups.
- Observed on Maana staging (2026-12-11, Traefik access log, django-core-micha 3.63.0): after a successful OAuth flow, `initialize` succeeds. `tools/list` then answers with a JSON-RPC error. The body sizes fit -32602 "Invalid parameters." for a request whose `params` carry a 12-character object, most likely `{"_meta":{}}`. The transport accepts only `cursor` in `tools/list` and exactly `name` and `arguments` in `tools/call`. Claude shows "no matching tools" and, after 300 seconds, "sign-in required", because access tokens expire after 300 s and no refresh token exists. The consent POST fails with `invalid_request` when the user checks only some groups: the page sends `object_selection` for every object scope, and keys of scopes that no checked group references are refused.
- Expected outcome:
  - `tools/list` ignores any params key other than `cursor`; a non-null `cursor` is still refused (no pagination). `tools/call` requires `name` (string) and `arguments` (object) and ignores any other params key. `initialize` and `ping` ignore unknown params keys as today. Ignored keys never reach action code.
  - Every JSON-RPC error answer of the transport writes one log line at WARNING with: the method if it is a string of at most 64 characters from `[A-Za-z0-9/_.-]`, otherwise `<invalid>`; the error code; and the sorted params key names, each subject to the same character and length rule, at most 10 names. No values, no request id, no token, no user data.
  - The token endpoint issues an access token with a lifetime of 3600 seconds plus a refresh token in every successful `authorization_code` response, and `expires_in` reports 3600.
  - The token endpoint accepts `grant_type=refresh_token` with `refresh_token`, `client_id` and optional `resource`. A valid refresh returns a new access token and a new refresh token; the presented refresh token is consumed. A refresh token is valid 30 days from its own issue. The refresh fails with `invalid_grant` when the token is unknown, expired, consumed, issued to another `client_id`, `resource` does not match, or the connection is revoked or has lost access under the same checks as access tokens.
  - Presenting an already consumed refresh token invalidates every outstanding refresh token of that connection. The connection itself stays.
  - Revoking a connection makes its refresh tokens unusable.
  - Refresh tokens are opaque, at least 256 bits of entropy, and stored only as a digest, like access tokens.
  - Authorization-server metadata lists `grant_types_supported` `["authorization_code", "refresh_token"]`.
  - Consent POST: an `object_selection` key naming an object scope of the chosen project that no checked group references is ignored. A key naming no object scope of the project is still refused. The stored `object_grants` are unchanged in shape.
- Existing capabilities: access-token issue, digest and validation (`mcp_actions.py`), the token view (`mcp_views.py`), connection revocation and access checks (`_connection_and_user`), object-selection normalisation (`group_grants.py`). `SHARED_CAPABILITIES.md` and ui-core-micha offer no OAuth refresh implementation.

## Scope + non-goals

- In scope:
  - params tolerance in the transport and the rejection log line;
  - the refresh-token model with its migration, issue, rotation, reuse handling and revocation;
  - the access-token lifetime of 3600 s and the metadata entry;
  - the partial-consent fix in the server;
  - `docs/design/assistant-mcp.md`;
  - a minor release.
- Non-goals / do-not-touch:
  - no dynamic client registration, no client ID metadata documents, no confidential clients;
  - no change to scopes, actions, masking, the connection model's fields or the consent page in ui-core-micha;
  - no OpenID Connect;
  - no new MCP methods; unknown methods keep answering -32601;
  - no consumer settings (Maana adopts in MAANA-MCP-5);
  - no cleanup job for expired tokens;
  - the open carried row on `display_object_scopes` (DCM-CHAT-33) stays open; it concerns the consent GET, not this WO.
- Carried: none.

## Tier · precondition / gate

- Tier 3: shared-core change to OAuth token issue and an external access path, with a schema change. Effort: 5/10.
- Precondition: none. MAANA-MCP-5 adopts the release.
- Rollback: the migration only adds a table; older code ignores it. A rollback needs no database restore; refresh tokens issued meanwhile become unusable and clients sign in again.

## Risks

- A refresh path that skips the connection checks would keep access alive after revocation or loss of project access. The refresh runs the same connection and user checks as token validation.
- Rotation without consumption under a row lock lets two parallel refreshes both succeed. Consumption is atomic.
- Logging client-controlled strings risks log injection; the character and length rule above is the boundary.
- Ignoring unknown params keys must not let a key influence the call; `tools/call` passes only `arguments` on.
- Ignoring unreferenced consent keys must not grant anything: only scopes referenced by checked groups are stored.

## Required evidence

- New `src/django_core_micha/assistant/tests/test_mcp_request_tolerance.py` covers:
  - `tools/list` with `{"_meta":{}}`, with `_meta` plus `cursor: null`, and without params returns the tools; a non-null `cursor` returns -32602;
  - `tools/call` with an extra `_meta` key runs the action, and a missing `name` or non-object `arguments` returns -32602;
  - a rejected call writes the log line with method, code and key names, and a method or key outside the character rule is logged as `<invalid>`.
- New `src/django_core_micha/assistant/tests/test_mcp_refresh_tokens.py` covers:
  - the code exchange returns a refresh token and `expires_in` 3600;
  - a refresh returns new tokens and consumes the old refresh token;
  - each refusal case under Expected outcome returns `invalid_grant`;
  - reuse of a consumed token invalidates the connection's other refresh tokens;
  - a revoked connection refuses refresh;
  - only digests are stored;
  - the metadata lists both grant types.
- `test_mcp_object_grants.py` gains: a consent POST with selection keys for scopes of unchecked groups succeeds and stores only the referenced scopes; a key naming no scope of the project is refused.
- The new tests fail against the current code for the tolerance, refresh and partial-consent cases. Record this run in Completion; it is the evidence for the diagnosed cause.
- Existing suites stay green: `test_mcp_oauth.py`, `test_mcp_client_compatibility.py`, `test_mcp_route_availability.py`, `test_mcp_transport_contract.py`, `test_mcp_permissions.py`, `test_mcp_actions.py`, `test_mcp_disclosure.py`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Transport and method dispatch: `src/django_core_micha/assistant/mcp_protocol.py:62-114` (error answers at `:97-111`), `:116-158` (`tools/list` check `:131`, `tools/call` check `:139`).
- Logger convention: `src/django_core_micha/assistant/execution.py:23`.
- Lifetimes: `src/django_core_micha/assistant/mcp_oauth.py:10-11`; metadata `:155-166`.
- Token view: `src/django_core_micha/assistant/mcp_views.py:223-259`; error helper `:262-266`; revocation `:298-316`.
- Code redeem, digest, token validation, connection checks: `src/django_core_micha/assistant/mcp_actions.py:267-310`, `:344-377`.
- Consent selection: `src/django_core_micha/assistant/mcp_actions.py:252-264`; `src/django_core_micha/assistant/group_grants.py:116-131`.
- Models: `src/django_core_micha/assistant/models.py:105-135`; last migration `src/django_core_micha/assistant/migrations/0020_mcp_connection_object_grants.py`.
- Docs: `docs/design/assistant-mcp.md:3`, `:33`, `:47`.
- Test support: `src/django_core_micha/assistant/tests/mcp_test_support.py`; existing transport tests `test_mcp_transport_contract.py`, OAuth tests `test_mcp_oauth.py`.
- Environment: PostgreSQL test database of the `backend` test scope.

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
> change uncommitted in the working tree for the orchestrator's independent review. Add or extend
> only the tests explicitly requested under `Required evidence`. If you write tests, **run those
> tests once**. The Orchestrator runs the applicable evidence checks and owns the independent review.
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

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.


## Execution directive

Use the configured implementation route per `orchestrate-codex`. Record actual routing and any fallback.

## Review routing

Tier 3: envelope, regression, duplication and tests lenses plus the security lens (refresh rotation and reuse handling, connection checks on refresh, digest-only storage, log-line sanitising, ignored params not reaching actions, consent keys granting nothing unreferenced).

## Verification

Run the acceptance protocol `work-orders/DCM-CHAT-35.acceptance.json` and the affected set through `tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-35 --select <file>`. Before the fix lands, run the new tests once against the unchanged code and record which fail.

## Register + commit

Land on `main` with a minor version bump (additive migration) and publish; record the release version in Completion for MAANA-MCP-5.

## Gate record

Gate #1 approved by the operator 2026-12-11 ("Ja, ich gebe alles frei"; refresh tokens 30 days rotating, access token 1 h; cause proven by failing tests first, no separate manual check; MAANA-MCP-5 adopts the release).

## Completion

- Implemented by codex/gpt-6.1-terra (medium). Release 3.64.0 (additive migration 0021). Part B: accurate.
- Pre-fix evidence (new tests against unchanged code): test_mcp_refresh_tokens.py failed at import (MCPRefreshToken missing); 4 of 14 in test_mcp_request_tolerance.py and test_mcp_object_grants.py failed (list/call tolerance KeyError 'result', rejection log line, unchecked-group consent 400 instead of 302).
- Affected set (10 files, backend scope): 98 passed, 0 failed, re-run after fixes green. T1-T4 pass.
- Review round 1: codex/gpt-6.1-terra (envelope, regression, tests, sec_review), codex/gpt-6-luna (duplication). 5 raised after dedup: accepted 2 (envelope: log line lost method/keys for requests with extra top-level keys, fixed; tests: rotation test only compared strings, now uses rotated tokens, fixed), rejected 1 deduplicated finding raised by regression and sec_review (log name could carry a credential if a client sends a token as method/param name): the Envelope fixes the boundary at [A-Za-z0-9/_.-] up to 64 chars; no change, noted for the Expertenchat. Fixes joined the landing as small inspected edits (self-check: reordered two assignments, strengthened one test; scoped tests rerun green).
- Pre-existing red: none seen. Foreign open path: .claude/ (workspace scratch, not this WO).
- Release for MAANA-MCP-5: django-core-micha 3.64.0.
