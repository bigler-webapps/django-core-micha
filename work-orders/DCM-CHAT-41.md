# DCM-CHAT-41 — Private asynchronous sciCORE provider contract

# A. Envelope

## Goal and expected outcome

Expose a separate private-lab-only async route with authenticated job ownership and explicit queue states. Keep all commercial consumers ineligible.

Require an enrolled private lab, verified Operator, deliberate choice, fixed trusted destination and protected queue payloads. Support submitted, waiting, ready, complete, timeout and failure with bounded polling and no duplicate dispatch. Enforce the app minimum before enqueue. Refuse unsupported tools and streaming.

A separate HRAM-owned hpc-bridge WO must protect queued requests and replies through processing, expiry and purge. Record its ID and verified delivery evidence before enabling this route. The current one-hour plaintext retention is unacceptable. Synchronous no_store does not protect asynchronous turns. Require written Infra approval of the private-lab disclosure scope and retention policy, plus HRAM verification of the protected asynchronous path. Missing or withdrawn evidence keeps the route unavailable. Never fall back to another provider.

## Scope + non-goals

Apply DCM-PRIV-13 per app, trusted group and exact funding route. Standard (default) preserves mandatory direct replacements and detector text. Context additionally detects every other eligible outbound text field, including new ones, except app exclusions. The app owns these rules. No Operator bypass, client override or silent downgrade. Require DCM-CHAT-38 capability checks before any activation.

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already resolves managed policy revisions and exposes assistant drivers. UCM consumes the public catalogue and selection contract.
- Non-goals: No production access, provisioning, real network calls, provider fallback, bridge or cluster change. No tools or billing bypass in commercial apps.
- Carried: none

## Tier and prerequisites

Tier 3 · Effort: 7/10 · shared core.

Later. Agree the contract with BCO-AI-11 and HRAM before implementing the driver. BCO activation follows this driver and the protection prerequisites. BCO-UI-36 documents the initial limitations.

**Release role.** Deferred contributor outside the pilot. Contributes to a later release. No version bump, publication or app pin here. Assign the later release owner before handover. No major release is authorized. A major requires separate Operator approval naming the exact version.

**Credential prerequisite.** After the HRAM and Infra decisions, HRAM provisions the dedicated BCO ClientApp. The Operator stores the issued bridge token in Proton before the first authorized request. Isolate client credentials by environment even for the shared production endpoint. The executing app declares the reference in its `secrets.yaml`. The Operator uses its target-specific Ops provider to deliver and rotate it, following `webapp-management/docs/credential-delivery.md`. Keep values outside DCM, BCO policy payloads, the UI, logs and evidence. No sync-secrets delivery. Without a verified provider path and redacted readiness result, keep the route disabled. Provisioning and applies are outside this WO.

## Risks

A leaked job identifier could reveal another request. Reject mismatched caller, destination, expired credentials and unsupported retention guarantees.

## Required evidence

- DCM-CHAT-41-T1 (backend) — Use a stub to prove job isolation, timeouts, origin checks, rejected commercial and non-Operator requests, no protection bypass and no plaintext logging. Using stubs, deny submission when the bridge still retains plaintext, HRAM evidence is missing or Infra approval is absent or withdrawn. Require verified queue protection and both approvals before any dispatch. Stub missing, invalid and rotated credentials. Verify redacted failures and zero dispatch without a usable credential. Test Standard and Context with new and excluded text, minimum protection and zero outbound calls if required protection fails.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Existing scope: `src/django_core_micha/assistant/drivers/`, `src/django_core_micha/ai_policy/resolver.py`.
- Evidence locations: `src/django_core_micha/assistant/tests/test_private_inference.py`, `src/django_core_micha/assistant/tests/test_managed_policy.py`.
- Environment: DCM test interpreter and existing database fixtures. PostgreSQL for concurrency.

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

Use the configured orchestrator workflow and independent review for this snapshot. Record actual routing, scoped tests, acceptance results per criterion and outstanding findings here. Keep every row unverified until evidence exists.

## Gate record

2026-12-13 — Operator amendment in the BCO planning chat. Use app-owned Standard opt-in and Context opt-out after the standalone DCM-PRIV-13 release. Existing provider holds remain. Planning only. No new implementation, handover or promotion approval.

Pending. Planning only.

## Completion

No implementation or acceptance evidence yet.
