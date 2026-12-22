# DCM-BILL-34 — Checkout repeats and refunds: corrections before 4.0.0

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: the four defects DCM-BILL-33 left open are gone before the first app sells. They are part of 4.0.0, which is published after this work order; no version bump here.
- Expected outcome:
  - **Refund and repeated reversals.** After a refund removed the refunded share of a credit that several purchases paid for, a later debit of the kept rest and its reversal give the whole amount back. Tokens of a purchase that was not refunded are never withheld, and tokens of the refunded one stay unspendable.
  - **Repeat of an ended subscription checkout.** The user gets either a new checkout or the reason that applies (`already_subscribed`) within one request, also while other users poll their attempts. The poll of another attempt cannot keep a repeat waiting. A cache outage does not block the repeat for longer than one failed try.
  - **Failed sync.** When the purchase list is unavailable or refused, or the item of this user could not be applied, no new subscription checkout starts on the old state: the answer is 502 `payments_unavailable` and the attempt stays open. The same repeat works once the list is reachable again.
  - **Repeat of a token package.** A package that was paid in the meantime appears after the repeat without waiting for the scheduled run: while no sync could run, the old attempt stays open, so its polling still triggers one.
  - **Team name.** Bidirectional overrides, zero-width characters and line separators in a team name are refused with 400 `invalid_name`.
- The limit on full syncs triggered by requests stays bounded per app; the number of central calls does not grow with the number of polling users.
- Existing capabilities: `request_sync_due`, `sync_purchases` (its counts already name unavailable, refused and failed), `refunded_credits`, the fake central service of the billing tests.

## Scope + non-goals
- In scope: the outcomes above with their tests, `docs/design/billing.md`, `CHANGELOG.md`.
- Explicit non-goals / do-not-touch: the BCO contract; the answers of the app API apart from the cases above; the schedule of `billing_sync_purchases`; new settings; migrations; the speed of reversals after a refund (1a3ee202).
- Corrects: DCM-BILL-33
- Carried: 2e5f8069 (DCM-BILL-33), 8018d393 (DCM-BILL-33), ea35e4af (DCM-BILL-33), f733da57 (DCM-BILL-33), 1d6bfc72 (DCM-BILL-33), e963895e (DCM-BILL-33), f3b8f356 (DCM-BILL-33)

## Tier · precondition / gate
- Tier: 3 (billing).
- Effort: 4/10.
- Precondition: DCM-BILL-33 on `main` (met, 1eda02e).

## Risks
- **Double purchase.** BCO refuses a second live subscription of the same kind itself; the core must not rely on it and must not weaken its own check.
- **Load on BCO.** A separate path for repeats must stay bounded, otherwise a retry loop fetches the whole list each time.

## Required evidence
- DCM-BILL-34-T1: the billing suite with one test per outcome: a debit reversed twice around a refund with one refunded and one kept source; a repeat while another attempt holds the sync slot; a repeat with an unavailable list, a refused list and a failed item; a package repeat while no sync may run; the bound on central calls; the refused team name characters; accepting an invitation leaves invitations to unverified and to other people's addresses open.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Checkout repeat: `src/django_core_micha/billing/purchase_checkout.py` (`start_checkout`, `_refused`)
- Sync and its request limit: `src/django_core_micha/billing/purchase_sync.py` (`request_sync_due`, `sync_purchases`), polling caller in `src/django_core_micha/billing/views.py` (`checkout_attempt`)
- Refund shares: `src/django_core_micha/billing/refunded_credits.py` (`refunded_tokens`, `_restored`, `withhold_restored`), callers `services.py` (`reverse_debit`) and `metering_settlement.py` (`reverse_ai_settlement`), sources in `models.TokenDebitSource`
- Team name: `src/django_core_micha/billing/team_service.py` (`_own_name`)
- Tests: `src/django_core_micha/billing/tests/test_request_sync.py`, `test_purchase_checkout.py`, `test_refunded_credits.py`, `test_team_name.py`, `test_team_api.py`, `central_fakes.py`
- Environment: PostgreSQL for the lock tests.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-34 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-BILL-34 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. No version bump in this WO: dcm 4.0.0 is approved by the operator, but it is published only on the BCO Expertenchat's signal after this WO is accepted. The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Gate #1 approved by the operator 2026-12-22 (BCO Expertenchat, answer "Zuerst Fixes, starten" to the question whether DCM-BILL-34 runs before dcm 4.0.0)

## Completion
