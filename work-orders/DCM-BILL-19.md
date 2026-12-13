# DCM-BILL-19 — Published plan catalogue and checkout compatibility

# A. Envelope

## Goal and expected outcome

Serve explicit CHF and EUR offers, verify price identities and issue monthly credits on new annual plans. Preserve legacy catalogue behavior and previously paid terms.

Support an explicit opt-in from the app. Retain the last validated catalogue and immutable existing price associations. Reject missing or stale purchase revisions rather than selling another offer. Separate environment price references, deduplicate webhook effects and maintain portal, withdrawal and refunds.

### Offer currency and grant schedule

Each published offer has explicit CHF and optional fixed EUR prices for its applicable terms. This includes personal and team plans and token packages. The customer chooses among configured prices. Store integer minor units per currency. Missing EUR is unavailable, never zero or a converted CHF amount. Token quantities, app boundaries and CHF cost caps do not vary by sale currency. Bind checkout to the exact app, offer revision, term, currency and price identity. Preserve the contract currency on renewal and refund. No silent currency fallback.

New annual offers charge once per paid year and credit the displayed monthly allowance in twelve installments. The first is due at paid term start. Later boundaries follow the original UTC day and time plus calendar months, clamped to the last day of short months. Unused monthly credits expire at the next boundary or earlier loss of entitlement. Separately purchased tokens survive cancellation and term end. They remain usable without an active subscription wherever the app permits the feature, subject to limits. Keep them on the original account in the purchasing app. Never transfer them. Every top-up needs an explicit purchase. No automatic reload or overage payment. Agreed renewals and scheduled grants remain unchanged. Clearly distinguish amount per payment and credit per month. Changing the display currency never recalculates an agreed price.

Extend the existing USD/CHF validation for EUR without changing legacy USD catalogues. Validate the remote Price currency, amount, interval and app binding on creation, checkout and fulfillment. Deduplicate by subscription, paid term and installment index across initial webhook, delayed scheduler, access-time catch-up and reconciliation. Reconstruct missed windows with original expiry, never make expired grants spendable. Cancellation at term end keeps paid windows. Only a confirmed revocation or refund that ends an entitlement stops its future grants. Apply confirmed refunds once against the affected purchase under existing rules. Never remove unrelated credits.

Keep the legacy lump-sum schedule for any already paid annual term. Never issue monthly credits on top of its single grant. Change cadence only at a newly agreed paid boundary. Preserve the existing continuation plan where contracted. No historical grant conversion. Verify reversal and refund amounts in the original sale currency, independent of the current daily FX rate.

**Restore contract (BCO-UI-35).** For offer and package catalogues, preserve the latest accepted value per scope across a BCO staging restore. Reject lower revisions and conflicting equal versions. Identical replays are idempotent. Never mint a replacement for a missing production revision.

**Pilot billing limits.** Own the pilot subscription lifecycle. Preserve ordinary renewal and cancellation at the end of the paid term. Changing a plan, interval or currency requires a fresh customer purchase after the current subscription ends. No mid-term upgrades or downgrades, automatic switches, pauses, prorated changes or retrospective repricing. Team subscriptions are separate purchases. Never convert balances. Preserve existing portal, withdrawal and refund procedures, including any required withdrawal proration. Handle discretionary refunds manually through Stripe. No automatic package refund on cancellation, new refund engine or courtesy grants.

## Scope + non-goals

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already has Stripe checkout, grants, team seats, an append-only ledger and AI cost recording. UCM consumes billing responses.
- Non-goals: No live Stripe provisioning, automatic conversion of legacy contracts, activation for other apps or changes to unrelated object subscription lifecycles.
- Carried: none

## Tier and prerequisites

DCM-PRIV-13 is available. DCM-BILL-18 lands first, DCM-PRIV-14 publishes the intervening minor including the BILL-18 baseline, then DCM-BILL-19 and DCM-BILL-20 precede CHAT-38/39 and BILL-21. No consumer rollout gates billing development. BCO work may continue in parallel.

Tier 3 · Effort: 6/10 · shared core.

Coordinate BCO-AI-4 and BCO-AI-6. Preserve DCM-BILL-11 price reconciliation and legacy billing.yaml consumers.

**Release role.** Contributor to the pilot release owned by DCM-BILL-21. No version bump, separate publish or consumer pin in this order. No major release is authorized. A major requires separate Operator approval naming the exact version.

**Schema recovery.** Keep migrations additive. Before the first dependent write, abort adoption and leave the compatible schema in place. After use, suspend affected writes and repair forward, preserving offer versions, price identities and existing subscriptions. No down migration, database rewind or recreation of financial history.

## Risks

A stale or modified client could pay a lower amount or receive the wrong grant.

## Required evidence

- DCM-BILL-19-T1 (backend) — Prove legacy compatibility, unsupported keys, immutable subscriptions, tampering, stale revision, remote amount mismatch, annual versus monthly terms and duplicate webhook replay with fake Stripe. Verify independent EUR prices for monthly, annual and package offers, unchanged credits, missing EUR, tampered currency and an annual price clearly paired with monthly credits. Exercise January 31, leap day, delayed job, webhook replay, all twelve windows, cancellation, refund, legacy single grant and transition at the next eligible term. Test upgrade from the preceding schema, pre-write abort and forward correction with populated offer versions, price identities and existing subscriptions. Restore regression under BCO-UI-35. Replay an older offer after a price change. Reject stale checkout and keep existing paid terms. Verify compatibility with both the DCM-PRIV-13 and DCM-PRIV-14 baselines and consumers without managed modes. No billing operation may alter an app masking decision. Test a cancellation during a paid annual term with unused monthly and purchased credits, followed by term end and a fresh purchase. Prove purchased tokens remain usable on eligible free features and isolated from another app and team. Deny a mid-term change. Replay a confirmed Stripe refund and verify only the affected purchase changes once. Exhaustion creates no payment.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Existing scope: `src/django_core_micha/billing/config.py`, `src/django_core_micha/billing/views.py`, `src/django_core_micha/billing/stripe_service.py`, `docs/design/billing.md`, `src/django_core_micha/billing/models.py`, `src/django_core_micha/billing/services.py`, `src/django_core_micha/billing/contracts.py`.
- Evidence locations: `src/django_core_micha/billing/tests/test_plan_price_reconciliation.py`, `src/django_core_micha/billing/tests/test_checkout_attempts.py`, `src/django_core_micha/billing/tests/test_chf_catalogue.py`, `src/django_core_micha/billing/tests/test_contracts_lifecycle.py`, `src/django_core_micha/billing/tests/test_stripe_chunk_b.py`, `src/django_core_micha/billing/tests/test_withdrawal_execution.py`, `src/django_core_micha/billing/tests/test_withdrawal_refund_event.py`, `src/django_core_micha/billing/tests/test_domain.py`.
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

2026-12-13 — Operator amendment in the BCO planning chat. Operator decisions 5A and 5B and explicit approval of the simplified billing scope. Purchased tokens survive cancellation in the original app. No automatic top-up. Follow the pilot limits in Part A and bigler-consult/WORK_ORDERS.md. Planning only. No new implementation, handover or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. DCM-PRIV-13 must be published and installable first. DCM and BCO billing may then proceed alongside all nine app reviews. No app rollout gates billing development. Planning only. No new implementation, handover or promotion approval.

Gate #1 approved by the operator 2026-12-12 (BCO planning chat, explicit reply approving the 23 pilot WOs, excluding Gemini and sciCORE). This approval covers DCM-BILL-19 at 8aef356.

The operator deferred implementation. Keep this WO planned and wait for an explicit start instruction. All prerequisites and later gates remain in effect.

2026-12-13 — Start instruction by the operator (BCO Expertenchat, answer "Ja, starten"), after DCM-BILL-18 landed (7355037) and DCM-PRIV-14 was published as django-core-micha 3.71.0. Implementation starts on the Part A above; no version bump or publish in this order.

## Completion

No implementation or acceptance evidence yet.
