# DCM-PRIV-14 — Claude subscription protection for chat and one-shot completion

## A. Envelope

**Tier 3 · Effort 8/10.** Shared core, permissions, private data and provider costs. Target django-core-micha on main.

### Goal and prerequisites

After DCM-BILL-18 lands, make Claude subscription support under `modes` available to every app before DCM-BILL-19. Ship one backward-compatible minor. Existing deployments keep their contract and permissions on upgrade. No dependency on DCM-BILL-20, DCM-CHAT-38/39, BCO publication or UCM. A consumer that needs this route waits for verified installation before adopting modes.

**Existing capabilities.** PRIV-13 (3.70.0) provides versioned per-app workload readiness, API masking and MCP. The CLI driver, bridge, chat, completion and Operator grants exist. 3.70.0 rejects CLI under modes and supports API completion in Standard only. UCM presents choices. DCM-CHAT-38/39 own subsequent central binding and model selection.

## Scope + non-goals

- Support `claude_cli` under `DCM_ASSISTANT_MASKING_CONTRACT = "modes"` for chat and one-shot completion independently. Both default off. Adding a route must never expand an existing declaration, including PRIV-13 declarations with omitted routes. Require explicit app opt-in and versioned support per environment, workload, route and mode. Distinguish technical capability from an effective grant. A paid Anthropic grant never authorises subscription or vice versa. Allow different modes on the same workload without changing the paid API mode. Keep existing API and MCP behaviour.
- Require current trusted app evidence for authenticated Operator identity and ownership of an eligible personal workspace for every call, including a completion without a chat object. Preserve narrower restrictions, consent, runtime eligibility, credential isolation and disabled extra spend. No team, shared, customer, delegated or background access. A role, superuser flag, browser parameter or installed CLI alone grants nothing. Missing or stale proof, unsupported runtime or model and unavailable or exhausted subscription stop the operation. No paid retry, automatic rerouting, extra usage or user/team credit debit. Preserve existing usage accounting.
- Standard by default. Directly replace app-typed values, detect mandatory text only. Context requires reviewed exclusions and additionally detects eligible outgoing text including new nested fields. Support both on the two new CLI paths. Never waive the app minimum for the Operator. Preserve release, profile, revision, detector and source checks. Unsupported or ambiguous protection refuses before disclosure. Never relax existing protected-input restrictions on legacy contracts.
- Cover final prompts, context, tool and bridge responses, authorised history, session resume, summaries, retries, structured repair and completion cleanup. Keep trusted instructions, protocol keys and excluded data out of detection. No raw private data in diagnostics, capability reports or unprotected session reuse. Recheck before each disclosure. Reject stale sessions or history on changes to scope, grants, rules, releases or modes. Never replay protected content under weaker code. Provide synthetic adoption examples and document safe rollback, including refusal of incompatible history.
- Exclude app edits, CLI installation or login, secrets, infrastructure, new dependencies, new schema, model picker, central policy, group resolution, billing activation, pricing, MCP expansion, extraction, OCR, QDA, transcription and existing paid completion changes. No provider activation or change to existing app grants.
- Carried: none

### Release boundary and risks

Own the additional non-major Privacy release. It includes the already landed BILL-18 changes on main. Report the full delta since the last published version, including its additive migration, upgrade requirements and existing debit behaviour. Preserve BILL-18 recovery rules. No new billing activation. Stop for incompatible changes or unverified intervening work. BILL-21 owns the later pilot release. Risks include implicit grants on upgrade, cross-project history, direct tool disclosure, lost protection and unintended paid fallback.

## Required evidence

- DCM-PRIV-14-T1 (backend) — Extend capability and Operator route tests. Verify old defaults and implicit API routes gain no CLI access. Exercise chat-only, completion-only, both and neither, independent paid and subscription modes, forged actor/owner, team, revoked grant, wrong target, missing runtime and exhausted quota. Capture zero unauthorised calls, paid retries and wallet debits.
- DCM-PRIV-14-T2 (backend) — Extend existing chat and CLI bridge fixtures. Capture exact detector inputs and final fake CLI requests under both modes for plain/structured tools, nested results, mandatory, excluded and new text. Exercise release and permission loss, retry, session reuse, changed scope, history, invalid spans and detector outage. No raw value in logs or denied requests.
- DCM-PRIV-14-T3 (backend) — Extend existing completion fixtures with both CLI modes, explicit independent authorisation, absent scope, repair, expiry mid-call, cancellation and cleanup. Prove no history carry-over, fallback or double charging. Retain paid completion, legacy, field_selection, API and MCP regressions. Verify the documented examples and absence of live credentials, data and providers.

## B. Implementation map

- `src/django_core_micha/assistant/` contains `masking_modes.py`, `disclosure.py`, `turns.py`, `completion.py`, `operator_route.py`, `catalogue.py`, `cli_bridge.py` and `drivers/claude_cli.py`.
- Existing tests in that package cover chat masking modes, CLI bridge answers, result validity, completion and structured responses. Root tests cover Operator dispatch and rechecks.
- `docs/design/assistant-masking.md`, `docs/design/assistant-chat.md`, `CHANGELOG.md`, `pyproject.toml`. Local backend test DB and synthetic transports.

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

## C. Orchestrator only

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

### Execution and verification

Shared-core Tier 3 with independent general and security reviews. Run T1–T3, affected permission and security inventories, BILL-18 upgrade and prior consumer regressions, then the whole shared-core gate. Record compatibility, actual version, workflow and clean install from PyPI, exercise the installed capability and verify both documented workload examples. No major release, consumer pin, login or deployment.

## Completion

Implemented 2026-12-13 by the Orchestrator (Claude Sonnet 5.5); version 3.71.0. PyPI and clean-install evidence: see the release note below once published.

**What landed.** `masking_modes.py`: `claude_cli` joins the chat and completion routes only by explicit declaration (never in the implicit route set), new `WorkloadMasking.subscription_support` (version 1) and `route_modes`; Context completion only on the subscription route; the `claude_cli` report carries `grant_required`. New `subscription_route.py`: per-call evidence hook `DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE(user, workload, chat)` (authenticated Operator, personal workspace owner, revision, chat binding; owner, scope and account state read fresh at each check). `turns.py`, `completion.py`, `drivers/claude_cli.py`, `protected_input.py`: ephemeral CLI directory per call, no resume, bridge tool output through `invoke_tool` with disclosure plus recheck, repair rebuilds the prepared prompt, stderr by size only, history bound to mode and the evidence revision. Docs: `assistant-masking.md` (both workload examples are executed by `tests/test_mcp_egress_structure_masking.py`), `assistant-chat.md`, CHANGELOG with the full DCM-BILL-18 delta (migration `0010_ai_metering`, upgrade steps, `debit_tokens`/`reverse_debit` behaviour change).

**Implementation routing.** Codex implementer BLOCKED three times (unverified remote state, then size/complexity, once at high effort); the Orchestrator verified the baseline and implemented directly (documented fallback; author is the Orchestrator, so every lens ran independent of it). Reviews: envelope, regression, tests, sec_review on openai/gpt-6.1-terra, duplication on openai/gpt-6-luna, fresh instances.

**Tests.** T1 `test_subscription_capability.py` (capability matrix, evidence, guard), T2 `test_subscription_chat_protection.py` (Standard and Context chat, bridge results, retry, resume, history, detector failures, logs, quota, ordinary declared turns), T3 `test_subscription_completion_protection.py` (Standard and Context completion, lapse, repair, cancellation, accounting), run through `tests.py` (126 tests in the three suites). Whole shared-core gate on the final tree: see the release note. Pre-existing red: none (one existing exact-report assertion in `tests/test_masking_profiles.py` caught an added key on every route; the key is now `claude_cli`-only).

**Compatibility.** Under 3.70.0 `claude_cli` was refused for every chat and completion under `modes` (not in the route tables); that stays the default, so upgrading changes nothing. Ordinary turns without protected data run on `claude_cli` once an app declares it (Maana/cockpit finding). `legacy` and `field_selection` are unchanged. Billing: the central path creates no wallet entries (cost record with `settlement_status = not_required`; a managed subscription source records no charge); `record_ai_call` is unchanged.

**Review.** Round 1: 6 raised, all accepted (worst: blocker: absent `is_authenticated`/`is_active` defaulted to true), fixed. Round 2: 6 raised, all accepted, none a blocker, fixed. Operator review of 2026-12-13 (R1 to R5, released as an extra round): Context completion on plain text (now the whole prompt must be one `ProtectedPayload`, mixed containers refused), grant check before transmission, history binding (turns made protected by a tool result or context are never replayed to the subscription route), acceptance protocol lists the new suites, final `disclosure.recheck()` before a completion answer is returned. Round 3 (full diff after those fixes): 5 raised, 5 accepted, worst blocker (unbound tool history replay; the follow-up case was already refused by the input verification, the refusal is now unconditional and pinned by a test); a real-account-only actor check, the paid-route history test and the follow-up-with-input test were added. The last two fixes (whole-prompt Context, final release recheck) are small Orchestrator-inspected corrections with their own tests; no further round. `review: 17 raised by lenses · 17 accepted · worst accepted: blocker`, plus the 5 operator-review findings, all fixed.

**Part B: errors: it named no files for the new modules and tests, found by the Orchestrator.**

**Release note.** 3.71.0 published from main through the publish workflow (run 49093539318, success; landing commits 57a7656 and 2fd124c). It carries the DCM-BILL-18 code and migration `billing/0010_ai_metering` (additive, no down migration) on top of 3.70.0. Clean-venv `pip install django-core-micha==3.71.0` from PyPI succeeded; the installed package reports 3.71.0, the implicit declaration leaves `claude_cli` refused while paid routes stay ready, a forged evidence actor is refused with `protected_content_unavailable`, and all three documented workload examples (MCP context, chat Claude subscription context, completion standard) report `ready`. Full shared-core gate: 3188 listed tests green on the final tree (trees 0070951+39a38162 and 0070951+e9d2d7fb; the second differs only by two restored test names). `acceptance.py --validate-only`: 3 criteria valid. No billing activation, no consumer pin bumps, no major release.

## Gate record

2026-12-13 — Operator in the BCO planning chat approved the split, separate completion permission for all apps and one additional DCM minor after BILL-18 (“Gut, bitte alles so anpassen”). Planning only. Gate #1 pending.

Gate #1 approved by the operator 2026-12-13 (BCO Expertenchat, answer "Gate #1 erteilen"). Implementation starts after DCM-BILL-18 has landed on main; this WO publishes the next minor including the BILL-18 changes.
