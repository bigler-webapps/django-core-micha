# DCM-BILL-19 — Published offers, central BCO payments and local fulfillment

# A. Envelope

## Goal and expected outcome

Serve explicit CHF and EUR offers, verify BCO offer identities and issue monthly credits on new annual plans. Preserve legacy catalogue behavior and previously paid terms.

Support an explicit opt-in from the app. Retain the last validated catalogue and immutable existing price associations. Reject missing or stale purchase revisions rather than selling another offer. Separate environment price references, deduplicate BCO deliveries and maintain portal, withdrawal and refunds.

### Offer currency and grant schedule

Each published offer has explicit CHF and optional fixed EUR prices for its applicable terms. This includes personal and team plans and token packages. The customer chooses among configured prices. Store integer minor units per currency. Missing EUR is unavailable, never zero or a converted CHF amount. Token quantities, app boundaries and CHF cost caps do not vary by sale currency. Bind checkout to the exact app, offer revision, term, currency and price identity. Preserve the contract currency on renewal and refund. No silent currency fallback.

New annual offers charge once per paid year and credit the displayed monthly allowance in twelve installments. The first is due at paid term start. Later boundaries follow the original UTC day and time plus calendar months, clamped to the last day of short months. Unused monthly credits expire at the next boundary or earlier loss of entitlement. Separately purchased tokens survive cancellation and term end. They remain usable without an active subscription wherever the app permits the feature, subject to limits. Keep them on the original account in the purchasing app. Never transfer them. Every top-up needs an explicit purchase. No automatic reload or overage payment. Agreed renewals and scheduled grants remain unchanged. Clearly distinguish amount per payment and credit per month. Changing the display currency never recalculates an agreed price.

Extend the existing USD/CHF validation for EUR without changing legacy USD catalogues. BCO validates remote Stripe prices. DCM checks currency, amount, interval, app binding and opaque price identity against the accepted catalogue and authenticated BCO confirmation. Deduplicate by subscription, paid term and installment index across initial webhook, delayed scheduler, access-time catch-up and reconciliation. Reconstruct missed windows with original expiry, never make expired grants spendable. Cancellation at term end keeps paid windows. Only a confirmed revocation or refund that ends an entitlement stops its future grants. Apply confirmed refunds once against the affected purchase under existing rules. Never remove unrelated credits.

Keep the legacy lump-sum schedule for any already paid annual term. Never issue monthly credits on top of its single grant. Change cadence only at a newly agreed paid boundary. Preserve the existing continuation plan where contracted. No historical grant conversion. Verify reversal and refund amounts in the original sale currency, independent of the current daily FX rate.

**Restore contract (BCO-UI-35).** For offer and package catalogues, preserve the latest accepted value per scope across a BCO staging restore. Reject lower revisions and conflicting equal versions. Identical replays are idempotent. Never mint a replacement for a missing production revision.

**Pilot billing limits.** Own local entitlements, credit schedules and delivery acknowledgement. BCO owns payment and subscription state. Preserve ordinary renewal and cancellation at the end of the paid term. Changing a plan, interval or currency requires a fresh customer purchase after the current subscription ends. No mid-term upgrades or downgrades, automatic switches, pauses, prorated changes or retrospective repricing. Team subscriptions are separate purchases. Never convert balances. Preserve existing portal, withdrawal and refund procedures, including any required withdrawal proration. Handle discretionary refunds manually through Stripe. No automatic package refund on cancellation, new refund engine or courtesy grants.

### Central Stripe payments

DCM is the app-side client for central payments. New published offers use BCO-AI-6 exclusively. Keep direct Stripe processing only for explicitly unconverted legacy consumers. Never select it by timeout, absent credentials or policy failure. Preserve shared price, term and installment logic that BCO can reuse. Do not ship a second direct-to-Stripe checkout for published offers.

Preserve authenticated app checkout, status, customer portal, cancellation and withdrawal APIs. Resolve payer and purchase authority server-side, reserve a durable purchase reference before requesting a session and reuse it on uncertain retries. Bind the request to the enrolled app and environment, local payer, beneficiary type and ID, exact offer revision, term, currency, locale and registered return context. Serialize competing subscriptions for the same subject. Keep payer-only portal access separate from subject administration. Cover personal, team and object purchases, including DCM-BILL-15 isolated project customers and member limits. Support subject-authorized term-end cancellation via BCO separately from the payer-only portal. A project Admin cannot inspect another payer's invoices. No cross-project customer access. Never infer rights from email, URL parameters or a browser return.

Use authenticated, environment-bound BCO requests over TLS with dedicated billing scope. Pull pending verified payment changes on return and by bounded background catch-up. No app Stripe key, direct price lookup, Stripe webhook, session creation or direct refund in central mode. Keep an authenticated status lookup and replay path after a lost acknowledgement. Validate the original local purchase and immutable terms, amount and currency. Reject forged, conflicting, stale or wrong-target deliveries. Reconcile gaps and out-of-order changes against BCO without skipping a paid period or reactivating cancelled access. Apply receipt, local entitlement and grant atomically, acknowledge after commit. Deduplicate by business effect as well as delivery identity, including annual windows and refunds. Never erase an old paid period on a new catalogue revision.

Retain existing local access, balances, limits and scheduled credits within verified paid terms when BCO is unavailable. No unconfirmed renewal, new paid access or fallback purchase. Keep uncertain operations pending until reconciled. Preserve timely local withdrawal requests during outages and route their existing calculation and provider execution through BCO once. Document the versioned request, delivery, acknowledgement, retry and refusal examples for BCO and UCM, including duplicate and unknown-outcome states.

### Contract corrections before the pilot release (2026-12-14)

The Central payments contract v1 is unreleased, so these corrections change v1 directly, with no compatibility path.

- **Acknowledgement outcome.** `/v1/deliveries/acknowledge` reports every final delivery with its outcome instead of bare IDs: `results` entries with `delivery_id`, `outcome` (`applied`, `duplicate` or `rejected`) and, for `rejected`, the stable rejection `reason`. A rejected delivery keeps its effect unconsumed and holds later sequences of its contract as today, until a corrected redelivery for the same sequence arrives under a new `delivery_id`. The reason carries no payload, personal data or provider identifiers.
- **Final withdrawal refusal.** Distinguish a final BCO refusal (4xx with a stable `code`) from an unavailable or unknown outcome (timeout, transport failure, 5xx). Only the latter stays pending and is retried with the same idempotency key and body. Record a final refusal once with its code, stop resending, keep the declaration, its receipt time and the original calculation, and show it as refused in the local withdrawal state. A refusal neither ends access nor grants anything.
- The app keeps calculating the usage-based refund. BCO additionally checks the purchase binding, currency and the amount still refundable (BCO-AI-6).

Document both corrections with synthetic examples in the Central payments contract v1.

### Withdrawal refusal follow-up (2026-12-14)

Supersedes the "4xx with a stable code" rule above.

- **Final statuses.** Only HTTP 409 and 422 with a stable `code` are a final BCO refusal. Every other outcome, including 401, 403, 408, 429, any other 4xx, timeout, transport failure and 5xx, keeps the request pending with the same idempotency key and body. Update the contract text in billing.md accordingly.
- **After a refusal.** The declaration stays valid with its receipt time and original calculation, so the statutory withdrawal deadline remains met. The local withdrawal state and the user's withdrawal response show it as refused with its code, never as already withdrawn. The user cannot file a second declaration for the same purchase.
- **Resubmission.** An operator-run management command resubmits a corrected calculation for one refused declaration under a new idempotency key. It records the corrected calculation next to the original and keeps the refusal history; the request then follows the normal pending and requested path. It refuses a declaration that is not refused. No user or app-admin path resubmits.
- A BCO `withdrawal_confirmed` or refund for a declaration that is refused or resubmitted matches that declaration once and is never resent afterwards.

### Team beneficiary clarification (2026-12-15)

Align Central payments contract v1 with the shipped DCM-BILL-21 behaviour at c6f64d2 and BCO-AI-6. This amendment is documentation only, confined to `docs/design/billing.md` and this work order. No runtime change, new release, consumer pin or activation.

For a team package, `payer_ref` always identifies the authenticated local payer. The `team` beneficiary is the verified team UUID when team context is supplied or required. Missing required context, invalid context or missing team administration authority blocks checkout before any provider request. Only purchases without supplied or required team context use the local payer ID as the team beneficiary. Delivery must match the original stored beneficiary. A later membership change must never redirect credit.

Check the wording and synthetic examples for both valid cases and the refusal against checkout and delivery in the published code. Preserve the existing acceptance criteria and record the independent review and evidence for this clarification separately.

## Scope + non-goals

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already has Stripe checkout, grants, team seats, an append-only ledger and AI cost recording. UCM consumes billing responses.
- Non-goals: No live Stripe provisioning, automatic conversion of legacy contracts, activation for other apps or changes to unrelated object subscription lifecycles.
- Carried: 20209a3c (DCM-BILL-19), 39345929 (DCM-BILL-19), a74d5f8a (DCM-BILL-19), ed5af3f1 (DCM-BILL-19)

## Tier and prerequisites

DCM-PRIV-14 (3.71.0) includes BILL-18. DCM-BILL-19 and DCM-BILL-20 precede CHAT-38/39 and BILL-21. No consumer rollout gates billing development. BCO work may continue in parallel.

Tier 3 · Effort: 9/10 · shared core. The 2026-12-14 contract corrections alone: Effort 3/10. The withdrawal refusal follow-up alone: Effort 3/10.

Coordinate BCO-AI-4 and BCO-AI-6. Preserve DCM-BILL-11 price reconciliation and legacy billing.yaml consumers.

**Release role.** Contributor to the pilot release owned by DCM-BILL-21. No version bump, separate publish or consumer pin in this order. No major release is authorized. A major requires separate Operator approval naming the exact version.

**Schema recovery.** Keep migrations additive. Before the first dependent write, abort adoption and leave the compatible schema in place. After use, suspend affected writes and repair forward, preserving offer versions, price identities and existing subscriptions. No down migration, database rewind or recreation of financial history.

## Risks

A stale or modified client could pay a lower amount or receive the wrong grant.

## Required evidence

- DCM-BILL-19-T1 (backend) — Prove legacy compatibility, unsupported keys, immutable subscriptions, tampering, stale revision, BCO amount mismatch, annual versus monthly terms and duplicate payment delivery with fake BCO. Use fake Stripe only for unchanged direct legacy cases. Verify independent EUR prices for monthly, annual and package offers, unchanged credits, missing EUR, tampered currency and an annual price clearly paired with monthly credits. Exercise January 31, leap day, delayed job, BCO event replay, all twelve windows, cancellation, refund, legacy single grant and transition at the next eligible term. Test upgrade from the preceding schema, pre-write abort and forward correction with populated offer versions, price identities and existing subscriptions. Restore regression under BCO-UI-35. Replay an older offer after a price change. Reject stale checkout and keep existing paid terms. Verify compatibility with both the DCM-PRIV-13 and DCM-PRIV-14 baselines and consumers without managed modes. No billing operation may alter an app masking decision. Test a cancellation during a paid annual term with unused monthly and purchased credits, followed by term end and a fresh purchase. Prove purchased tokens remain usable on eligible free features and isolated from another app and team. Deny a mid-term change. Replay a BCO-confirmed refund and verify only the affected purchase changes once. Exhaustion creates no payment. Use fake BCO with Stripe access disabled and no Stripe secrets. Cover app-authorized checkout, isolated object payer, competing admins, duplicate start, tampered return, pending payment, provider success during app downtime, retry after lost acknowledgement, out-of-order delivery, cancelled term, duplicate refund and failed renewal. Prove one local effect, strict environment and subject isolation, historical replay safety, no direct provider call even on timeout, and no new credit from return data. Test a project Admin cancelling at term end without access to another payer's portal, deferred withdrawal and local access within the paid period while BCO is down.
- DCM-BILL-19-T2 (backend) — With fake BCO acknowledge applied, duplicate and rejected deliveries in one batch and assert each outcome and the rejection reason reach BCO. The rejected delivery's successors stay pending, and a corrected redelivery for the same sequence under a new ID applies and releases them. A final withdrawal refusal is recorded once with its code and not resent; a timeout or 5xx keeps the same key and body pending. DCM-BILL-19-T1 stays green.
- DCM-BILL-19-T3 (backend) — With fake BCO, 409 and 422 with a stable code are final; 401, 403, 408, 429, a coded 400 and a 4xx without a code stay pending with the same key and body, also when the fake transport raises the refusal itself. A refused declaration answers a second withdrawal as refused with its code and creates no second declaration. The resubmission command sends the corrected calculation under a new key, keeps the original calculation, receipt time and refusal history, and refuses a declaration that is not refused. A BCO confirmation for a refused or resubmitted declaration applies once and stops resending.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Additional boundaries in `src/django_core_micha/billing/`: `urls.py`, `object_checkout.py`, `object_portal.py`, `object_lifecycle.py`, `withdrawal.py`, `management/commands/billing_reconcile.py`, `tests/test_object_checkout.py`, `tests/test_object_customer_portal.py`.

- Existing scope: `src/django_core_micha/billing/config.py`, `src/django_core_micha/billing/views.py`, `src/django_core_micha/billing/stripe_service.py`, `docs/design/billing.md`, `src/django_core_micha/billing/models.py`, `src/django_core_micha/billing/services.py`, `src/django_core_micha/billing/contracts.py`.
- Evidence locations: `src/django_core_micha/billing/tests/test_plan_price_reconciliation.py`, `src/django_core_micha/billing/tests/test_checkout_attempts.py`, `src/django_core_micha/billing/tests/test_chf_catalogue.py`, `src/django_core_micha/billing/tests/test_contracts_lifecycle.py`, `src/django_core_micha/billing/tests/test_stripe_chunk_b.py`, `src/django_core_micha/billing/tests/test_withdrawal_execution.py`, `src/django_core_micha/billing/tests/test_withdrawal_refund_event.py`, `src/django_core_micha/billing/tests/test_domain.py`.
- Environment: DCM test interpreter and existing database fixtures. PostgreSQL for concurrency.
- Schema and migration tests: `src/django_core_micha/billing/migrations/`, `src/django_core_micha/billing/tests/test_billing_migrations.py`.
- Withdrawal refusal follow-up: `src/django_core_micha/billing/central_payments.py`, `central_withdrawal.py`, `payment_delivery_refunds.py`, `withdrawal.py`, `management/commands/`, `docs/design/billing.md`; evidence `tests/test_central_withdrawal_refusal.py`, new `tests/test_central_withdrawal_resubmit.py`.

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

Cover the client and receipts in `billing/tests/test_central_payments.py` and `billing/tests/test_payment_delivery.py`. Keep the protocol aligned with the final installment, catalogue and compatibility suites. Account for every direct Stripe call in the existing candidate before landing. Include independent security review and permission checks for the payment boundary.

Use the configured orchestrator workflow and independent review for this snapshot. Record actual routing, scoped tests, acceptance results per criterion and outstanding findings here. Keep every row unverified until evidence exists.

## Gate record

Gate #1 approved by the operator 2026-12-15 (BCO coordination chat 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_a984f14cc6db47cf871f2a0070103e04). Reopen DCM-BILL-19 solely to clarify the existing team beneficiary contract in documentation together with BCO-AI-6. No release or runtime change.

Gate #1 approved by the operator 2026-12-14 for the withdrawal refusal follow-up (BCO Expertenchat, answer "Freigeben, Übergabetext"). No version bump, publish or consumer pin.

2026-12-14 — Operator decisions in the BCO Expertenchat on the two carried defects of the landed amendment (3d1c244): only HTTP 409 and 422 with a stable code are final ("Nur 409 und 422"); a refused declaration stays valid and an operator command resubmits a corrected calculation ("Erklärung bleibt, neu einreichen"). DCM-BILL-19 reopens for the withdrawal refusal follow-up in Part A. No version bump, publish or consumer pin. Gate #1 pending for this follow-up.

Gate #1 approved by the operator 2026-12-14 for the 2026-12-14 amendment (BCO Expertenchat, answer "Gate #1 freigeben"). No version bump, publish or consumer pin. Implementation still waits for an explicit start instruction.

2026-12-14 — Operator decision in the BCO Expertenchat ("Ja, Amendments schreiben") after a second static review of the landed implementation: `central_sync.py` acknowledges rejected deliveries by ID only, so BCO cannot tell them from applied ones, and `central_withdrawal.py` retries a final BCO refusal like an outage. DCM-BILL-19 reopens for the two contract corrections in Part A before the pilot release. No version bump, publish or consumer pin. Gate #1 pending for this amendment.

2026-12-13 — Operator decision in the BCO planning chat (“Stripe zentral über BCO”): BCO alone handles Stripe for participating apps. DCM handles app authorization and local fulfillment. This amendment supersedes earlier direct payment assumptions. The earlier start instruction applies to the original scope. Reconcile the current candidate with this amendment before landing. Gate #1 pending for the revised scope. Planning only, no new implementation, deployment or live payment approval.

2026-12-13 — Operator decision in the BCO planning chat (“Gut, bitte alles so anpassen”): split local subscription protection into DCM-PRIV-14 after BILL-18, with separate chat and completion permissions for every app. Central selection stays in CHAT-38/39. This planning amendment supersedes conflicting release and scope notes. No new handover, activation or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. Operator decisions 5A and 5B and explicit approval of the simplified billing scope. Purchased tokens survive cancellation in the original app. No automatic top-up. Follow the pilot limits in Part A and bigler-consult/WORK_ORDERS.md. Planning only. No new implementation, handover or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. DCM-PRIV-13 must be published and installable first. DCM and BCO billing may then proceed alongside all nine app reviews. No app rollout gates billing development. Planning only. No new implementation, handover or promotion approval.

Gate #1 approved by the operator 2026-12-12 (BCO planning chat, explicit reply approving the 23 pilot WOs, excluding Gemini and sciCORE). This approval covers DCM-BILL-19 at 8aef356.

The operator deferred implementation. Keep this WO planned and wait for an explicit start instruction. All prerequisites and later gates remain in effect.

2026-12-13 — Start instruction by the operator (BCO Expertenchat, answer "Ja, starten"), after DCM-BILL-18 landed (7355037) and DCM-PRIV-14 was published as django-core-micha 3.71.0. Implementation starts on the Part A above; no version bump or publish in this order.

2026-12-13 — Operator decision in the Orchestrator chat ("Approved, proceed"), after the Orchestrator paused landing: Gate #1 approved for the revised scope (central BCO payments, Part A at 2c91af7). Preserve the existing working tree, reuse compatible catalogue, installment and validation logic, replace app-side Stripe dependencies for published offers with the central BCO payment contract, keep legacy consumers compatible, review and land the complete revised WO together. No version bump, publish or consumer pin.

## Completion

### Team beneficiary clarification, 2026-12-15

Accepted the documentation amendment against the published implementation. In `published_checkout.py`, payer 42 with verified administration rights sends payer_ref "42" and the selected team UUID. With context neither supplied nor required, both IDs are "42" and the beneficiary type remains team. Missing required context, invalid context or insufficient authority stops checkout before provider contact. In `payment_delivery.py`, the stored attempt supplies user_id and team_uuid. A different beneficiary fails validation even after a membership change.

Implementation used codex/gpt-6.1-terra medium. Gate #1 at dc92246 authorized round 7 for this amendment. Independent review of docs/design/billing.md used codex/gpt-6.1-terra · lenses: requirements, engineering, tests, sec_review · 0 raised · 0 accepted · worst accepted: none. Self-check covered both synthetic payloads and refusal. Prior acceptance criteria and evidence remain unchanged. No runtime tests rerun for this documentation-only change. No release, pin or activation. Part B: accurate.

### Withdrawal refusal follow-up, 2026-12-14

Only coded 409/422 refusals stop retries. Both withdrawal responses and contract summaries expose refusal. The operator command preserves receipt and history across corrections. For an ordinary refund to settle a withdrawal, BCO must echo the relevant request key in withdrawal_ref and match the payment, currency and amount. Coordinate this v1 field with BCO-AI-6. No release changes.

Implementation and fix worker ran codex/gpt-6.1-terra medium. Independent rounds 5 and 6, authorized by amended scope, ran envelope, regression, tests and sec_review on codex/gpt-6.1-terra and duplication on codex/gpt-6-luna. Round 5 accepted six defects covering refund identity, raised refusals, API responses, corrected body, history and validation. Round 6 accepted five findings including one nit. Self-checked closing fixes routed matched partial refunds through existing withdrawal completion, expanded raised outcomes and tested the current key and revoked access. Two non-blocking test gaps carried. The four earlier withdrawal findings are resolved.

Acceptance T1 252, T2 41 and T3 53 passed. After a database collision and global package import errors, used the repo test venv first on PATH and serialized runs. T3 caught a nullable join lock missed by both reviews. Restricted FOR UPDATE to the declaration like execute_pending and self-checked before green runs. Scoped gate ran 71 tests with no skips, red or missing units (3380 prior greens). Log .claude/scratch/tests-django-core-micha-20261214-142603/backend.log.

### 2026-12-14 amendment

The operator started the amendment at 471f617. Codex parent implemented after the gpt-6.1-terra credit failure also excluded Luna. Part B: errors: Orchestrator added missing central modules and test paths.

Acceptance passed T1 (252) and T2 (5) after starting the declared test database. Backend gate ran 47 tests green (tests-django-core-micha-20261214-125717), retaining 3347 earlier greens. No permission or WebSocket inventory changed. Local rejection reasons come from fixed validation and refund codes. No new provider call, permission change or release.

Review, round 4 authorized by the amended Envelope (review-lenses handle .claude/scratch/review-DCM-BILL-19-r4). Envelope and sec_review (Claude Sonnet) and duplication (Claude Haiku) were collected. The Haiku regression and tests lenses timed out twice (300 s, including the one recovery), and closing the round unverified needs an interactive operator confirmation the runtime could not give. The Orchestrator therefore ran those two lenses as fresh Claude Sonnet reviewer instances without inherited context, read-only, on the same diff (scratch diff bill19-r5-diff.txt). This is a documented substitution, not a runner-collected round. Counts after deduplication: 11 raised, 10 accepted, worst accepted: defect, none a blocker; 5 carried.

Fixed: coded 4xx finality including 401/403/408/429 now stated in billing.md; test hardening (regex boundaries, extra final status 429, idempotency key equality, effect key and acknowledged_at of the corrected delivery). Carried (five rows in work-orders/carried.md): the breadth of final 4xx statuses (sec defect, Part A wording) and a refused withdrawal leaving the declaration `accepted` so the user cannot withdraw again (regression defect, Part A silent): both need an operator decision, neither was changed because Part A fixes the contract. Rejected: envelope nit on the reason source (reasons are fixed codes, verified in payment_delivery.py).

Part B: errors: Orchestrator added missing central modules and test paths (found by the Orchestrator). An uncommitted Part B line mapping the amendment (central_sync.py, central_payments.py, central_withdrawal.py, tests/test_payment_pull.py, both T2 files, contract in docs/design/billing.md) was taken out of Part B so the landing stays inside Completion; the map is the file list of this landing.


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-19-T1 | T | pass | 2026-12-14 14:25 | .claude/scratch/acceptance-DCM-BILL-19 @686dee7+88a5d449; scope backend, 252 tests, batched x2; shared batch wall 44.35s; reported test time 41.00s; files/classes: src.django_core_micha.billing.tests.test_annual_installments 1.00s, src.django_core_micha.billing.tests.test_billing_migrations 2.51s, src.django_core_micha.billing.tests.test_central_acknowledge_outcomes 0.77s, src.django_core_micha.billing.tests.test_central_payments 0.29s, src.django_core_micha.billing.tests.test_central_withdrawal_refusal 7.65s, src.django_core_micha.billing.tests.test_checkout_attempts 4.76s, src.django_core_micha.billing.tests.test_chf_catalogue 0.75s, src.django_core_micha.billing.tests.test_contracts_lifecycle 1.49s, src.django_core_micha.billing.tests.test_domain 0.70s, src.django_core_micha.billing.tests.test_installment_catchup 0.30s, src.django_core_micha.billing.tests.test_installment_lifecycle_triggers 1.81s, src.django_core_micha.billing.tests.test_installment_reconstruction 0.40s, src.django_core_micha.billing.tests.test_installment_refund_terms 1.11s, src.django_core_micha.billing.tests.test_installment_schedule 0.24s, src.django_core_micha.billing.tests.test_object_checkout 0.11s, src.django_core_micha.billing.tests.test_object_checkout_concurrency 2.52s, src.django_core_micha.billing.tests.test_object_customer_portal 0.13s, src.django_core_micha.billing.tests.test_object_lifecycle 0.14s, src.django_core_micha.billing.tests.test_offer_catalogue 0.24s, src.django_core_micha.billing.tests.test_payment_delivery 3.45s, src.django_core_micha.billing.tests.test_plan_price_reconciliation 6.78s, src.django_core_micha.billing.tests.test_published_catalogue_revisions 0.05s, src.django_core_micha.billing.tests.test_purchased_token_limits 0.09s, src.django_core_micha.billing.tests.test_stripe_chunk_b 0.71s, src.django_core_micha.billing.tests.test_withdrawal_execution 1.65s, src.django_core_micha.billing.tests.test_withdrawal_refund_event 1.34s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-19-T2 | T | pass | 2026-12-14 14:25 | .claude/scratch/acceptance-DCM-BILL-19 @686dee7+88a5d449; scope backend, 41 tests, batched x2; shared batch wall 44.35s; reported test time 41.00s; files/classes: src.django_core_micha.billing.tests.test_annual_installments 1.00s, src.django_core_micha.billing.tests.test_billing_migrations 2.51s, src.django_core_micha.billing.tests.test_central_acknowledge_outcomes 0.77s, src.django_core_micha.billing.tests.test_central_payments 0.29s, src.django_core_micha.billing.tests.test_central_withdrawal_refusal 7.65s, src.django_core_micha.billing.tests.test_checkout_attempts 4.76s, src.django_core_micha.billing.tests.test_chf_catalogue 0.75s, src.django_core_micha.billing.tests.test_contracts_lifecycle 1.49s, src.django_core_micha.billing.tests.test_domain 0.70s, src.django_core_micha.billing.tests.test_installment_catchup 0.30s, src.django_core_micha.billing.tests.test_installment_lifecycle_triggers 1.81s, src.django_core_micha.billing.tests.test_installment_reconstruction 0.40s, src.django_core_micha.billing.tests.test_installment_refund_terms 1.11s, src.django_core_micha.billing.tests.test_installment_schedule 0.24s, src.django_core_micha.billing.tests.test_object_checkout 0.11s, src.django_core_micha.billing.tests.test_object_checkout_concurrency 2.52s, src.django_core_micha.billing.tests.test_object_customer_portal 0.13s, src.django_core_micha.billing.tests.test_object_lifecycle 0.14s, src.django_core_micha.billing.tests.test_offer_catalogue 0.24s, src.django_core_micha.billing.tests.test_payment_delivery 3.45s, src.django_core_micha.billing.tests.test_plan_price_reconciliation 6.78s, src.django_core_micha.billing.tests.test_published_catalogue_revisions 0.05s, src.django_core_micha.billing.tests.test_purchased_token_limits 0.09s, src.django_core_micha.billing.tests.test_stripe_chunk_b 0.71s, src.django_core_micha.billing.tests.test_withdrawal_execution 1.65s, src.django_core_micha.billing.tests.test_withdrawal_refund_event 1.34s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-19-T3 | T | pass | 2026-12-14 14:25 | .claude/scratch/acceptance-DCM-BILL-19 @686dee7+1d6004d5; scope backend, 53 tests; wall 20.69s; reported test time 17.07s; files/classes: src.django_core_micha.billing.tests.test_central_withdrawal_refusal 17.07s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 32.94s; reported test time 9.96s; files/classes: src.django_core_micha.billing.tests.test_central_withdrawal_resubmit 9.96s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup | earlier tree: 686dee7+1d6004d5 |
<!-- acceptance:end -->
**Landed (2026-12-13): the complete revised WO in one change.** Published offers are sold, fulfilled, cancelled, refunded and withdrawn only through the central BCO payment contract; legacy consumers (no `catalogue: published`) keep direct Stripe unchanged. No version bump, publish or consumer pin; migrations 0011-0016 are additive.

**What was built.** Central client (`central_payments.py`, bearer plus app/environment headers, TLS except loopback/test hosts, no redirects, bounded timeout, never a Stripe fallback); opaque price identities (`dcmp_...` per app, offer, term, currency, revision, amount) created from the accepted catalogue; checkout with a durable purchase reference reserved before the BCO request (personal, team, object/project, per-subject serialization, derived idempotency key with generations); delivery v1 intake (`payment_delivery*.py`, `central_object_delivery.py`: dedupe by delivery id and business effect, per-contract sequence with pending hold, beneficiary/term/price/binding validation, ended contracts never reactivated, full refund ends the entitlement, partial refund keeps it); pull on return and by bounded catch-up with acknowledge-after-commit and replay (`central_sync.py`, `central_reconcile.py`, `billing_pull_payments`); outage behaviour (local entitlements keep working, no unconfirmed renewal, pending operations retained); payer-only portal and subject-authorized term-end cancellation via BCO; withdrawal through BCO once with the idempotency key persisted before the call (`central_withdrawal.py`); EUR and CHF explicit prices; annual terms paid once with twelve monthly installments tied to the paid term (`installments.py`, `billing_issue_installments`); Stripe events for published offers are ignored. Contract documented in `docs/design/billing.md` (Central payments contract v1).

**Criterion evidence.** DCM-BILL-19-T1 (backend): `acceptance.py` pass, 252 tests in 23 files (tree 2c91af7+e2523595). Whole backend scope with `--full shared-core`: 3381 green, 0 red, 3 skipped (log `.claude/scratch/tests-django-core-micha-20261213-191929/backend.log`). That earlier gate printed INCOMPLETE only because 26 listed units no longer existed (deleted `test_published_stripe_prices.py`, deleted Stripe-webhook published tests of `test_published_fulfilment.py`, two stale module-level ids). `tests.py` has no reset for stale units; the stale gate state file was set aside (kept as `backend.stale-before-rebuild.json.bak` under `.claude/scratch/test-gate/django-core-micha/DCM-BILL-19/`, no entry edited by hand) and a fresh whole-scope run on the final tree rebuilt it: `gate backend: GREEN  listed 3389  green 3389  red 0  missing 0` (tree ccef0f2+af59c10f, 3 skipped, log `.claude/scratch/tests-django-core-micha-20261213-202508/backend.log`).

**Review.** Round 1 ran on the superseded direct-Stripe candidate; its findings were obsolete and not counted. Round 2 (full diff, 5 lenses): 11 raised, 8 accepted (repeat purchase blocked by deterministic key, term span validation, duplicate effect consuming a sequence, partial refund reversing all credits, object access after early revocation, TLS rule, two weak tests). Round 3 closing (5 lenses): 9 raised, 8 accepted (renewal contiguity, purchase reference bound to one contract for every payer, system check before migrate, full refund ending subscription and team package, object blocks_purchase, two weak tests). Independent fresh delta review of the round-3 fixes (Claude reviewer and sec_reviewer instances, read-only): 6 raised, 5 accepted and fixed (out-of-order renewal rejected instead of held, full refund of an earlier term ending the current one, team package end clamp and contract end, a missing test); one nit carried. Rejected: Stripe webhook/reconcile/portal not served in a published app (Part A: no Stripe in central mode), documented, carried for an operator decision per app. Fixed findings of the first delta review had no further review beyond my own diff read and the green full runs.

**Closing questions (2026-12-13, set back to in-review).** Targeted fixes, no new full review round: (1) project-subscription rollback loop: the raise inside the atomic block of `apply_object_payment` was unreachable (the same condition is rejected as `contract_binding` by `_validate` under the subject lock), removed; a second contract for a blocked subject is now covered by a test (recorded rejection, replay is a duplicate). (2) Stuck sequence: a rejected row no longer holds its effect key (`_reject`), so a replay is judged again and a corrected redelivery of the same sequence applies and releases the pending successors; documented in `billing.md` as an operator alarm, test added; no automatic alarm (carried). (3) Catalogue validation before activation: read-only gate `manage.py billing_check_catalogue` (snapshots validate, every price has its identity), tests added, documented; the system check stays DB-free. (4) Independent fresh delta review (Claude `reviewer` instance, read-only, patch since the pre-fix-2 snapshot plus today's changes): no blocker; 2 defects, 3 nits raised. Fixed: team package full refund of an earlier term now also honours `later_term_paid` (test added), the effect-key test now proves the clearing, the blocking-subscription binding check now applies to `payment_confirmed` only so a late refund or end of an ended contract is not rejected while another contract blocks (test added). Carried: rejection of a `term_gap` payment stalls its contract's later sequences until a corrected redelivery (documented operator path); central `entitlement_ended` clears `blocks_purchase` unconditionally (legacy keeps it to period end). These last three small fixes were self-read and are covered by the green whole-scope run; they were not re-reviewed. `ended_at` on refunds stays a carried nit. Scheduler registration stays an app-side task.

**Notiz.** RAN: codex/gpt-6.1-terra effort high level high for every implementer dispatch (cleanup, fix round 1, fix round 2). STEP-DOWN: implementation -> level high: codex/gpt-6.1-terra effort high (medium runs stalled; the work was chunked into slices B1-B2c, fix rounds 1-2). Review routes: codex/gpt-6.1-terra (envelope, regression, tests, sec_review), codex/gpt-6-luna (duplication), claude read-only subagents for the delta.

**Deviations from the Envelope.** Scheduler registration (`billing_issue_installments`, `billing_pull_payments`) is a consumer change, not in this repo. App isolation is structural (the offer, attempt and delivery binding), no app column. Provider-ref columns on legacy models keep their `stripe_*` names and hold opaque BCO refs for central subscriptions. `object_subscription` is added to the published offer kinds. The BCO side (BCO-AI-6, BCO-AI-4) and the BCO-UI-35 restore point are not implemented here; BCO-UI-35 stays open.

**Foreign path.** A stray directory `src;C` in the repo root is not part of this WO and was left untouched.

**Carried.** Four open rows in `work-orders/carried.md` (system check no longer validates the catalogue, mitigated by `billing_check_catalogue`; legacy contracts in a switched app, per-app decision before activation; stuck sequence after a rejected delivery, no automatic alarm; ended_at unclamped); the object_purchase_blocked row is resolved and removed. Two further nits are carried below.

Part B: errors: Part B named only the existing boundaries (urls, object_*, withdrawal, reconcile command, config, views, stripe_service, docs, models, services, contracts); the central modules, installments, published_* modules, fulfilment_core and migrations 0011-0016 are new files not mapped (found by the Orchestrator).
