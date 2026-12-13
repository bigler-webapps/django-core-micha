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

Unverified. No release or runtime evidence yet.

## Gate record

2026-12-13 — Operator in the BCO planning chat approved the split, separate completion permission for all apps and one additional DCM minor after BILL-18 (“Gut, bitte alles so anpassen”). Planning only. Gate #1 pending.

Gate #1 approved by the operator 2026-12-13 (BCO Expertenchat, answer "Gate #1 erteilen"). Implementation starts after DCM-BILL-18 has landed on main; this WO publishes the next minor including the BILL-18 changes.
