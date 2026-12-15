# DCM-BILL-22 — Recurring team subscriptions and monthly team credits

## A. Envelope

### PostgreSQL refund concurrency evidence (2026-12-15)

Retain the current draft. Authorize one L3 assignment solely to replace test_due_team_access_does_not_invert_refund_term_lock in src/django_core_micha/billing/tests/test_postgres_billing_locks.py. Race a full confirmed refund via the actual payment delivery path against authorized team access with a monthly credit due. Use separate PostgreSQL connections and a simultaneous start without forcing an outcome or manually holding a term lock. Allow both serial outcomes. Require both operations to finish and the refund to apply. Prove no spendable credit from that term remains and no later grant is possible. No changes to product code or other tests. Report any genuine error and stop before correcting it.

### Due monthly team credit at access (2026-12-15)

For an authorized team balance preview or reservation, make the current paid month's grant available even when the scheduled installment run has not occurred. The entitlement comes only from that team's verified paid term. Concurrent access, retries and a racing or later scheduled run must yield exactly one grant for that month. Never accumulate expired credit. Preserve the original calendar anchor, member ceilings, existing reservations, paid access until a scheduled cancellation takes effect, and denial after expiry, reversal or loss of authority. No other account may fund the operation. Preserve personal and one-time products and all existing permission checks. No new job, deployment, release, consumer pin or activation.

Extend DCM-BILL-22-T2 for both entry points without a scheduler, including a missed month, simultaneous requests, overlap with scheduled processing, cancellation, expired or revoked rights and unchanged legacy balances. Retain T1 and T2 and run an additional independent review including security.

### Operator decisions

Retain the checkout draft. One High completion assignment for checkout 1b is authorized to verify competing payers for one team UUID, definitive refusal, uncertain outcomes and safe resumption without duplicate payment. No further retry after BLOCKED.

### Restore replay clarification (2026-12-15)

The existing Orchestrator may directly correct the blocked replay case. When only the delivery status has rolled back to pending, confirm an exact match to the already recorded payment, team, contract and paid term without granting a second credit. Inconsistent or incomplete evidence must not authorize another grant. Preserve ordering and isolate subsequent valid events. Verify the matching and conflicting cases with independent review and the original T1 and T2 gates.

## Goal and expected outcome

Support separately purchased, recurring team subscriptions through BCO with one team credit per paid month. A personal subscription can coexist. No use of personal funds, no duplicate sale for an existing or pending team term and no transfer between teams.

### Shared offer contract with BCO-AI-6

Use a distinct published `team_subscription` in the offers scope. Preserve `team_package` in packages with `once`, `term_months` and its original one-time grant. No conversion, including at renewal. A recurring offer carries the existing common fields (stable key, name, tax code, availability and prices), positive seats and an explicit positive `monthly_allowance` for either interval. It has no one-off grant or fixed package duration. Use `month` or `year`, `chf` and optional fixed `eur`, integer minor amounts, and a separate revision. The app-facing plan uses `interval`, `seats`, `credit_per_month`, prices and offer revision. Do not divide an annual total or infer a missing value. Unsupported consumers must never receive an active recurring offer.

Synthetic example for all three repos: app `maana`, key `team_5`, revision 7, five seats, 10000 tokens per month, monthly CHF 12000 or EUR 11000 minor units, annual CHF 120000 or EUR 110000 minor units. The yearly CHF reference uses exactly `maana|team_5|year|chf|7|120000` as UTF-8 input to the existing DCM derivation. These are test data only. Checkout keeps the authenticated local payer separate from the verified team UUID beneficiary. No implicit payer-ID team for a recurring sale. Preserve the current payment v1 fields and immutable retry identity.

### Entitlement and recovery

An authenticated payer with current verified team administration and purchase permission can initiate checkout. Refuse missing, ambiguous, revoked, cross-environment and mismatched subjects before any request. Serialize conflicting claims. Payment confirmation alone establishes the paid term for the original team and package. Keep its seat, member and team limits and isolated ledger. Never rely on a browser return. The same payer may administer multiple distinct teams. Expose the specific team's subscription, effective dates, renewal or scheduled cancellation, and authorized payer operations through the existing app API. No access to other payers' portals or invoices.

For a paid month, grant once at term start. For a paid year, grant twelve times from the original UTC term anchor at calendar-month boundaries, clamped for short months. Expire unused grant credit at the next boundary or earlier loss of entitlement. Delayed processing cannot accumulate expired credit. Renew only on a verified next paid term. Cancellation preserves the rest of the paid term including pending monthly grants. Failed payments never create unpaid terms. Preserve original settlement and reference history across membership change, concurrency, lost acknowledgement, replay, partial and full refund, withdrawal and later paid terms. Use the existing reversal rules against the affected term only. No reversal against other balances. Maintain the existing verified binding and stale-revision safeguards.

## Scope + non-goals

- Target: django-core-micha on main. Include bounded additive schema and migration changes only where necessary for this lifecycle, the billing API, contract documentation, fixtures and tests. Existing capabilities: DCM-BILL-19 central checkout and local settlement, DCM-BILL-21 team binding, annual personal installments and UCM billing controls.
- No new dependency, provider setup, BCO code, live payment, price conversion, proration, plan switch, new refund UI, app activation, release or pin. Existing direct and one-off purchases retain their terms. No changes to legacy reconciliation, refusal semantics, pending delivery sequence holds or historical timestamp conventions.
- Carried: 0f8972cf (DCM-BILL-22)
- This amendment excludes scheduler scan optimization, unrelated checkout error documentation, additional administrator visibility and unrelated cancellation scenarios. Their existing findings remain open.

## Tier and prerequisites

Tier 3 · Effort: 9/10 · shared core, money, permissions and potentially additive schema. Gate #1 required. BCO-AI-6 and UCM-BILL-14 share the approved contract. Development uses synthetic examples. Consumer adoption requires a separately authorized release.

## Risks

An ambiguous payer, stale team link or duplicate renewal can grant funds twice. Keep unsupported combinations unavailable. Additive storage must preserve all old records. Before any later live sale, recovery after a financial write is forward-only using compatible code with purchases paused.

## Required evidence

- DCM-BILL-22-T1 — Extend catalogue and checkout tests with the shared example, both terms and currencies, missing prices, unsupported old readers, ambiguous offers, revoked rights, duplicate attempts, two teams with one payer and one team with competing payers. Confirm the v1 digest and typed beneficiary. Assert zero provider requests on refusal and unchanged one-off, personal and project behaviour.
- DCM-BILL-22-T2 — Extend delivery, team and installment tests through monthly and annual payment, month-end and leap day, late catch-up, renewal, cancellation, failed renewal, refund and withdrawal. Cover concurrency, reordered events, lost acknowledgement, replay after restore, revoked membership, no funding crossover or duplicate credit, and legacy schema and data preservation. Verify returned plan and contract state for the eligible payer and another account. Include permission inventories, security tests and migration checks as applicable.

## B. Implementation map

- Billing package: `src/django_core_micha/billing/`. Existing catalogue: `config.py`, `offer_catalogue.py`, `published_prices.py`. Payer context: `published_checkout.py`, `central_payments.py`, `views.py`, `team_billing.py`.
- State and lifecycle: `models.py`, `migrations/`, `installments.py`, `installment_schedule.py`, `payment_delivery.py`, `payment_delivery_refunds.py`, `central_withdrawal.py`.
- Existing evidence: billing `tests/test_offer_catalogue.py`, `tests/test_central_checkout_attempts.py`, `tests/test_payment_delivery_team.py`, `tests/test_team_billing.py`, `tests/test_annual_installments.py`, refund, migration and PostgreSQL lock suites. Contract: `docs/design/billing.md`.
- Local shared-core Django test environment, synthetic payment transport and authenticated synthetic actors.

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
> is no separate plan file. Read the nearest `AGENTS.md` and the
> app `MEMORY.md` ONLY for conventions; the engineering rules of your task's area are part of your prompt, so load no other skill. Stay in scope; do not touch auth/permissions/deps/schema/CI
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

Use orchestrate-codex for the approved scope, independent review, security and permission checks, scoped tests and all protocol criteria. Record findings, evidence and routing in Completion. No publication or consumer updates.

## Gate record

2026-12-15 — Operator approved one L3 test replacement only and required reporting any real error before correction (BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, reply call_c97b25bca17840caa851270de74b4c13).

Gate #1 approved by the operator 2026-12-15 (BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, reply call_0dc1706d16344e528f61eb5ca422ed65). Reopen DCM-BILL-22 for exactly-once current monthly team credit on authorized access before release and one further independent review round. No release or activation approved.

2026-12-15 — Operator approved direct correction of exact team payment replay by the existing Orchestrator and independent review including security on the clarified Envelope (BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, direct reply accepting points 1, 3 and 4, point 1 only here).

2026-12-15 — Operator approved retaining the draft and exactly one High checkout completion assignment (BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, reply call_c951d0974d0a43f7a2a92fb0a5fc71da).

Gate #1 approved by the operator 2026-12-15 (BCO coordination chat 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_8d30b7d0d0b849048aa07900d677d740). Implement DCM-BILL-22 at 293e1ce, UCM-BILL-14 at 84e3331 with prototype 441ab49, and the BCO-AI-6 amendment at 965190d in parallel using the same synthetic contract. Only the previously approved single High retry applies to BCO-AI-6 part 1c. No release, app pin, live payment, activation or promotion.

2026-12-15 — Operator requested preparation of recurring team subscriptions with monthly credits in the BCO coordination chat 01a27611-4c49-7390-baa4-22ba243ca1c5 (call_63b10c61e760481ea11920f9b68baa5b). Gate #1 pending.

## Completion

### Authorized access follow-up (2026-12-15)

The approved access-time amendment reopens 0f8972cf and authorizes independent round 4. The first codex/gpt-6.1-sol L3 high worker left the access draft with a timeout in a test that held a term lock while waiting for a foreign-key write. The operator authorized a single test-only replacement. The second codex/gpt-6.1-sol L3 high worker changed only that test. No fallback. The test races the full confirmed refund delivery against a due team preview on separate PostgreSQL connections. Both serial outcomes are valid. Assertions cover completion, refund amount, entitlement end, zero usable credit and no subsequent grants.

tests.py affected set 860/860 passed, zero skipped at 19ae63d+73afedb3. T1 and extended T2 passed at 19ae63d+3198eef3. The round 4 dry run selected L2 for requirements and engineering despite Tier 3. No reviewer launched on that plan.

Resolved 0f8972cf with current paid-month grants on authorized team preview and reservation, including missed months and racing scheduler coverage. T1 passed 86 tests and T2 passed 127. The reviewed source and test diff remained unchanged since these runs.

The approved access amendment authorized round 4. After WS-GOV-258 the fresh plan and independent review ran on codex/gpt-6.1-sol (requirements, engineering and sec_review L3 high, tests L2 medium). No fallback or subscription. The complete payload matched the landing diff. Two defects raised and accepted, worst defect. Requirements and security had no findings. Engineering flagged a possible package and term lock inversion through the installment foreign key. Tests flagged that simultaneous starts do not guarantee that interleaving. Both are recorded in carried.md. The approved real-path test allowed either serial outcome and passed without a database deadlock. No further product correction or forced lock ordering was authorized. Four earlier open findings remain unchanged.

Lesson learned: distinguish a timeout induced by a test holding a lock from a database deadlock. Verify both completed operations and the final ledger, and report the limits of start synchronization separately. Part B: accurate.


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-22-T1 | T | pass | 2026-12-15 10:52 | .claude/scratch/acceptance-DCM-BILL-22 @19ae63d+3198eef3; scope backend, 86 tests, batched x2; shared batch wall 65.93s; reported test time 62.80s; files/classes: src.django_core_micha.billing.tests.test_annual_installments 1.47s, src.django_core_micha.billing.tests.test_billing_migrations 10.58s, src.django_core_micha.billing.tests.test_central_checkout_attempts 3.27s, src.django_core_micha.billing.tests.test_offer_catalogue 8.20s, src.django_core_micha.billing.tests.test_payment_delivery_refunds 6.34s, src.django_core_micha.billing.tests.test_payment_delivery_team 10.52s, src.django_core_micha.billing.tests.test_postgres_billing_locks 9.27s, src.django_core_micha.billing.tests.test_team_billing 13.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-22-T2 | T | pass | 2026-12-15 10:52 | .claude/scratch/acceptance-DCM-BILL-22 @19ae63d+3198eef3; scope backend, 127 tests, batched x2; shared batch wall 65.93s; reported test time 62.80s; files/classes: src.django_core_micha.billing.tests.test_annual_installments 1.47s, src.django_core_micha.billing.tests.test_billing_migrations 10.58s, src.django_core_micha.billing.tests.test_central_checkout_attempts 3.27s, src.django_core_micha.billing.tests.test_offer_catalogue 8.20s, src.django_core_micha.billing.tests.test_payment_delivery_refunds 6.34s, src.django_core_micha.billing.tests.test_payment_delivery_team 10.52s, src.django_core_micha.billing.tests.test_postgres_billing_locks 9.27s, src.django_core_micha.billing.tests.test_team_billing 13.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Part B: accurate.

After assignment 1 reported BLOCKED, the Orchestrator prematurely split the work and dispatched checkout 1b before clarification. That draft also reported BLOCKED on incomplete T1 evidence. The approved single High completion succeeded. RAN: codex/gpt-6.1-terra medium for 1, 1a, 2a, 1b, 2b, 2c, 3a, 3b and 3c. High for checkout completion and both fix_blocker assignments. No fallback. The parent restored the default _plans call for legacy readers and documented the API.

Independent review codex/gpt-6.1-terra · lenses: requirements, engineering, tests, sec_review. Round 1 raised 9, accepted 8, worst blocker (early renewal limits), one duplicate. Round 2 raised 6, accepted 6. Restored legacy checkout refusal and added endpoint, renewal and recovery evidence. Two scheduler defects in carried.md. Delta engineering and sec_review raised one documentation finding (existing 403 restored, recorded in carried.md). Delta ledger ingestion looked for r2-delta instead of r2-patch-delta. Both full rounds recorded.

The closing fix worker stopped on the restored pending receipt (810/811 on the earlier tree). The operator-approved Envelope clarification at 446e3b8 authorized the Orchestrator as author and independent round 3. No new implementer. Exact payment, account, team, contract and original term evidence now repairs only the receipt. Conflicts remain rejected. Historical receipts preserve later renewals, termination and sequence processing.

Round 3 codex/gpt-6.1-terra · lenses: requirements, engineering, tests, sec_review · 4 raised · 4 accepted · worst accepted: blocker. Fixed historical receipt recovery. Three non-blocking findings recorded in carried.md, including the already tracked historical scheduler scan, for five unique open findings overall. Delta 1 engineering and sec_review found one defect, fixed to avoid delaying the next valid event. Delta 2 clean. Delta 3 clean after the BCO integration check for monthly team renewals from January 31 through February 28/29 to March 31, including expiry, reordered events and replay. Other product timing unchanged. Delta 4 clean after the test-only positional argument separator for generated withdrawal references starting with a dash. Dispatcher selected codex/gpt-6-luna high effort (level low) for both final delta roles. Verified delta attempt 4 against the current diff. Full-round quality ingestion succeeded. Delta ingestion looked for r3-delta instead of r3-patch-delta-a4. Collected results retained in .claude/scratch/review-DCM-BILL-22-r3-patch-delta-a4.

tests.py affected set 820/820 green (807 at 446e3b8+ee18baa6 plus all 13 withdrawal resubmission tests at 446e3b8+11d00749). The earlier transient change4 failure was recorded in flakes.jsonl. Final acceptance T1 54 and T2 87 passed. No release, pin, app execution or live payment.
