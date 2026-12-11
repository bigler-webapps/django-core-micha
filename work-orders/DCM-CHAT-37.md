# DCM-CHAT-37 · MCP consent page receives each read group's object scope

# A. Envelope

## Goal and expected outcome

- Ziel: the consent payload (`GET /api/mcp/authorize/` with `project_id`) carries each read group's `object_scope`, so the consent page (ui-core-micha `ExternalAiConsent` since 4.49.0) can place scoped groups under «Aus den {{label}}» with the «Alle | Auswahl» choice.
- Observed on Maana staging (2026-12-11): the consent page shows every group, including Fragen, Antworten, Codierungen and Interessante Stellen, under «Projektweit» and offers no interview choice, although `selected_scope.object_scopes` is present (the «Namen maskiert» tag shows). The consent projection drops the field the catalogue declares; validation and enforcement of the object selection are correct and unchanged.
- Expected outcome:
  - Every entry in `selected_scope.groups` whose catalogue group declares `object_scope` carries `"object_scope": "<scope id>"`; groups without it carry no such key.
  - Every scope id referenced by a returned group is present in `selected_scope.object_scopes`.
  - Catalogues without object scopes produce exactly today's payload.
  - Nothing else in the payload changes: member projection, availability filtering, `scope_choices`, `selected_group_ids`, the POST contract and the stored grants stay as they are.
- Existing capabilities: `display_groups` and `display_object_scopes` in `assistant/mcp_actions.py`; the catalogue validation in `assistant/group_grants.py` already validates and projects `object_scope`; the `scoped` fixture in `tests/test_mcp_object_grants.py`.

## Scope + non-goals

- In scope: the consent payload projection of read groups, its test, the consent payload description in `docs/design/assistant-mcp.md`, a patch release.
- Non-goals / do-not-touch: which members or groups are returned (unavailable members stay filtered as today), the POST handler and the object selection validation, stored grants, the chat permission surfaces, ui-core-micha, any consuming app.
- Carried: none.

## Tier · precondition / gate

- Tier 3: a change inside shared-core on an OAuth consent surface. Effort: 2/10.
- Precondition: none. UCM-CHAT-31 (ui-core-micha) and the follow-up in MAANA-MCP-6 depend on this release.

## Risks

- The payload is the consent page's only source for the section split; a group shown under «Projektweit» although its reads are scoped misleads the user about what the selection limits. The test asserts the field on the real HTTP response, not on the helper.
- Every consuming app with object scopes (today Maana) changes its consent display on bump; apps without scopes see no change.

## Required evidence

- Extend `src/django_core_micha/assistant/tests/test_mcp_object_grants.py`: with the `scoped` fixture the GET response's `selected_scope.groups` carry `object_scope` `records_scope` and `other_scope` on the two scoped groups, and every referenced id is listed in `selected_scope.object_scopes`; `test_no_scopes_preserves_consent_projection` additionally asserts that no group carries `object_scope`.
- Existing suites stay green: `test_mcp_oauth.py`, `test_mcp_actions.py`, `test_mcp_disclosure.py`, `test_mcp_permissions.py`, `test_object_grants.py`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Consent projection: `src/django_core_micha/assistant/mcp_actions.py:149-165` (`display_groups`), scopes `:141` (`display_object_scopes`), catalogue source `action_catalogue`.
- Consent view: `src/django_core_micha/assistant/mcp_views.py:148-168` (GET builds `selected_scope`).
- Field already validated and projected for grants: `src/django_core_micha/assistant/group_grants.py:51` and `:91-95`.
- Tests: `src/django_core_micha/assistant/tests/test_mcp_object_grants.py:15-40` (`scoped` fixture), `:53-74`; `tests/test_mcp_oauth.py:66` (consent groups shape).
- Contract text: `docs/design/assistant-mcp.md:37`.
- Consumer reading the field: ui-core-micha `src/externalAi/ConsentControls.jsx:32-37`.
- Environment: backend pytest via the repo's test runner.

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

Use the configured implementation route per `orchestrate-codex`. Record actual routing and any fallback. Then continue in the same Orchestrator session with UCM-CHAT-31 (ui-core-micha) and the follow-up in MAANA-MCP-6 (maana), in this order.

## Review routing

Tier 3: envelope, regression, duplication and tests lenses; the security lens for the consent payload and its relation to the stored object selection.

## Verification

Run `work-orders/DCM-CHAT-37.acceptance.json` (T rows through `tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-37 --select <file>`).

## Register + commit

Land on `main` with a patch version bump and publish; record the version in Completion for MAANA-MCP-6.

## Gate record

Gate #1 approved by the operator 2026-12-11 ("Gibst du mir die Übergabetexte?" on the summary of DCM-CHAT-37, UCM-CHAT-31, the MAANA-MCP-6 follow-up and MAANA-TRN-15; covers DCM-CHAT-37, UCM-CHAT-31 and the MAANA-MCP-6 follow-up in this order).

## Completion

- Released as 3.66.1 (patch). Implementer: codex/gpt-6.1-terra (RESULT: DONE; its own test run stalled, the Orchestrator ran the gate).
- Gate: 67 affected tests green (test_mcp_object_grants, test_mcp_oauth, test_mcp_actions, test_mcp_disclosure, test_mcp_permissions, test_object_grants).
- Beyond the literal map: `display_object_scopes` no longer filters by exposed actions, so every scope referenced by a returned read group is listed (Expected outcome bullet 2).
- Review round 1: no findings from any lens. Part B: accurate.
- Version for MAANA-MCP-6: django-core-micha 3.66.1.
