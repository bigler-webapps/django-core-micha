# DCM-BILL-18 — Exact AI cost metering and isolated token debits

# A. Envelope

## Goal and expected outcome

Charge actual CHF costs using the BCO daily rate pinned at reservation. Preserve account-specific fractional carry, immutable settlements and concurrent budget limits.

Distinguish input, output and applicable provider rates from billing credits. Store exact amounts with price and conversion provenance. Enforce caps on the unrounded total, including concurrent reservations. Settle a completed operation once, release unused reservations, reconcile uncertain outcomes and preserve idempotent failure reversals. Retain residual amounts across periods without transferring them between accounts. Reject unpriced paid routes or unbounded cost before dispatch. Expose precise spend and available balance to the calling app. For example, CHF 0.004 and CHF 0.009 consume one token and retain CHF 0.003 in the same account. A subsequent CHF 0.007 consumes the next token. This carry must reduce spendable capacity immediately. Provider subscription usage without a marginal bill is recorded as usage rather than a fictional API charge.

### Daily conversion and immutable costing

BCO production alone imports the last completed UTC date with USD base under BCO-AI-12. Staging consumes the restored snapshot. A restore or retry never refreshes its age. A valid snapshot contains the provider, UTC publication time, quote date, effective instant, source rates, revision and a unique content identity. One CHF costs one CHF. CHF per USD equals rates.CHF. CHF per EUR equals rates.CHF divided by rates.EUR from that same snapshot. Use exact decimal inputs and retain the ratio for calculation. Never round a rate or a call to a whole cent before aggregation.

At reservation, pin the latest accepted snapshot already effective, the provider tariff version, source currency and payer. Reject a missing, partial, future, nonpositive or unsupported quote. During outages and weekends retain the last complete quote for at most 72 hours from publication. Beyond that window block new foreign-currency reservations with a clear reason. Native CHF remains available. Replays and delayed jobs retain the pinned rate.

New prices and revised daily quotes apply to future reservations only. Keep settled debits immutable. The operator manually reviews and absorbs later supplier invoice differences. Do not post positive or negative customer adjustments or recalculate fractional carry for them. Preserve existing error reversals and their original payer and rate.

**Restore contract (BCO-UI-35).** For rate snapshots, preserve the latest accepted value per scope across a BCO staging restore. Reject lower revisions and conflicting equal versions. Identical replays are idempotent. Never mint a replacement for a missing production revision.

**Pilot billing limits.** Never fund an uncovered operation with an automatic top-up, overdraft or another account. Release reservations once when a request fails before billable execution. Retain existing debit precedence and carry within the original app and account.

## Scope + non-goals

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already has Stripe checkout, grants, team seats, an append-only ledger and AI cost recording. UCM consumes billing responses.
- Non-goals: No common balance, assumed exchange rate, per-call minimum, markup, cross-app ledger or change to existing opt-out consumers. No raw prompts in reporting.
- Carried: none

## Tier and prerequisites

DCM-PRIV-13 must be published and installable first. DCM and BCO billing may then proceed alongside all nine app reviews. No app rollout gates billing development.

Tier 3 · Effort: 7/10 · shared core.

Contract partner of BCO-AI-3. Release before MAANA-AI-8. Preserve the existing grant order including DCM-BILL-12 and object subscriptions.

**Release role.** Land without a version bump, publish or consumer edit. The next DCM-PRIV-14 minor will include these changes and migration on main. No billing activation. BILL-21 owns the later pilot release. No major release is authorized.

**Schema recovery.** Keep migrations additive. Before the first dependent write, abort adoption and leave the compatible schema in place. After use, suspend affected writes and repair forward, preserving reservations, settlements and fractional balances. No down migration, database rewind or recreation of financial history.

## Risks

Concurrent calls can overspend. Existing transactions must remain auditable after upgrades.

## Required evidence

- DCM-BILL-18-T1 (backend) — Test CHF 0.004 plus 0.006 equals one token, fractional carry across midnight, retry with conflicting amount, reversals, parallel last-credit claims, expiring grants, unknown price and internal metering. Assert the persisted sum reconciles exactly. Prove a small debit against the final credit cannot authorize another request beyond the true residual value. With a synthetic USD base of CHF 0.90 and EUR 0.75, EUR 2 must cost CHF 2.40 and USD 2 CHF 1.80. Check a changed quote between reserve and completion, same-day retry, missing currency, the 72-hour boundary, a prospective tariff change and duplicate usage reports. Test upgrade from the preceding schema, pre-write abort and forward correction with populated reservations, settlements and fractional balances. Restore regression under BCO-UI-35. Replay older and conflicting snapshots without renewing their age. Preserve the pinned original rate for settlement and failure reversals. Verify compatibility with the released DCM-PRIV-13 baseline and consumers without managed modes. No billing operation may alter an app masking decision. Verify pre-dispatch failure releases the hold once, exhaustion never triggers a purchase and a later supplier invoice difference changes neither the settled debit nor fractional carry.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Existing scope: `src/django_core_micha/billing/services.py`, `src/django_core_micha/billing/models.py`, `src/django_core_micha/billing/contracts.py`, `docs/design/billing.md`.
- Evidence locations: `src/django_core_micha/billing/tests/test_domain.py`, `src/django_core_micha/billing/tests/test_postgres_billing_locks.py`, `src/django_core_micha/billing/tests/test_turn_integration.py`.
- Environment: DCM test interpreter and existing database fixtures. PostgreSQL for concurrency.
- Schema and migration tests: `src/django_core_micha/billing/migrations/`, `src/django_core_micha/billing/tests/test_billing_migrations.py`.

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

2026-12-13 — Operator decision in the BCO planning chat (“Gut, bitte alles so anpassen”): split local subscription protection into DCM-PRIV-14 after BILL-18, with separate chat and completion permissions for every app. Central selection stays in CHAT-38/39. This planning amendment supersedes conflicting release and scope notes. No new handover, activation or promotion approval.

Implementation start instructed by the operator 2026-12-13 in the BCO Expertenchat ("Jetzt starten"), after DCM-PRIV-13 was released as 3.70.0. The amended Part A, including the simplified billing scope, is the specification. The version stays unchanged; DCM-BILL-21 owns the release.

2026-12-13 — Operator amendment in the BCO planning chat. Operator decisions 5A and 5B and explicit approval of the simplified billing scope. Purchased tokens survive cancellation in the original app. No automatic top-up. Follow the pilot limits in Part A and bigler-consult/WORK_ORDERS.md. Planning only. No new implementation, handover or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. DCM-PRIV-13 must be published and installable first. DCM and BCO billing may then proceed alongside all nine app reviews. No app rollout gates billing development. Planning only. No new implementation, handover or promotion approval.

Gate #1 approved by the operator 2026-12-12 (BCO planning chat, explicit reply approving the 23 pilot WOs, excluding Gemini and sciCORE). This approval covers DCM-BILL-18 at 8aef356.

The operator deferred implementation. Keep this WO planned and wait for an explicit start instruction. All prerequisites and later gates remain in effect.

## Completion

Implemented 2026-12-13 by the Orchestrator (Claude Sonnet 5.5) with the configured implementer; no version bump, no publish, no consumer edit (DCM-BILL-21 owns the release).

**What landed.** Migration `0010_ai_metering` (additive): `TokenAccount.fractional_carry_pico`, immutable `FxRateSnapshot`, `AIReservation`, `AISettlement`, `AISettlementReversal`. New modules `exact_conversion.py`, `fx.py`, `metering.py`, `metering_prices.py`, `metering_settlement.py`, `metering_audit.py`; `services.py` (legacy `debit_tokens` now also respects open holds and carry; `reverse_debit` refuses AI settlement debits); design section in `docs/design/billing.md`. Part B named only the existing files; the new module and test names above are the deviation (`Part B: errors: it did not name the new modules, found by the Orchestrator`).

**Routing.** Implementation: codex/gpt-6.1-terra, level raised to high by the Orchestrator because the first run ended BLOCKED on open design details; re-dispatched in 3 chunks with explicit interface contracts plus a clarification appendix. One fix dispatch for the accepted round-1 findings (same model, repo-relative own paths after one BLOCKED run on a do-not-touch mismatch). Reviews: envelope, regression, tests, sec_review on openai/gpt-6.1-terra, duplication on openai/gpt-6-luna, fresh instances, no inherited context.

**Tests (T1, DCM-BILL-18-T1).** Backend scope, PostgreSQL, run by the Orchestrator through `tests.py` (affected set: billing tests directory plus dependents assistant, ai_policy, privacy): all green on the final tree. New files cover exact conversion and carry (CHF 0.004 + 0.006, 0.004 + 0.009 + 0.007, across midnight), FX (EUR 2 = CHF 2.40, USD 2 = CHF 1.80, 72 h boundary, missing currency, replay, lower and conflicting revisions, never renewing age), tariffs (unknown route, unbounded cost, tiers, prospective change), flow (reserve, release once, settle once, duplicate usage, reversal on the original account, parallel last-credit claims, expiring grants, overrun absorbed, uncertain holds), upgrade from 0009 with legacy rows, pre-write abort, forward repair, account deletion, legacy `debit_tokens` compatibility and the literal response examples. Pre-existing red tests: none seen.

**Acceptance.** DCM-BILL-18-T1: passed by the evidence above. No V/F criteria.

**Review.** Round 1: 9 raised, 7 accepted (worst: blocker), fixed once. Round 2 (closing, corrected diff): 11 raised after deduplication, 6 accepted (worst accepted: defect). Accepted and fixed: `ai:` debit reference collision with legacy debits (`ai_debit_reference_conflict`), second restore path through `reverse_debit` (now `use_reverse_ai_settlement`), reservation references limited to 200 characters (`reference_too_long`), plus three test gaps (cheaper higher tier, uncertain hold still blocks a legacy debit, legacy AICostRecord survives the upgrade). Rejected with reason: (1) blocker "round to pico-CHF loses sub-half-pico amounts": the single 1e-12 CHF quantum is the documented design, at most 0.5e-12 CHF per call, never a cent, and no real call costs less; (2) blocker "revision check needs evidence beyond the database": a row removed by a restore leaves no evidence inside DCM, preserving the latest snapshot is the restore procedure's duty under BCO-UI-35, documented; (3) reversal as non-expiring adjustment: same as the existing `reverse_debit`, documented; (4) cascade on account deletion: deliberate account erasure, FX snapshots are shared and survive, tested; (5) duplication with `ai_prices.price_usage`: that reads the live table with legacy fallback, settlement needs the pinned rates without fallback. Envelope owner (BCO Expertenchat) accepted the 1e-12 CHF quantum as within Part A's intent, 2026-12-13; it also accepted rejection (2) and carries the open point to BCO-UI-35 (the restore procedure must carry the latest snapshot per provider and date). The three fixes after the closing pass are small, Orchestrator-inspected corrections of reviewed findings within the reviewed design and each has a regression test; no further review round (AGENTS: one round, not a cycle).

**Handover to UCM (UCM-BILL-12).** Tested response examples: `src/django_core_micha/billing/tests/test_ai_metering_response_examples.py` (literal `ai_balance` dictionaries and stable error codes; the same examples are in `docs/design/billing.md`). `ai_balance(owner)` returns CHF values as strings: currency, token_value_chf, tokens, fractional_carry_chf, open_holds_chf, spendable_chf, settled_chf, overrun_chf, settlements.

**Open points.** No view or `me` payload exposes `ai_balance` yet (a consumer or DCM-BILL-21 decision). The legacy `debit_tokens` behaviour change (holds and carry respected) is visible to existing callers only for accounts with holds or carry. Foreign open paths at start: none; `work-orders/register.jsonl` is this WO's own row.
