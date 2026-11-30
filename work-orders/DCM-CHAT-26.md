# DCM-CHAT-26 — Restore chat authorization at tool lookup

## A. Envelope

**Tier 3.** This corrective change affects the shared assistant core and the authorization contract for chat tool results.

### Goal and expected outcome

Restore the ordinary chat tool behavior for Anthropic API, OpenAI API and Claude CLI. In Maana, current permissions are checked when the app performs a lookup. A withdrawal or expiry prevents further lookups under that release. A provider continuation within the same answer may use the result already returned to that turn under the existing chat lifecycle.

### Existing capabilities and evidence

DCM already checks chat access before the first request and periodically during a turn. Maana's existing lookup handlers check project access and current releases. DCM 3.49.0 introduced the extra opt-in provider-boundary contract and CLI restrictions in `1ce612e`. Maana has not adopted that contract. The lookup and expiry work remains in MAANA-CHAT-24.

### Scope and contract

- Remove the additional protected-result checks and opt-in plumbing that `1ce612e` introduced for ordinary Anthropic and OpenAI tool calls and continuations. Remove the private provenance bookkeeping and test scaffolding used solely by that contract. Verify that no consumer has adopted the newly introduced opt-in before removing its public settings and types.
- Remove the additional Claude CLI tool and resume restrictions introduced in `1ce612e`. Restore the existing tool eligibility, process and session rules. Preserve the selected model and route.
- Retain the pre-existing chat and project access checks, lookup authorization, cancellation, hosted-analysis safeguards, structured repair, transcript and summaries. Limit the corrective diff to the additions from DCM-CHAT-26, without reverting unrelated changes.
- Update the consumer documentation and changelog and publish the correction through the existing DCM release path. MAANA-CHAT-24 relies on Maana's checks at lookup time. It has no functional dependency on the retired DCM contract or a pin bump for that contract. UCM requires no change.

### Risks

The corrective diff must distinguish the new ordinary-chat checks from the pre-existing hosted-analysis and live access safeguards. An already returned result stays available to its running provider turn under the existing behavior. Every new app lookup uses current authorization.

### Required tests to write

- With fake Anthropic and OpenAI clients, exercise ordinary tool execution and a multi-step continuation using an already returned result. A new tool invocation must still run the app's current authorization check, and a refused lookup must not return the protected text.
- Verify that Claude CLI starts, invokes tools allowed by existing policy and resumes a valid session. Keep the existing denial and cancellation coverage.
- Verify the existing live access recheck, structured repair and hosted-analysis continuation safeguards. Maana separately tests the expiry boundary, withdrawal and source version at lookup time.

## B. Implementation map

- Assistant tool registration, invocation and DCM-CHAT-26 provenance — `src/django_core_micha/assistant/hooks.py`, `src/django_core_micha/assistant/drivers/base.py`, `src/django_core_micha/assistant/drivers/tool_result_provenance.py`.
- Turn validity, dispatch and routing — `src/django_core_micha/assistant/turns.py`, `src/django_core_micha/assistant/catalogue.py`.
- Request and tool continuation boundaries — `src/django_core_micha/assistant/drivers/anthropic_api.py`, `src/django_core_micha/assistant/drivers/openai_api.py`, `src/django_core_micha/assistant/drivers/claude_cli.py`.
- Existing coverage — `src/django_core_micha/assistant/tests/test_protected_tool_results.py`, `src/django_core_micha/assistant/tests/test_protected_turn_outcomes.py`, `src/django_core_micha/assistant/tests/test_tool_result_provenance.py`, `src/django_core_micha/assistant/tests/test_access_recheck.py`, `src/django_core_micha/assistant/tests/test_provider_execution.py`, `src/django_core_micha/assistant/tests/test_cli_bridge_answer.py`.
- Consumer contract and package references — `docs/design/assistant-chat.md`, `pyproject.toml`, `CHANGELOG.md`. Existing backend test configuration — `project.yaml`.
- Scope reference — original implementation `1ce612e` and Maana's separately scoped MAANA-CHAT-24.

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

Run the affected assistant and security-inventory tests through the declared backend scope. Record ordinary API and CLI behavior and preservation of pre-existing access checks. Review the corrective diff against `1ce612e` and confirm the corrected package is available.

## Gate record

Prior envelope: Gate #1 approved by the operator 2026-11-30 (handover of DCM-CHAT-26 for implementation).

Prior envelope scope amendment on 2026-11-30: server-owned provenance and the additional tests described in Part A; unknown provenance remains fail-closed on the API paths.

Gate #1 approved by the operator 2026-11-30 (handover of the corrective implementation): remove the additional provider-boundary checks for all chat providers, with Maana checking permission at each lookup.

Gate #1 clarification approved by the operator 2026-11-30: Claude CLI may resume a prior session containing previously received tool results after withdrawal; new lookups remain subject to current authorization.

The operator explicitly excepted the 56 deleted historical tests from the backend gate on 2026-11-30 and authorized landing and publication. They belonged solely to the removed contract; current backend runs had no failures.

## Corrective implementation status

The operator authorized the hook's readable-patch procedure after the initial stdin-patch denial. The corrective implementation and independent reviews are complete; the operator excepted the 56 removed historical tests from the backend gate. A local source search and GitHub code search in bigler-webapps found no consumer use outside DCM; unknown external consumers remain unverified.

- Review rounds 4 and 5 follow the operator-approved corrective Envelope and CLI clarification. Lenses: envelope, regression, duplication, tests, sec_review; codex/gpt-6.1-terra except duplication codex/gpt-6-luna. The deliberately restored API and CLI behavior permits previously disclosed results to be reused after revocation; the operator approved both the correction and the CLI session consequence. Removal of the 3.49.0 public types is an incompatible change for any unidentified external adopter. Round 4's hosted-continuation and former-policy test gaps were addressed; round 5's repeated test concerns are covered by turn-level tests in `test_session_upkeep.py`. Part B: accurate.
- Two complete backend executions reported zero test failures: 2,269 tests and 2,271 tests respectively, each with three skipped. Neither passed the assembled gate: the reused WO's earlier completed test list still includes 56 tests deliberately removed with the retired contract. `test_gate.py` marks absent units missing and provides no removal mechanism; both runs also observed parallel tree changes. Logs: workspace `.claude/scratch/tests-django-core-micha-20261130-105459/backend.log` and `tests-django-core-micha-20261130-110726/backend.log`. The gate remains INCOMPLETE; the operator explicitly excepted those 56 removed tests. Subsequent commits through 49a4bc8 change only the DCM-PRIV-4 work-order document.
- Foreign open paths observed during the work: `.claude/` (unknown owner) and `work-orders/DCM-PRIV-4.md` and shared register changes (DCM-PRIV-4); leave to the owning session. Parallel commits 0342114, 2d3461b and 5ff9dff changed HEAD while tests ran.

## Completion of the original implementation

- The original implementation landed as `1ce612e` and the register closed in `5943731`. Its additional API checks and CLI restrictions are superseded by the revised scope above. The corrective implementation and its verification are pending.

- Resolved by the approved scope amendment: provenance is recorded server-side for in-turn tool results. Unmarked prebuilt tool results fail closed, and ordinary in-turn results retain their behavior.
- Part B: accurate. Initial implementation: codex/gpt-6.1-terra medium, returned blocked without changes; retry at high due to cross-provider authorization complexity. Further fix dispatches: codex/gpt-6.1-terra medium.
- Review rounds 1 and 2: envelope, regression, duplication, tests, sec_review; OpenAI codex/gpt-6.1-terra except duplication codex/gpt-6-luna. Closing review retained the history compatibility defect and identified two test gaps; tests for those gaps were added after review. Security lens reported no findings. No release or landing.
- First backend scope could not run: global installed package shadowed the checkout. With the documented test virtualenv on PATH, the full backend scope was stopped after 807 seconds, RESULT: BLOCKED. Its captured output subsequently showed progress to 75%; CPU activity and that output do not establish a hang.
- An assistant-only run reported 312 tests, zero failures and one skipped, but was not accepted as gate evidence because the tree changed and no full run had fixed the test list.
- A repeat on the stable tree reported 311 passed, one skipped, zero failures; RESULT: FAIL because the full backend gate has no fixed test list. Log: `.claude/scratch/tests-django-core-micha-20261130-094606/backend.log` in the workspace.
- Following the scope amendment, review round 3 ran under the operator-approved Envelope change: envelope, regression, duplication, tests and sec_review; the tests lens identified missing provider-payload assertions, subsequently added. No security, regression, duplication or Envelope findings in that round. Full backend gate: 2,318 tests, zero failures, three skipped, PASS on tree `7a71361+082679a4`; after the test-only fix, 39 affected tests passed on `7a71361+acde210a` and the assembled backend gate remained GREEN.
- Foreign open: `.claude/`, owner unknown; leave untouched and coordinate with its owner.
