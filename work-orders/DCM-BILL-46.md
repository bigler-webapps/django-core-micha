# DCM-BILL-46 — A failed renewal is visible to the app

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app can tell a person that the renewal of the subscription could not be collected, until when the access lasts, and that cancelling ends it at once.
- Today: after a failed renewal the purchase stays `active` with a past `period_end`. The access ends after the two days of grace; `me/` gives no reason, so the subscription page keeps saying "active, renews on" with a past date.
- Expected outcome, with a minor version:
  - **BILL46-01 Failed renewal.** The core stores `renewal_failed_at` of a purchase from `GET /v1/purchases/` and from the answers of cancel and resume, and gives it out in `me/` in every entry of `purchases` (ISO timestamp or null). It returns to null when BCO reports null. A missing or unusable value is null and never makes the purchase invalid, so an older BCO keeps working.
  - **BILL46-02 End of access.** Every entry of `purchases` also carries `access_until`: until when this subscription gives access by the existing rule (the end of the period, with the two days of grace while `active`), else null. It is null for a token package, a pending, an ended and a refunded purchase. The date may lie in the past.
  - **BILL46-03 Cancelling a failed renewal.** BCO answers this cancellation with `ended` instead of `cancel_scheduled`. The core takes the state over at once: the access from this subscription ends, a new subscription can be started, and the deletion of the own account is no longer held up by it.
  - **BILL46-04 Nothing else changes.** Grace, access, tokens, team and refund follow the same rules as before, with and without the new value.
  - **BILL46-05 Contract.** `docs/design/billing.md` describes both fields, the immediate end when a failed renewal is cancelled, and that a full refund ends the subscription at BCO.
- Existing capabilities: the purchase sync with its state fields, `access_end` for the rule of the grace, cancel and resume with the taken-over answer, `me/`.

## Scope + non-goals
- In scope: the outcomes above in the billing app, an additive nullable column with its migration, tests, the contract text, `CHANGELOG.md`, the version.
- Counterpart: BCO-BILL-15 in `bigler-consult` delivers `renewal_failed_at` and the immediate end. The display is UCM-BILL-26.
- Decided:
  - The two days of grace stay.
  - The state stays `active` while a renewal is failed; there is no new status.
  - Members of a team learn nothing about the payment of the payer; only the payer's own `purchases` carry the values.
- Carried: none
- Non-goals: messages by e-mail or in the app, the operator overview, the checkout, adoption in the apps. Left out on purpose: 9f2edcc8, 65203c46, ed1e97ee and d32c61ba, other parts of the same files.

## Tier · precondition / gate
- Tier: 3 (billing state in a shared core). Effort: 2/10.
- Precondition: none; it can be built and released before or after BCO-BILL-15.
- Rollback: free, the column is additive and nullable.

## Risks
- **A lost purchase state.** The value is information only; an unusable one must never keep a state from being applied.
- **A value that stays behind.** An ended, refunded or renewed purchase must not keep saying that its renewal failed.
- **Two rules for the grace.** `access_until` uses the existing rule and does not repeat the number of days.

## Required evidence
- DCM-BILL-46-T1 `test_purchase_details.py`, `test_purchase_sync.py`: BILL46-01 and -02, with missing and unusable value, set, cleared, unchanged state not written again; older BCO.
- DCM-BILL-46-T2 `test_purchase_actions.py`, `test_account_deletion.py`: BILL46-03 with the answer `ended`, a new checkout afterwards, no open matter of the account deletion.
- DCM-BILL-46-T3 `test_renewal_grace.py`, `test_purchase_expiry.py`, `test_me_details.py`, `test_billing_migrations.py`: BILL46-04.
- All files in `src/django_core_micha/billing/tests/`. BILL46-05 by reading the diff.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/billing/purchase_sync.py`: `parse_purchase`, `_time` (raises for an unusable value), `_STATE_FIELDS`, `_needs_nothing`, `apply_purchase` (a refunded row takes price fields only).
- `src/django_core_micha/billing/models.py:134`: `CentralPurchase`; latest migration `migrations/0033_purchase_resume_requested_at.py`.
- `src/django_core_micha/billing/services.py:23-33`: `RENEWAL_GRACE`, `access_end`, `entitled`.
- `src/django_core_micha/billing/views.py`: `_purchase_row`, `_purchase_state`, `me`, `_purchase_action`.
- `src/django_core_micha/billing/purchase_actions.py`: `cancel` (text "Cancel at the end of the period"), `_change`.
- `src/django_core_micha/billing/purchase_checkout.py`: `RUNNING`, `_other_checkouts`; `account_deletion.py`: `open_matters`.
- Contract: `docs/design/billing.md:54` (purchase state), "BCO calls", "Renewal grace", the table of `me/` (`purchases`, :93).
- Tests: `src/django_core_micha/billing/tests/`; version in `pyproject.toml`, `CHANGELOG.md`.
- Environment: PostgreSQL and SQLite test runs; migrations of the core run in every consumer.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-46 --repo django-core-micha`. The tests of the core need `.venv-test/Scripts` first in the PATH.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-BILL-46 --select` once after the last fix. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`. Only own files; `work-orders/DCM-BILL-41.acceptance.json` and `work-orders/flakes.jsonl` are foreign.
- Release as a minor version by the normal flow of the core. No step in a consumer; the pins follow in their own orders.
- Report the version to the Billing Expert (BCO/Maana).

## Gate record

Gate #1 approved by the operator 2026-12-27 (chat "Billing Expert", reply "Alle vier freigeben" to the question whether to release the four orders BCO-AI-28, BCO-BILL-15, DCM-BILL-46 and UCM-BILL-26; implementation by the Core Expert, release as a minor version).

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-46-T1 | T | pass | 2026-12-27 10:09 | .claude/scratch/acceptance-DCM-BILL-46 @e67214b+7e3a0b62; scope backend, 51 tests, batched x3; shared batch wall 55.39s; reported test time 51.48s; files/classes: src.django_core_micha.billing.tests.test_account_deletion 2.83s, src.django_core_micha.billing.tests.test_billing_migrations 32.28s, src.django_core_micha.billing.tests.test_me_details 0.46s, src.django_core_micha.billing.tests.test_purchase_actions 0.83s, src.django_core_micha.billing.tests.test_purchase_details 10.86s, src.django_core_micha.billing.tests.test_purchase_expiry 0.34s, src.django_core_micha.billing.tests.test_purchase_sync 1.10s, src.django_core_micha.billing.tests.test_renewal_grace 2.77s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-46-T2 | T | pass | 2026-12-27 10:09 | .claude/scratch/acceptance-DCM-BILL-46 @e67214b+7e3a0b62; scope backend, 62 tests, batched x3; shared batch wall 55.39s; reported test time 51.48s; files/classes: src.django_core_micha.billing.tests.test_account_deletion 2.83s, src.django_core_micha.billing.tests.test_billing_migrations 32.28s, src.django_core_micha.billing.tests.test_me_details 0.46s, src.django_core_micha.billing.tests.test_purchase_actions 0.83s, src.django_core_micha.billing.tests.test_purchase_details 10.86s, src.django_core_micha.billing.tests.test_purchase_expiry 0.34s, src.django_core_micha.billing.tests.test_purchase_sync 1.10s, src.django_core_micha.billing.tests.test_renewal_grace 2.77s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-46-T3 | T | pass | 2026-12-27 10:09 | .claude/scratch/acceptance-DCM-BILL-46 @e67214b+7e3a0b62; scope backend, 35 tests, batched x3; shared batch wall 55.39s; reported test time 51.48s; files/classes: src.django_core_micha.billing.tests.test_account_deletion 2.83s, src.django_core_micha.billing.tests.test_billing_migrations 32.28s, src.django_core_micha.billing.tests.test_me_details 0.46s, src.django_core_micha.billing.tests.test_purchase_actions 0.83s, src.django_core_micha.billing.tests.test_purchase_details 10.86s, src.django_core_micha.billing.tests.test_purchase_expiry 0.34s, src.django_core_micha.billing.tests.test_purchase_sync 1.10s, src.django_core_micha.billing.tests.test_renewal_grace 2.77s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 178 green 178 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-46/backend.json)
- Acceptance: 3 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-46.md, acceptance block)
- Review: claude/haiku, claude/sonnet · lenses: requirements, engineering, tests, sec_review · 6 raised · 2 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-46-r1/collected.json)
- Findings not accepted: 2009cb2f defect incorrect; eac38f8c defect duplicate; 5f5c1505 defect incorrect; 07c0631c defect incorrect. 2009cb2f and eac38f8c (also raised by requirements): `services.access_end` returns None for a missing `period_end` and a non-entitling status. 5f5c1505: `_time` raises `InvalidPurchase`, a `ValueError`, for a non-string. 07c0631c: `stored_team` creates the payer's row and only the requester's own rows are serialised. The ledger captured none of the four numbered requirements items; counted by hand: two repeat the above (`period_end`, resume path, accepted as 2b362618), the views claim is closed by the accepted 565ea2ca, and "expiry and me-details test files unchanged" is rejected: T3 asks for them to run, and token expiry with the new value is covered in `test_renewal_grace.py`.
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: implementation claude/sonnet (L3, Codex on quota hold); test fix claude/sonnet; reviews claude/haiku (requirements, tests), claude/sonnet (engineering, sec_review)
- Orchestrator edit before the review (covered by it): an out-of-range `renewal_failed_at` (leaves the calendar in UTC) is null instead of failing the save; one test case added, one test fixture of the implementer corrected.
- BILL46-05: checked by reading the diff of `docs/design/billing.md`.
- Part B: accurate
- Lessons learned: a new field on `CentralPurchase` that must not outlive the subscription has to be nulled in `parse_purchase`, because a refunded row takes only price fields later. The requirements lens ran at level L2 although Tier 3 names L3 as its floor (workspace review routing, not changed here).
<!-- closeout:end -->