# DCM-CHAT-33 · Object scopes for assistant group grants (chat and MCP)

# A. Envelope

## Goal and expected outcome

- Ziel: an app can let its users limit read access to selected objects of an app-declared object scope (first use: the interviews of a Maana project), stored per chat and per MCP connection, with an "all" state that also covers objects added later.
- Expected outcome:
  - The group catalogue contract accepts app-declared object scopes (scope id, label, the scope's current objects with id and label) and a reference from a group to one scope.
  - A chat stores per scope either `all` or an explicit list of object ids. The group-grants GET returns the scopes, their objects and the stored selection; the PUT accepts the selection together with the group ids under the existing revision check and refuses unknown object ids.
  - The MCP consent GET returns the scopes of the chosen project; the consent POST accepts a selection per scope; the connection stores it; the connections list returns it. An existing connection's selection changes only through a new consent.
  - Every chat tool call, the chat turn context and every MCP action receive the effective selection per scope: `all` resolved to the scope's current objects, an explicit list intersected with the current objects. A removed object drops out; an unset or malformed selection means no objects (fail closed).
  - Apps whose catalogue declares no object scope behave exactly as before (Cinevia, cockpit).
- Existing capabilities: the assistant group catalogue and grants (`group_grants.py`, `grant_revision`, stale check), member `selectors` passed to the turn context, the MCP consent snapshot, `MCPConnection.group_ids` and the MCP argument check (`mcp_service.py`). `SHARED_CAPABILITIES.md` and ui-core-micha offer no object selection.

## Scope + non-goals

- In scope: catalogue contract and validation, chat and connection storage with additive migrations, the group-grants and MCP consent/connections API, the effective selection for chat and MCP, `docs/design/assistant-chat.md` and `docs/design/assistant-mcp.md`, a minor release.
- Decisions (operator, 2026-12-10): `all` includes objects added later; the panel UI is UCM-CHAT-28; there is no grant-change notification hook and no app hook for the initial selection of a new chat.
- Fixed contract details: at most 10 scopes per catalogue and 500 objects per scope; object ids follow the existing catalogue id format; adding or removing an object in a scope does not make an open grants panel stale, saving revalidates the ids.
- Non-goals / do-not-touch: no UI; no consumer adoption (MAANA-CHAT-27, MAANA-MCP-3); no change to protected categories, masking or the release check; no endpoint to edit an existing connection's selection; no change to write confirmation semantics.
- Carried: none.

## Tier · precondition / gate

- Tier 3: a change inside shared-core that sets the authorization boundary of assistant and MCP reads. Effort: 6/10.
- Precondition: none. UCM-CHAT-28, MAANA-CHAT-27 and MAANA-MCP-3 build on the released contract.
- Rollback stance: forward-only once a consumer stores selections (an older core would ignore them and widen reads); a consumer rolls the pin back only together with its own adoption.

## Risks

- A resolution error that treats a broken or missing selection as "all" exposes every object of the scope; the evidence below targets this boundary first.
- Object lists in the catalogue revision would make every new object stale every open panel.
- Large scopes (500 objects) enlarge the grants GET and the consent page; the limits above cap them.

## Required evidence

- New `src/django_core_micha/assistant/tests/test_object_grants.py`: scope validation (limits, ids, group reference); chat PUT/GET round trip for `all`, explicit list and empty list; unknown id refused; removed object dropped from the effective selection; malformed stored value grants nothing; `all` covers an object added after saving (prototype OBJ-T3); a revision conflict still returns 409; a catalogue without scopes yields the previous projection unchanged.
- New `src/django_core_micha/assistant/tests/test_mcp_object_grants.py`: consent GET lists scopes and objects; POST stores the selection; the connections list returns it; an MCP action receives only the selected objects (core part of OBJ-T2); a removed object or a catalogue change never widens the stored selection (OBJ-T4); denying stores nothing.
- Existing suites stay green: `test_group_catalogue_validation.py`, `test_group_context_filtering.py`, `test_live_group_boundaries.py`, `test_live_group_intersection.py`, `test_live_group_migration.py`, `test_actor_chat_authorization.py`, `test_mcp_actions.py`, `test_mcp_oauth.py`, `test_mcp_disclosure.py`, `test_mcp_transport_contract.py`, `test_mcp_permissions.py`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Catalogue validation and projection: `src/django_core_micha/assistant/group_grants.py:15-51`, `:55` (catalogue revision), `:60-86` (stored grants, save), `:110-141` (`_allowed`, `tool_authorization`).
- Models: `src/django_core_micha/assistant/models.py:12-13` (`group_grants`, `grant_revision`), `:84-97` (`MCPConnection`); migration precedents `migrations/0010_chat_group_grants.py`, `migrations/0013_live_group_grants.py`.
- Chat API: `src/django_core_micha/assistant/group_grant_views.py:14-69` (PUT serializer, revision check).
- Chat context and tools: `src/django_core_micha/assistant/hooks.py:89-111` (turn context, `allowed_selectors` precedent), `src/django_core_micha/assistant/drivers/base.py:148-163` (tool authorization, handler call).
- MCP: `src/django_core_micha/assistant/mcp_actions.py:28-45` (`MCPActionContext`), `:97-125` (catalogue, `display_groups`), `:193-210` (`consent_snapshot`), `:259-275` (connection write), `:324-337` (current authorization); `src/django_core_micha/assistant/mcp_views.py:135-197` (authorize GET/POST), `:250-270` (connections list); `src/django_core_micha/assistant/mcp_service.py:15-52` (argument check), `:79-98`.
- Docs: `docs/design/assistant-chat.md:176-184`, `docs/design/assistant-mcp.md:19-41`.
- Test support: `src/django_core_micha/assistant/tests/mcp_test_support.py:108-115`.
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

Tier 3: envelope, regression, duplication and tests lenses plus the security lens (authorization boundary, fail-closed resolution, MCP consent exposure).

## Verification

Run the acceptance protocol `work-orders/DCM-CHAT-33.acceptance.json` and the affected set through `tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-33 --select <file>`. Prototype criteria OBJ-T3 and OBJ-T4 and the core part of OBJ-T2 (`ui-core-micha/work-orders/assets/app-prototype.html@5bc02e7`) are proven here.

## Register + commit

Land on `main` with a minor version bump (additive contract) and publish; record the release version in Completion for the consumer WOs.

## Gate record

Gate #1 approved by the operator 2026-12-10 ("Freigegeben, starte DCM-CHAT-33"; covers DCM-CHAT-33, UCM-CHAT-28, MAANA-CHAT-27, MAANA-MCP-3 in this order).

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-33-T1 | T | pass | 2026-12-10 17:36 | .claude/scratch/acceptance-DCM-CHAT-33 @103e0cd+090ddcd3; scope backend, 18 tests, batched x3; shared batch wall 41.44s; reported test time 37.77s; files/classes: src.django_core_micha.assistant.tests.test_actor_chat_authorization 2.35s, src.django_core_micha.assistant.tests.test_group_catalogue_validation 0.60s, src.django_core_micha.assistant.tests.test_group_context_filtering 0.14s, src.django_core_micha.assistant.tests.test_live_group_boundaries 0.23s, src.django_core_micha.assistant.tests.test_live_group_intersection 0.10s, src.django_core_micha.assistant.tests.test_live_group_migration 3.09s, src.django_core_micha.assistant.tests.test_mcp_actions 5.21s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.21s, src.django_core_micha.assistant.tests.test_mcp_oauth 1.50s, src.django_core_micha.assistant.tests.test_mcp_object_grants 5.18s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.02s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 6.06s, src.django_core_micha.assistant.tests.test_object_grants 8.07s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-33-T2 | T | pass | 2026-12-10 17:36 | .claude/scratch/acceptance-DCM-CHAT-33 @103e0cd+090ddcd3; scope backend, 11 tests, batched x3; shared batch wall 41.44s; reported test time 37.77s; files/classes: src.django_core_micha.assistant.tests.test_actor_chat_authorization 2.35s, src.django_core_micha.assistant.tests.test_group_catalogue_validation 0.60s, src.django_core_micha.assistant.tests.test_group_context_filtering 0.14s, src.django_core_micha.assistant.tests.test_live_group_boundaries 0.23s, src.django_core_micha.assistant.tests.test_live_group_intersection 0.10s, src.django_core_micha.assistant.tests.test_live_group_migration 3.09s, src.django_core_micha.assistant.tests.test_mcp_actions 5.21s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.21s, src.django_core_micha.assistant.tests.test_mcp_oauth 1.50s, src.django_core_micha.assistant.tests.test_mcp_object_grants 5.18s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.02s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 6.06s, src.django_core_micha.assistant.tests.test_object_grants 8.07s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-33-T3 | T | pass | 2026-12-10 17:36 | .claude/scratch/acceptance-DCM-CHAT-33 @103e0cd+090ddcd3; scope backend, 69 tests, batched x3; shared batch wall 41.44s; reported test time 37.77s; files/classes: src.django_core_micha.assistant.tests.test_actor_chat_authorization 2.35s, src.django_core_micha.assistant.tests.test_group_catalogue_validation 0.60s, src.django_core_micha.assistant.tests.test_group_context_filtering 0.14s, src.django_core_micha.assistant.tests.test_live_group_boundaries 0.23s, src.django_core_micha.assistant.tests.test_live_group_intersection 0.10s, src.django_core_micha.assistant.tests.test_live_group_migration 3.09s, src.django_core_micha.assistant.tests.test_mcp_actions 5.21s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.21s, src.django_core_micha.assistant.tests.test_mcp_oauth 1.50s, src.django_core_micha.assistant.tests.test_mcp_object_grants 5.18s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.02s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 6.06s, src.django_core_micha.assistant.tests.test_object_grants 8.07s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
### Landing notes

- Release: django-core-micha 3.62.0 (additive; migrations 0019 chat, 0020 MCP connection). Consumer WOs pin this version.
- Routing: implementation codex/gpt-6.1-terra in two chunks (chat+catalogue; MCP) plus two fix dispatches; Orchestrator added the MCPConnection field and migration 0020 after the dispatch do-not-touch list blocked chunk 2, and one line in `invoke_tool` (stale `allowed_objects` removal) after the closing review.
- Round 1: envelope, regression, duplication, tests, sec_review: 1 blocker (unset chat defaulted to `all`), 4 defects; all accepted and fixed (unset = nothing; save without selection clears it; `object_selection` in the connections list only when non-empty; scope active only with an available member; tests). Round 2 (closing): 0 blockers, 4 defects: 1 fixed (stale `allowed_objects`), 3 carried (rows in `work-orders/carried.md`).
- Contract notes for consumers: catalogue hook returns `{"groups","object_scopes"}`; groups reference `object_scope`; chat PUT `object_selection`; turn context kwarg `allowed_objects`; tool handler `chat.allowed_objects`; an unset chat selection grants nothing until saved; MCP consent POST `object_selection` (JSON dict, or JSON string in form posts); connections list `object_selection`.
- Self-check of the post-review one-line edit: removes a stale attribute only; affected set rerun.
- Part B: accurate
