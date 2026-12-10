# DCM-CHAT-34 · MCP client compatibility: path variants, discovery fallbacks, ChatGPT callback pattern

# A. Envelope

## Goal and expected outcome

- Ziel: Claude and ChatGPT can connect to an app's read-only MCP server with the URL a user enters, without failing on how the clients spell the paths or on ChatGPT's per-connector callback URL.
- Observed on Maana staging (2026-12-10, backend log): the clients drop the trailing slash. `POST /api/mcp` falls through to the app's catch-all and fails Django's CSRF check (403), and `/.well-known/oauth-protected-resource/api/mcp` and `/.well-known/oauth-authorization-server/api` answer 404. ChatGPT's connector form shows a per-connector callback `https://chatgpt.com/connector/oauth/<id>`, which no static redirect list can name in advance.
- Expected outcome:
  - The MCP transport answers at the resource path with and without the trailing slash, with the same bearer authentication. An unauthenticated request gets the 401 with `WWW-Authenticate` on both forms, never a CSRF 403.
  - Protected-resource metadata is served at `/.well-known/oauth-protected-resource` + the resource path, with and without the trailing slash, and at the root `/.well-known/oauth-protected-resource`.
  - Authorization-server metadata is served at `/.well-known/oauth-authorization-server` + the issuer path, with and without the trailing slash, at the root `/.well-known/oauth-authorization-server`, and at the issuer-relative `<issuer>.well-known/oauth-authorization-server`.
  - All other well-known paths stay 404.
  - The `resource` parameter at authorize and token is accepted with or without the trailing slash and compared in canonical form. The token audience stays the canonical resource.
  - A static client may additionally declare redirect URI patterns. Each pattern is a fixed `https` origin and fixed path prefix ending in `/`, followed by exactly one path segment of `[A-Za-z0-9_-]{1,128}`, with no query and no fragment. Exact redirect URIs keep working unchanged. The authorization code binds to the exact redirect URI used, and the token exchange requires that same value.
  - Configuration validation refuses a malformed pattern: non-https, a missing trailing `/` on the prefix, a query or fragment in the prefix, a host other than the one named, or more than 10 patterns per client.
  - The MCP views answer JSON only. A browser GET on the transport (Accept `text/html`) returns a JSON error, never a 500 from HTML rendering (seen once in the staging log).
- Existing capabilities: static client registry and validation (`mcp_oauth.py`), discovery views (`mcp_views.py`), well-known URL patterns (`mcp_urls.py`), the transport mount (`api_urls.py`). `SHARED_CAPABILITIES.md` and ui-core-micha offer nothing for this.

## Scope + non-goals

- In scope:
  - the transport mount for both path forms;
  - the discovery views and patterns;
  - canonical `resource` comparison;
  - redirect URI patterns in the static client registry, with their validation;
  - a JSON-only renderer on the MCP views;
  - `docs/design/assistant-mcp.md`;
  - a minor release.
- Non-goals / do-not-touch:
  - no dynamic client registration and no client ID metadata documents;
  - no change to consent, scopes, masking, actions, token lifetime or the connection model;
  - no OpenID Connect metadata (`openid-configuration` stays 404);
  - no consumer settings (Maana adopts in MAANA-MCP-4);
  - the open carried row on `display_object_scopes` (DCM-CHAT-33) stays open; it concerns consent scopes, not this WO.
- Carried: none.

## Tier · precondition / gate

- Tier 3: a change inside shared-core to OAuth redirect validation and discovery of an external access path. Effort: 4/10.
- Precondition: none. MAANA-MCP-4 adopts the release.

## Risks

- A redirect pattern that is too loose lets an authorization code reach a foreign URL. The pattern grammar above is the boundary, and the evidence targets it first: other host, other prefix, extra segment, query, fragment, encoded slash, userinfo.
- Serving metadata at more paths must not widen what is served; every variant returns the same document as the canonical path.
- A trailing-slash route without CSRF exemption or with a different authentication class would reopen the 403 or open a session-authenticated path; the transport alias uses the same view.

## Required evidence

- New `src/django_core_micha/assistant/tests/test_mcp_client_compatibility.py` covers:
  - the transport with and without the trailing slash: unauthenticated POST gives 401 with `WWW-Authenticate`, and a valid bearer is accepted on both forms;
  - a browser GET on the transport returns JSON and no 500;
  - every listed discovery variant returns the canonical document, and an unlisted well-known path returns 404;
  - authorize and token accept `resource` with and without the slash;
  - redirect patterns: a matching per-connector callback is accepted, and the case list under Risks is refused;
  - a code issued for one callback is refused at the token endpoint with another callback;
  - invalid pattern configurations are rejected;
  - exact redirect URIs still work.
- Existing suites stay green: `test_mcp_oauth.py`, `test_mcp_route_availability.py`, `test_mcp_transport_contract.py`, `test_mcp_permissions.py`, `test_mcp_actions.py`, `test_mcp_disclosure.py`, `test_mcp_object_grants.py`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Transport mount: `src/django_core_micha/api_urls.py:85-87`; routes `src/django_core_micha/assistant/mcp_urls.py:15-22`; well-known patterns `:25-34`.
- Discovery views: `src/django_core_micha/assistant/mcp_views.py:102-125`; base view and error helpers `:38-64`.
- Client registry and validation: `src/django_core_micha/assistant/mcp_oauth.py:49-83` (`_redirect_uri`, `registered_clients`), `:86-114` (`configuration`, canonical issuer/resource), `:149-162` (`validate_oauth_parameters`), `:165-167` (`well_known_url`).
- Redirect and resource checks at code issue and redeem: `src/django_core_micha/assistant/mcp_actions.py:311-337`, `:343-370`.
- Bearer challenge: `src/django_core_micha/assistant/mcp_auth.py:30-36`; transport view `src/django_core_micha/assistant/mcp_protocol.py:58-60`.
- Docs: `docs/design/assistant-mcp.md:5-34`.
- Test support: `src/django_core_micha/assistant/tests/mcp_test_support.py:90-115` (URLconf, static client, OAuth request helpers).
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

Tier 3: envelope, regression, duplication and tests lenses plus the security lens (redirect pattern boundary, code binding to the exact redirect, discovery not widening what is served, no session-authenticated transport path).

## Verification

Run the acceptance protocol `work-orders/DCM-CHAT-34.acceptance.json` and the affected set through `tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-34 --select <file>`.

## Register + commit

Land on `main` with a minor version bump (additive) and publish; record the release version in Completion for MAANA-MCP-4.

## Gate record

Gate #1 approved by the operator 2026-12-10 ("ja, ich gebe das frei"; covers DCM-CHAT-34 and MAANA-MCP-4 in this order; static clients plus ChatGPT pattern, DCR deferred).

## Completion

- Release: django-core-micha 3.63.0 (additive, no migrations). MAANA-MCP-4 pins this version.
- Routing: codex/gpt-6.1-terra (medium) implemented; review round 1 by codex terra (envelope, regression, tests, sec_review) and luna (duplication).
- Findings (4 raised, 1 accepted): envelope "version not bumped" rejected (bump made after the review snapshot; pyproject 3.63.0 and CHANGELOG are in the landing); regression "406 for Accept text/html only" rejected (WO requires a JSON error, browsers send */* and are served); tests "cross-spelling resource" accepted and fixed (authorize and redeem with each spelling, 8 cases); duplication and sec_review none.
- Own diff pass: matches Part A; no scope creep; pattern grammar (https prefix, single segment, no `%`, `?`, `#`, userinfo) boundary covered by tests; transport alias uses the same view and bearer authentication.
- Tests: affected set 97 of 97 green (`tests.py --scope backend`, venv on PATH); acceptance T1, T2 pass.
- Pre-existing red: none seen. Part B: accurate



<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-34-T1 | T | pass | 2026-12-10 22:38 | .claude/scratch/acceptance-DCM-CHAT-34 @971270b+9a30d762; scope backend, 27 tests, batched x2; shared batch wall 26.41s; reported test time 23.86s; files/classes: src.django_core_micha.assistant.tests.test_mcp_actions 3.52s, src.django_core_micha.assistant.tests.test_mcp_client_compatibility 6.11s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.29s, src.django_core_micha.assistant.tests.test_mcp_oauth 0.40s, src.django_core_micha.assistant.tests.test_mcp_object_grants 4.17s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.01s, src.django_core_micha.assistant.tests.test_mcp_route_availability 0.40s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 3.95s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-34-T2 | T | pass | 2026-12-10 22:38 | .claude/scratch/acceptance-DCM-CHAT-34 @971270b+9a30d762; scope backend, 66 tests, batched x2; shared batch wall 26.41s; reported test time 23.86s; files/classes: src.django_core_micha.assistant.tests.test_mcp_actions 3.52s, src.django_core_micha.assistant.tests.test_mcp_client_compatibility 6.11s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.29s, src.django_core_micha.assistant.tests.test_mcp_oauth 0.40s, src.django_core_micha.assistant.tests.test_mcp_object_grants 4.17s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.01s, src.django_core_micha.assistant.tests.test_mcp_route_availability 0.40s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 3.95s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->