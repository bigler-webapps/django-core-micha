# DCM-CHAT-26 — Reauthorize protected chat tool results before provider requests

## A. Envelope

**Tier 3.** This change affects authorization before external disclosure in the shared assistant core. Maana is the first adopter.

### Goal and expected outcome

An app can require current authorization whenever an Anthropic or OpenAI chat API request includes a protected tool result. If a release is withdrawn or the original result no longer meets the app's policy, a subsequent API request containing that result must be prevented. The same rule applies before the result's first API request and whenever a continuation would send it again.

### Existing capabilities and evidence

DCM 3.48.3 already checks chat access before the first request and periodically during a turn. Its ordinary Anthropic and OpenAI tool loops retain tool results in request history, but the provider-boundary authorization callbacks are currently enabled only for hosted analysis. Maana's existing tool hook checks current releases at lookup time. UCM already renders assistant failure states. The running local Maana backend was verified to have DCM 3.48.3 installed.

### Scope and contract

- Provide an opt-in server-side contract for a host app to declare protected tool results and reauthorize the exact protected results included in each outgoing Anthropic or OpenAI chat request. The host must be able to identify the original disclosed items under its own current domain rules. Pass trusted server-side identity and app-owned references to the authorization check. Do not use the model output, client-supplied authority, or the existence of a stored result as proof of permission.
- The server alone records tool-result provenance at execution time, associating each result with the registered tool and whether it is protected. Provenance is not derived from model output, client input or result content and is not exposed to the model. Permit ordinary results with trusted provenance; reauthorize protected results; reject results whose provenance is unknown, including results from before this contract or opt-in.
- Check at the provider request boundary, after tool execution and adjacent to sending. Cover ordinary tool continuations, including a request that contains both a newly returned result and earlier results. A revocation committed before the check must be observed. A denied, unrecognized, or unverifiable result, or an authorization failure, stops the continuation before a provider request containing it. Use the existing safe failure or cancellation behavior and omit protected content from diagnostics. A request already in flight remains subject to the existing cancellation behavior.
- Preserve behavior for tools and apps that do not opt in. Preserve the existing hosted-analysis safeguards, turn handling, summaries and stored transcript. This contract governs raw protected tool output at the provider boundary. It does not change group grants, retroactively redact chat text, or restore the group lifecycle removed by DCM-CHAT-24.
- Keep Claude CLI available under the existing chat access, tool eligibility and session-resume rules. Remove the CLI-only tool and resume restrictions introduced by this work order in `1ce612e`. Enabling API reauthorization must not change CLI behavior or switch the model or provider. The API provider-boundary guarantee applies to the two API drivers.
- Document the opt-in app contract, failure behavior and API coverage. Deliver a published compatible DCM release through the existing release path. Maana's exact pin and the adapter for project access, active grants, source version and excerpt lifetime are the dependent MAANA-CHAT-24 integration. The Maana integration requires its own scope approval and verification of the installed DCM version. No UCM change is needed for this contract.

### Risks

A check performed before the tool runs, or applied only to the latest result, can miss a result sent by an API continuation after a revocation. Keep the API opt-in isolated from the CLI lifecycle and existing model selection.

### Required tests to write

- Use fake Anthropic and OpenAI clients. On each driver, allow a protected result to be sent, then revoke access before a later continuation that would include it alongside a new result. Assert that no outbound request containing the revoked result is made and the turn exits through the safe failure path. Verify the same guard when access is revoked after lookup but before the first result is sent.
- Verify successful multi-step continuations and multiple protected results. Verify that a hook error or an unverifiable result prevents the request and leaves diagnostics free of the synthetic protected content. Use ordered synthetic events and recorded request bodies rather than a timed race or a real provider.
- Verify an ordinary result with trusted provenance is accepted, forged provenance in result content is ignored, an unmarked result is rejected, and a mixed protected/ordinary history is stopped when protected access is revoked.
- With API reauthorization enabled, verify that Claude CLI can start, invoke tools permitted by its existing access rules, and resume a valid existing session. Keep the existing CLI denial cases for disallowed tools and invalid sessions, and verify that non-opted-in API tools retain their behavior.
- Keep coverage of the existing access recheck, structured repair and hosted-analysis continuation contracts. Downstream Maana verifies the expiry boundary, immediate withdrawal and source version with a fake provider on the published pin.

## B. Implementation map

- Assistant tool registration and invocation — `src/django_core_micha/assistant/hooks.py`, `src/django_core_micha/assistant/drivers/base.py`.
- Turn validity, dispatch and routing — `src/django_core_micha/assistant/turns.py`, `src/django_core_micha/assistant/catalogue.py`.
- Request and tool continuation boundaries — `src/django_core_micha/assistant/drivers/anthropic_api.py`, `src/django_core_micha/assistant/drivers/openai_api.py`, `src/django_core_micha/assistant/drivers/claude_cli.py`.
- Existing provider and route coverage — `src/django_core_micha/assistant/tests/test_protected_tool_results.py`, `src/django_core_micha/assistant/tests/test_protected_turn_outcomes.py`, `src/django_core_micha/assistant/tests/test_access_recheck.py`, `src/django_core_micha/assistant/tests/test_cli_bridge_answer.py`.
- Consumer contract and package references — `docs/design/assistant-chat.md`, `pyproject.toml`, `CHANGELOG.md`. Existing backend test configuration — `project.yaml`.
- First consumer and adoption boundary — Maana's separately scoped MAANA-CHAT-24, currently pinned to DCM 3.48.3.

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

### Verification

Run the affected assistant and security-inventory tests through the declared backend scope. Record the API provider-boundary evidence and CLI tool and resume parity. Review the corrective diff and confirm availability of the corrected package before downstream adoption.

## Gate record

Prior envelope: Gate #1 approved by the operator 2026-11-30 (handover of DCM-CHAT-26 for implementation).

Prior envelope scope amendment on 2026-11-30: server-owned provenance and the additional tests described in Part A; unknown provenance remains fail-closed on the API paths.

The operator requested correction of the Claude CLI scope in the work order. The corrective implementation awaits its Orchestrator handover.

## Completion of the original implementation

- The original implementation landed as `1ce612e` and the register closed in `5943731`. Its CLI restriction is superseded by the revised scope above. The corrective implementation and its verification are pending.

- Resolved by the approved scope amendment: provenance is recorded server-side for in-turn tool results. Unmarked prebuilt tool results fail closed, and ordinary in-turn results retain their behavior.
- Part B: accurate. Initial implementation: codex/gpt-6.1-terra medium, returned blocked without changes; retry at high due to cross-provider authorization complexity. Further fix dispatches: codex/gpt-6.1-terra medium.
- Review rounds 1 and 2: envelope, regression, duplication, tests, sec_review; OpenAI codex/gpt-6.1-terra except duplication codex/gpt-6-luna. Closing review retained the history compatibility defect and identified two test gaps; tests for those gaps were added after review. Security lens reported no findings. No release or landing.
- First backend scope could not run: global installed package shadowed the checkout. With the documented test virtualenv on PATH, the full backend scope was stopped after 807 seconds, RESULT: BLOCKED. Its captured output subsequently showed progress to 75%; CPU activity and that output do not establish a hang.
- An assistant-only run reported 312 tests, zero failures and one skipped, but was not accepted as gate evidence because the tree changed and no full run had fixed the test list.
- A repeat on the stable tree reported 311 passed, one skipped, zero failures; RESULT: FAIL because the full backend gate has no fixed test list. Log: `.claude/scratch/tests-django-core-micha-20261130-094606/backend.log` in the workspace.
- Following the scope amendment, review round 3 ran under the operator-approved Envelope change: envelope, regression, duplication, tests and sec_review; the tests lens identified missing provider-payload assertions, subsequently added. No security, regression, duplication or Envelope findings in that round. Full backend gate: 2,318 tests, zero failures, three skipped, PASS on tree `7a71361+082679a4`; after the test-only fix, 39 affected tests passed on `7a71361+acde210a` and the assembled backend gate remained GREEN.
- Foreign open: `.claude/`, owner unknown; leave untouched and coordinate with its owner.
