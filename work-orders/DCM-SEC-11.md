# DCM-SEC-11 — Withdrawal never refunds tokens that are still spent after the request (S496)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: A central withdrawal refunds exactly what the customer has not used. Tokens bought with the withdrawn purchase can no longer be spent once the refund amount is fixed (security finding S496, P3, latent: central payment path, develop / maana staging only).
- Expected outcome:
  - When `request_declaration_withdrawal` (and the purchase path next to it) fixes the refund amount, the same transaction takes the purchase's remaining grant and purchase tokens out of use (a hold or zeroing entry with a stable reference per entry). From then on a debit cannot use them; the refund amount and the held tokens match by construction.
  - A withdrawal the centre refuses, or one that ends failed without a refund, gives exactly those tokens back once, with their original expiry. A confirmed withdrawal finds nothing left to zero in `_reverse_payment_grants` and changes no balance twice.
  - A refused withdrawal no longer leaves the declaration `accepted` (carried row 39345929): a later `withdraw` call can make a new request instead of returning the refused one.
  - Behaviour for `withdrawal_policy == "full"` and `object_subscription` contracts is unchanged apart from the same hold.
- Existing capabilities (1-3 lines): central withdrawals (DCM-BILL-19), local effects of confirmed refunds (`payment_delivery_refunds.py`), refund calculation (`withdrawal.refund_amount`).

## Scope + non-goals
- In scope: withdrawal request, refusal and confirmation paths for token purchases and subscriptions in `billing/central_withdrawal.py` and `billing/payment_delivery_refunds.py`, plus focused tests.
- Explicit non-goals / do-not-touch: the refund formula itself; Stripe-webhook (legacy) refunds; central reconciliation; installments; team runtime files; any app repo.
- Carried: 39345929 (DCM-BILL-19)
- Non-goal (carried, in scope but left): b649ba0e (DCM-BILL-19, `ended_at` after a full refund), a74d5f8a (DCM-BILL-19, refused declaration in the state filters) unless the fix touches the same lines.

## Tier · precondition / gate
- Tier: 3 — money and token balances in the shared billing core. Effort: 5/10.
- Precondition: none. Release: next DCM minor after the current PyPI version; app pins follow in their own WOs.

## Risks
- A hold that is not released on every refusal or failure path locks paid tokens permanently.
- Lock order must stay package-before-account as in `_reverse_payment_grants`, or concurrent debits deadlock.

## Required evidence
- DCM-SEC-11-T1 (backend) — Buy, request a withdrawal, try to spend: the debit is refused (or uses other tokens only); confirmation then refunds the amount fixed at request time and changes no balance again.
- DCM-SEC-11-T2 (backend) — A refused and a failed withdrawal restore the held tokens exactly once with their original expiry; the declaration is no longer `accepted` and a new withdrawal request is possible.
- DCM-SEC-11-T3 (backend) — Existing withdrawal and refund tests stay green: `test_central_withdrawal.py`, `test_central_withdrawal_refusal.py`, `test_central_withdrawal_resubmit.py`, `test_payment_delivery_refunds.py`, `test_withdrawal_execution.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Amount fixed at request: `src/django_core_micha/billing/central_withdrawal.py:14` (`_calculation`), `:29` (`request_declaration_withdrawal`), and `request_purchase_withdrawal` in the same file.
- Zeroing at confirmation: `src/django_core_micha/billing/payment_delivery_refunds.py:11` (`_reverse_payment_grants`), `:42` (`apply_confirmed_refund`).
- Owner accounts and lock order: `_owner_accounts` in `billing/contracts.py` and `billing/withdrawal.py`.
- Debits: `billing/services.py:81` (`debit_tokens`), read only.
- Tests: new `src/django_core_micha/billing/tests/test_withdrawal_token_hold.py`; existing tests listed in T3.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-SEC-11 --repo django-core-micha --area backend`.

Launch evidence: <fill per the shared adapter's record>.

## Review routing

Tier 3 per `AGENTS.md` → Reviews, independent review before landing.

## Verification

`tests.py` for DCM-SEC-11-T1..T3 via `acceptance.py`. Publish the release on PyPI with the usual procedure and record the version in Completion.

## Register + commit

Land with `land.py`; register row with landing SHA, review line and PyPI version. Report SHA and version to the BCO Expertenchat.

## Gate record

Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi: "Ja, alle drei" for DCM-SEC-11, DCM-SEC-12 and MAANA-SEC-3, after BCO-SEC-4 was dropped).

## Completion

