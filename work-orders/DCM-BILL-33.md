# DCM-BILL-33 — Purchase sync, refund and team corrections before the joint major

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: the defects the reviews of DCM-BILL-28 and DCM-BILL-29 left open in the new purchase and team code are fixed before apps adopt the major.
- Expected outcome:
  - **Refund.** After a full refund no token of that purchase is spendable, including tokens a reversed debit gave back before or after the refund. The token ledger's sum equals the balance after every repeat of the sync.
  - **Stale states.** A purchase item without a valid `updated_at` is not applied and is counted as invalid; an older list never turns an ended or refunded purchase active again.
  - **Sync cost.** A sync run that finds nothing changed writes nothing, and its number of queries does not grow with the number of unchanged purchases.
  - **Sync inside a request.** `checkout/` and `checkout/attempts/<reference>/` together trigger at most one full sync per app in 10 seconds, whatever the number of users and attempts. A buyer returning from the payment page still sees the payment within the polling of the page.
  - **Invitations.** Accepting an invitation closes the team's other pending invitations to verified addresses of the same person, so they take no place.
  - **Invitation date.** `GET team/` returns `period_end` (ISO date-time or null) for each invitation addressed to the user: the end of the inviting team's current period (prototype row INV-V1).
  - **Former members.** A person who left, was removed or whose team dissolved gets the end of that access as `access.ends_at` instead of null.
- Existing capabilities: `purchase_sync.py`, `team_service.py`, `services.access_state`, the cache throttle of `views._attempt_pull_due`, the BCO test fake.

## Scope + non-goals
- In scope: the outcomes above with their tests, `CHANGELOG.md` and `docs/design/billing.md`.
- Corrects: DCM-BILL-28
- Corrects: DCM-BILL-29
- Explicit non-goals / do-not-touch: any BCO endpoint; the frontend; prices, caps and groups; the version bump; the retention of invitation addresses (row 65203c46, a privacy decision of its own).
- Carried: c3d42577 (DCM-BILL-28), 959e93d1 (DCM-BILL-28), d0ac3b73 (DCM-BILL-28), ab5b597e (DCM-BILL-28), eb650673 (DCM-BILL-29), 997d9b30 (DCM-BILL-29), efee8d5f (DCM-BILL-29), a6878297 (DCM-BILL-29), f07fee75 (DCM-BILL-29)

## Tier · precondition / gate
- Tier: 3 (billing).
- Effort: 5/10.
- Precondition: DCM-BILL-30 has landed on `main`.
- Rollback stance: forward-only, as for the package.

## Risks
- **A skipped unchanged item hides a missing grant.** An item counts as unchanged only when its stored state and its granted period both match.

## Required evidence
- DCM-BILL-33-T1: the billing suite, with one test per outcome above; the refund test covers a debit reversed before and after the refund; the cost test compares the queries of a second run with 1 and with 100 unchanged purchases; a second team purchase after the first team ended creates a new team.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Sync, refund, team end: `src/django_core_micha/billing/purchase_sync.py` (`parse_purchase`, `_remove_credits`, `_remove_refunded`, `_end_team`, `apply_purchase`, `sync_purchases`)
- Reversed debits: `src/django_core_micha/billing/services.py` (`reverse_debit`), sources in `models.TokenDebitSource`
- Access: `src/django_core_micha/billing/services.py` (`access_state`), `src/django_core_micha/billing/operator.py` (`_access`, the same rule in bulk)
- Sync triggers in requests: `src/django_core_micha/billing/views.py` (`checkout_attempt`, `_attempt_pull_due`), `src/django_core_micha/billing/purchase_checkout.py` (`start_checkout`)
- Invitations: `src/django_core_micha/billing/team_service.py` (`accept`, `open_invitations_for`), `src/django_core_micha/billing/team_views.py` (`_received`)
- BCO contract, read only: `bigler-consult/docs/api-contract.md`, `bigler-consult/backend/finance/purchase_views.py`
- Tests: `src/django_core_micha/billing/tests/test_purchase_sync.py`, `test_team_pool.py`, `test_team_api.py`, `central_fakes.py`
- Environment: PostgreSQL for the lock and query-count tests.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-33 --repo django-core-micha`. The precondition (DCM-BILL-30 on `main`) is met since 4f79e90.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-BILL-33 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. No version bump in this WO: dcm 4.0.0 is approved by the operator, but it is published only on the BCO Expertenchat's signal. The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Gate #1 approved by the operator 2026-12-22 (BCO Expertenchat, answer "Beide freigeben und starten" to the handover question for BCO-AI-24 and DCM-BILL-33)

## Completion
