# DCM-AUTH-22 — Delete the own account in an app with billing

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a person without a running subscription and without an unfinished payment can delete the own account in every app, also where the billing of the core is installed. Today the start check `dcm_auth.E002` refuses the function in every such app, even in one that sells nothing (jg-ferien keeps only its AI costs there).
- Expected outcome, with a minor version:
  - **The person decides it, not the app.** An app with billing can switch the function on. `dcm_auth.E002` no longer refuses billing as such.
  - **What has to be settled first,** added by the core to the app's own list, in de, en and fr, with the way to the page of the subscription:
    - a subscription (personal or with seats) that is not cancelled, also while a renewal is unpaid;
    - a payment that is not finished: a purchase the payment service still holds as pending, or a started checkout that can still be paid.
  - **What does not stand in the way:** a cancelled subscription whose paid time still runs; tokens that are left; a trial; a seat in the subscription of somebody else.
  - **Said before deleting,** in the list of what is deleted, only where it applies to the person: the date until which the cancelled subscription would have run, and that the rest lapses without money back; for a subscription with seats, that the people with a seat lose it at once; how many bought tokens lapse, without money back; that the own seat ends. In the list of what stays, for a person who bought something: invoices and payment records at the payment service, as bookkeeping requires.
  - **Costs stay, the person does not.** The AI cost records stay without the person and without a reference that leads back to a call of the person. The token account, reservations, purchases, checkouts, trial mark, memberships and invitations to the person's address go with the account.
  - **Nobody is charged after the deletion.** The state is asked fresh from the payment service before deleting, for a person who ever started a purchase in this app. If the service cannot answer, nothing is deleted and the answer is the existing `503 Auth.ACCOUNT_DELETION_CHECK_FAILED`.
- Existing capabilities: the open matters, description and deleting step of DCM-AUTH-19; `cancel_scheduled` as the state of a cancelled subscription; ending a checkout at the payment service; the forced state sync before a repeated checkout; costs of a surviving payer kept without the person (DCM-BILL-44).

## Scope + non-goals
- In scope: the start check, the billing part of open matters, description and deleting, the reference in kept cost records, the texts in de, en and fr, contract documents, `CHANGELOG.md`, version bump.
- Decided by the operator 2026-12-25: whoever has no subscription and no debts may delete the account in every app, Maana included; a cancelled subscription is enough, the rest of the paid time lapses; left tokens lapse with a notice, without money back; a second free trial after deleting and registering again is accepted, so nothing about the address is remembered.
- Rules, decided:
  - "Debts" are unfinished payments: tokens are paid in advance, the core knows no other debt.
  - An app names the address of its subscription page in one setting. An app with paid AI (`DCM_AI_PAID`) that switches the function on without it fails the start check. In a free app without it the way leads to the start page.
  - An app without any purchase or checkout of the person makes no call to the payment service.
  - No call to the payment service happens while the account row is locked. The stored state is checked again inside the deleting step.
  - A free app that still holds a running subscription from earlier refuses the same way.
- Explicit non-goals / do-not-touch: switching the function on in an app (jg-ferien: JG-UX-93; Maana needs its own order); screens (the existing page shows both lists and the open matters); refunds; deleting accounts by the administration, which does not look at subscriptions today; changes at the payment service; a remembered trial.
- Carried: ed1e97ee (DCM-BILL-44)
- Left out on purpose: 65203c46 (DCM-BILL-29); only the invitations to the address of the deleted person are removed here.

## Tier · precondition / gate
- Tier: 3 (deletes accounts and billing data, and decides when money is no longer taken). Security review.
- Effort: 6/10.
- Precondition: DCM-CHAT-52 landed; one order at a time writes in this repository.
- Rollback: older code runs unchanged; an app that switched the function on has to switch it off first, because the old start check refuses it.
- Follow-up: JG-UX-93 in jg-ferien; an order for Maana.

## Risks
- **Charged without an account.** A subscription that runs on, or a checkout paid just after the deletion, takes money from a person who can no longer cancel. This is the main risk: an old stored state, two devices, or a payment service that does not answer must all end in "nothing deleted".
- **At the same moment:** a purchase state that arrives while the account goes must neither bring rows back nor leave half of them, and is no error afterwards.
- **A running AI call** that is settled after the deletion must not fail loudly, charge anybody else or bring the person back.
- **Other people:** members of a dissolved subscription and payers with a member who leaves keep correct balances; the monthly cost report for a surviving payer must not change or count twice when references are replaced.
- **Locks:** the deleting step holds the account; purchase, team and settlement lock in their own order. No new order that can block each other.
- **Wrong promise:** the texts say what lapses. The number of tokens and the date must be those of the moment of asking.

## Required evidence
- T1 `src/django_core_micha/billing/tests/test_account_deletion.py` (new): refused with a running subscription of both kinds, with an unpaid renewal, a pending purchase and a checkout that can still be paid; allowed with a cancelled subscription, left tokens, trial, seat, ended and refunded purchases; the texts in three languages only where they apply; stored state old and the service says otherwise, in both directions; service not reachable or refusing: nothing deleted; no call for a person who never bought; a purchase that appears between check and deletion; a purchase state for a deleted account is ignored; a running call settled afterwards; what is gone, what stays and that no reference leads back; members and payers unaffected; start check with paid AI with and without the page, and in a free app.
- T2 `tests/test_account_self_deletion.py` and the other tests of the deletion stay green; only the expectation that billing is refused changes.
- T3 `src/django_core_micha/billing/tests/test_ai_metering_account_deletion.py`, `tests/test_usage_report.py`, the tests of purchase sync, checkout and teams stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths relative to `src/django_core_micha/`.
- Start check, open matters, description, deleting step: `auth/account_deletion.py:158` (`configuration_check`), `open_matters`, `describe`, `delete_account`; order of the checks in `auth/account_deletion_views.py`.
- Purchases: `billing/models.py` (`CentralPurchase.ENTITLING`, `UNFINISHED`, `CheckoutAttempt`, `BillingTeam.payer`, `BillingTeamInvitation.email`, `TrialActivation`, `TokenAccount`, `AICostRecord`).
- Fresh state: `billing/purchase_sync.py:343` (`sync_for_repeat`, limited to one per person in 10 seconds), `:352` (`sync_purchases`); accounts that are gone: `_apply_all`, `apply_purchase`.
- Checkouts that can still be paid: `billing/purchase_checkout.py` (`attempt_status`, `_other_checkouts`, `_turns_out_paid`, `start_checkout`); a row stays `open` after it was paid.
- Client and its errors: `billing/central_payments.py`. Fakes for tests: `billing/tests/central_fakes.py`, `purchase_support.py`, `team_support.py`.
- AI calls on deletion: `ai_policy/guard_deletion.py`; settlement `billing/metering_settlement.py`, `ai_policy/ai_guard.py`; cost records `billing/services.py:~247`.
- Paid or free: `ai_policy/paid_declaration.py` (`ai_paid`).
- Contracts: `docs/design/account-deletion.md`, `docs/design/billing.md`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. No frontend. The security lens gets the risks of Part A and `docs/design/account-deletion.md` as context.

## Verification

Affected set of the account deletion, billing and AI guard tests; shared core, so the whole suite before the landing. Acceptance protocol `work-orders/DCM-AUTH-22.acceptance.json`. No call to the real payment service.

## Register + commit

Row DCM-AUTH-22. The push to `main` publishes the next minor version (normal flow). Confirm the release on PyPI and report the name of the new setting for JG-UX-93 and Maana.

## Gate record

Gate #1 approved by the operator 2026-12-26 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben" to the question whether to approve DCM-AUTH-22; it covers the implementation and its release as a minor version on PyPI, and Part A as of db2183c).

## Completion
