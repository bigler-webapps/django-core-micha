# DCM-CHAT-29 Revalidate earlier tool results before they are sent again

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 3** (shared-core chat disclosure behaviour).

### Goal and outcome

An app can bind a tool result to an app-owned authorization and have the shared assistant stop sending that result to the provider once the authorization no longer holds. The first consumer is [MAANA-CHAT-24](../../maana/work-orders/MAANA-CHAT-24.md): a released interview excerpt may be used only while its release window and the current access allow it, and a saved lookup result alone gives no authority to send its text again.

Today, in an ordinary chat, an earlier plain tool result is re-sent without any app check:

- on the Anthropic and OpenAI API routes, within a turn, every continuation request carries all earlier tool results of that turn;
- on the Claude CLI route, a resumed CLI session carries the tool results of all earlier turns until the session is rebuilt.

The only levers an app has are whole-chat access loss, per-invocation tool authorization, or a `ProtectedPayload`, which forces protected mode and is refused on the CLI route.

### Scope

- **Validity reference.** A tool handler can attach an app-defined validity reference to the result it returns. Results without a reference behave exactly as today.
- **Validity hook.** A new server-side hook, resolved like the other `DCM_ASSISTANT_*` hooks, receives the chat, the user and the references in question and answers which of them are still valid. The browser and the provider cannot supply or override the answer. A raising hook or an invalid answer counts as "not valid" for every reference asked about.
- **API routes (Anthropic, OpenAI).** Before every continuation request within a turn, the core asks the hook about the references of the tool results that request would carry. The content of each result that is no longer valid is replaced by a short neutral notice that the material is no longer released, and the turn continues. The model may request the material again through the normal tool path, which applies the handler's own authorization.
- **Claude CLI route.** Before resuming a saved CLI session, the core asks the hook about all references that session carries. If any is no longer valid, the session is not resumed; it is rebuilt from the stored history as an existing rebuild would be. While a CLI turn is running, the core cannot replace content inside the CLI session; the existing periodic access recheck also asks the hook about the references gathered in that turn and cancels the turn when one is no longer valid, with the existing cancellation behaviour.
- **Stored references.** The references needed for the CLI resume decision are stored with the turn. The stored form holds references only, never the tool result text.
- **Other attempts.** Structured repair and summaries keep their current behaviour; neither currently replays tool results on the API routes. Document this.
- **Docs.** Document the reference, the hook, the notice and the per-route behaviour in `docs/design/assistant-chat.md`, and the relation to protected payloads in `docs/design/assistant-masking.md`. Additive minor release with a changelog entry and the version bump.

### Non-goals

- No retroactive redaction of assistant answers that restate earlier tool output.
- No change to protected chats (DCM-PRIV-4, DCM-PRIV-5) beyond keeping them working; a `ProtectedPayload` keeps its own receipts and recheck.
- No new provider route, no MCP change, no UI change, no change to how the CLI talks to the MCP bridge.
- No Maana code. The Maana integration (references for excerpt and project lookups, the hook, the ten-turn window) stays in MAANA-CHAT-24.

### Existing capabilities

`TOOL_REGISTRY` and `TOOLS_FOR_CHAT` handlers, the `GROUP_CATALOGUE` per-invocation authorization, the periodic access recheck with `TURN_VALIDITY`, the CLI session rebuild triggers (summary, `session_rebuild_tokens`, `PROMPT_VERSION`, source change) and the PRIV-4 `DisclosureSession.recheck` before dispatch.

### Risks

A missed continuation path would keep re-sending a revoked result. The CLI route can only be stopped, not edited, inside a running turn. A slow or failing hook adds latency or ends turns. Storing references must not leak tool content.

### Required tests to write

Use a fake provider and fake CLI with synthetic tool output.

- API routes, each provider: a result with a reference that becomes invalid between two continuation requests of the same turn is replaced by the notice in the second request and the turn completes; a still-valid reference and a result without a reference are sent unchanged; a raising hook replaces every referenced result.
- CLI: a saved session whose stored references include one that is no longer valid is rebuilt instead of resumed, and the rebuilt request carries no earlier tool result; a session with only valid references resumes; a running CLI turn whose gathered reference becomes invalid is cancelled by the access recheck.
- Stored references contain no tool result text.
- Regression: chats without references, protected chats and repair rounds keep their current request contents.

## B. Implementation map

- Tool invocation and result handling: `src/django_core_micha/assistant/drivers/base.py` (`invoke_tool`, dispatch authorization).
- API continuation loops: `src/django_core_micha/assistant/drivers/anthropic_api.py`, `src/django_core_micha/assistant/drivers/openai_api.py`.
- CLI resume and session id: `src/django_core_micha/assistant/drivers/claude_cli.py`; resume decision, rebuild triggers, access watcher and turn finish in `src/django_core_micha/assistant/turns.py`.
- Hook resolution: `src/django_core_micha/assistant/hooks.py`.
- Turn storage: `src/django_core_micha/assistant/models.py`, new migration after `0016`.
- History builder (replays texts only): `src/django_core_micha/assistant/history.py`.
- Docs and release: `docs/design/assistant-chat.md`, `docs/design/assistant-masking.md`, `CHANGELOG.md`, `pyproject.toml`.
- Existing tests to extend or mirror: `src/django_core_micha/assistant/tests/test_provider_execution.py`, `test_cli_pre_init.py`, `test_access_recheck.py`, `test_tool_handlers.py`.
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

Luna implements (operator standing rule). Tier 3 backend flow with independent review including the security lens. Check overlap with DCM-CHAT-27 (register still `in-progress`) in the turn and driver paths before dispatch.

## Verification

Affected assistant, driver, disclosure and permission checks through `tests.py`; the full backend scope takes about 21 minutes since DCM-DX-27. Run the gate with `django-core-micha\.venv-test\Scripts` first on PATH in POSIX form (memory note dcm-gate-from-git-bash). Record the published version and the contract section for MAANA-CHAT-24.

## Register + commit

Register row, completion with review line and Part B accuracy, single-line commit, push to `main`; report version and commit to the coordination session.

## Gate record

Scope decisions by the operator 2026-12-01 (coordination session): routes "API und CLI", mechanism "Referenz + Prüf-Hook", invalid result "Platzhalter, weiter". The CLI running-turn cancellation follows from the CLI route and was presented with the Envelope.

Gate #1 approved by the operator 2026-12-02 (chat in the coordination session: "Freigeben, starten").

## Completion

Released as 3.54.0 (additive minor). Contract for consumers: `docs/design/assistant-chat.md`, section "Revalidating plain tool results"; relation to protected payloads in `docs/design/assistant-masking.md`, section "Plain tool result validity".

- **Built.** `ToolResult(content, sources, validity_reference)` (`assistant/hooks.py`) returned by a tool handler; hook `DCM_ASSISTANT_TOOL_RESULT_VALIDITY(chat, user, references) -> list[bool]` (server-side, fail-closed: missing hook, exception or malformed answer = every reference invalid; `assistant/tool_validity.py`). API routes (OpenAI, Anthropic): referenced results are rechecked before every continuation request and an invalid one is replaced by `This material is no longer released.`. CLI: stored references (`AssistantTurn.tool_validity_references`, migration 0017, references only, never result text) are checked before resuming a saved session (any invalid: rebuilt from stored text history); the running-turn access recheck also asks the hook and cancels the turn (the saved session is dropped).
- **Built differently from the Envelope.** The CLI tool bridge additionally checks the new reference before the result is written to the CLI and answers the neutral notice when it is already invalid (finding of the security lens, closes the window until the periodic recheck). The envelope lens flagged it as outside the CLI scope; kept deliberately, no protocol change, the answer content only.
- **Carried (not fixed).** Model-authored text earlier in the turn, including tool-call arguments that restate released material, is not redacted (non-goal: no retroactive redaction); documented, row in `work-orders/carried.md`.
- **Self-check (Envelope pass).** Goal met on all four routes; no extra behaviour beyond the bridge check above; required tests all present (provider revoke/valid/raise per route, mixed and two-reference cases, CLI resume/rebuild/running cancel, session cleared on revoke and failure, stored references without tool text through the real bridge, regressions for no-reference, protected and repair).
- **Tests.** Full dcm backend scope through `tests.py --wo DCM-CHAT-29`: final state 2489 listed, 2489 green, 0 red (greens from three tree ids: the full run on the implementer's tree, the assistant directory rerun on the final tree, one billing test). Pre-existing red: `billing/tests/test_domain.py::test_token_grant_expiry_purchase_and_idempotent_debits` failed once under machine load (grant expiry of 1 s) and passed on its recorded rerun; fixed in this WO by a 5-minute expiry, no behaviour change.
- **Review.** Round 1 (all five lenses): 6 findings after deduplication (1 code defect in the CLI bridge, 5 test gaps), all accepted and fixed in one fix dispatch. Round 2 (closing, all five lenses): 4 findings, 2 test gaps accepted and fixed, 1 deliberately rejected (bridge check, above), 1 carried. Fixes after the closing pass: two test files corrected by the Orchestrator (context test assertion, billing expiry); no further review.
- **Models.** Implementation `codex/gpt-6.1-terra` effort high (RAN lines recorded by `run-worker.py`); fix dispatches `codex/gpt-6.1-terra` effort medium; lenses `gpt-6.1-terra` and `gpt-6-luna` (duplication). After 23:50Z Codex was exhausted: the two final test corrections were done by the Orchestrator (parent fallback, codex exhausted 2026-12-02), reviewed by nobody beyond the round-2 pass (test-only, small, inspected).
- **Part B: accurate** (the new module `assistant/tool_validity.py` and three test files were additions, not corrections).
