# DCM-BILL-28 — Purchase state instead of the delivery protocol, three product kinds, in-app cancellation, one-time trial

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: the central BCO payment path in the core reads each purchase's current state instead of an ordered event protocol. It knows only monthly subscriptions, token packages and a free trial. Cancellation happens inside the app.
- Expected outcome:
  - **Purchase state.** On every sync run the app fetches the whole list of its purchases with `GET /v1/purchases/` (contract below; operator decision 2026-12-21: no `changed_since`) and applies each state idempotently. There are no sequences, gap queue, overlap window, acknowledgements or rejected deliveries.
  - **Personal products.** A `personal_monthly` purchase grants its tokens once per paid period and, while active, the features listed in its catalogue entry. A `token_package` grants its tokens once. A refund ends access and removes the remaining tokens of that purchase.
  - **Token expiry** (operator decision 2026-12-21), through the ledger's existing `expires_at`: subscription tokens expire at the end of the period they were granted for, trial tokens at the end of the trial. Token package tokens never expire. Spending uses the tokens that expire first.
  - **One subscription per account.** A `personal_monthly` checkout by an account that already has a `pending`, `active` or `cancel_scheduled` `personal_monthly` purchase is refused `409 already_subscribed` before any BCO call; BCO refuses the same at `POST /v1/checkouts` (BCO-BILL-6). Token packages can be bought any number of times.
  - **Cancellation.** It is a button in the app. The app calls `POST /v1/purchases/<id>/cancel`, which cancels at the end of the period, and `POST /v1/purchases/<id>/resume` while the period runs. The user never leaves the app.
  - **Trial.** It is free, needs no payment details and makes no BCO call. It is a catalogue entry of kind `trial` with `duration_days` and `tokens`. It can be activated at most once per account and app; that record survives the trial's end. While active, it gives the features listed in its catalogue entry.
  - **Features** (operator decisions 2026-12-21). The app declares its features as a list of `{key, label}` in one setting. Every sync run sends that list with `PUT /api/app-config/features/`, without revision or acknowledgement, so a BCO state restored from another environment is corrected on the next run. A feature key in a catalogue entry that the app no longer declares is ignored. The plan-to-feature mapping `DCM_BILLING_PLAN_FEATURES` is replaced by the entry's `features` and added to the central removed-settings check of DCM-BILL-27.
  - **One app credential** (operator decision 2026-12-21). The central payment client authenticates with `DCM_AI_POLICY_ENROLLMENT_CREDENTIAL`, the credential the configuration sync already uses; `BCO_PAYMENTS_TOKEN` goes and is added to the central removed-settings check.
  - **Catalogue source.** The catalogue comes from the `catalogue` field of the app configuration state (DCM-BILL-27). Entries of other kinds are ignored.
  - **App API** under the core's billing URLs, the contract the ucm subscription page (UCM-BILL-15) consumes; each acts for the signed-in user:
    - `GET me/` returns the `usage_state`, the token balance, the user's purchases (`id`, `kind`, `status`, `period_end`, `product_id`), the trial state (`available` | `active` with its end and remaining tokens | `used`), the catalogue entries with their prices and the price card;
    - `POST checkout/` with `product_id` and `currency` starts the checkout; `checkout/attempts/<reference>/` stays;
    - `POST trial/` activates the trial;
    - `POST purchases/<id>/cancel/` and `POST purchases/<id>/resume/` cancel and resume the user's own purchase; another user's purchase answers 404; a BCO `409` passes its code through.
    - `contracts/`, `contracts/<reference>/cancel/`, `contracts/<reference>/withdraw/`, `withdrawal/` with its sub-routes and `portal/` go.
- Existing capabilities: `billing/central_payments.py` (`CentralPaymentClient`, billing identity transport, `create_checkout`), `billing/effective.py` (`resolve_effective_billing`), token grants and debits in `billing/services.py`, trial debit precedence in `billing/services.py:95`.

## Scope + non-goals
- In scope:
  - the central path in `billing/`: purchase sync command and service, checkout start for the three paid kinds, cancel and resume, trial activation and its once-per-account record, refund handling, and grant idempotency per purchase and period start;
  - removal in place of the central delivery and withdrawal machinery. No app has the central path configured (only maana's local test settings name it), so these go now:
    - pull and acknowledge loop, sequences, gap queue and rejection;
    - central withdrawal and resubmission, central declaration withdrawal;
    - central object checkout.
- Purchase contract (identical in BCO-BILL-6):
  - **List.** `GET /v1/purchases/` returns `{purchases: [...]}`, every purchase of the authenticated app and environment.
  - **Purchase fields:** `id`, `account_ref`, `product_id`, `kind` (`personal_monthly` | `team_monthly` | `token_package`), `status` (`pending` | `active` | `cancel_scheduled` | `ended` | `refunded`), `period_start`, `period_end`, `tokens_per_period` and `updated_at`.
  - **Polling.** Each sync run fetches the whole list. Re-applying a state changes nothing.
  - **Cancel and resume.** `POST /v1/purchases/<id>/cancel` and `/resume` return the new purchase state. A refused request returns `409` with a code.
  - **Checkout.** `POST /v1/checkouts` stays, with `product_id`, `account_ref` and `currency` (`chf`, `usd` or `eur`, the currency the user chose; operator decision 2026-12-21). It answers `409 already_subscribed` for a second subscription of the same account.
  - Catalogue entry fields: `{id, kind, name, prices: {chf, usd, eur}, tokens, features (personal_monthly, team_monthly, trial), duration_days (trial), max_members (team_monthly)}`.
- Explicit non-goals / do-not-touch:
  - `team_monthly` handling, team pool and invitations (DCM-BILL-29); here `team_monthly` purchases are stored but grant nothing;
  - the legacy direct-Stripe path (`stripe_service.py`, webhook, reconcile, schedules, `billing.yaml`), annual plans, installments, team packages, object subscriptions, operator free access, legacy declarations and withdrawal. These stay untouched here; DCM-BILL-30 removes them before the joint major is released;
  - every UI (UCM WO with prototype);
  - refunds themselves, which Stripe/Link decides; the app only reacts to `refunded`;
  - carried rows e944534b and 43ff4085 (legacy path, major).
- Carried: 8eacee8b (DCM-BILL-19), 69aac76b (DCM-BILL-19), 20209a3c (DCM-BILL-19), a74d5f8a (DCM-BILL-19), ed5af3f1 (DCM-BILL-19), 3ad6494f (DCM-BILL-19), b649ba0e (DCM-BILL-19), 766b588f (DCM-BILL-19), 80d9b45f (DCM-SEC-11), 14426464 (DCM-SEC-11), 43238470 (DCM-SEC-11), 88f1ca28 (DCM-SEC-11), b689fc63 (DCM-SEC-11)

## Tier · precondition / gate
- Tier: 3 (money/billing, public core behaviour, released in the joint major).
- Rollback stance: forward-only (recover with compatible code); decided by the operator 2026-12-21.
- Effort: 7/10.
- Precondition: DCM-BILL-27 has landed on `main` (the configuration state carries the catalogue). BCO-BILL-6 is needed on staging only for the staging check.

## Risks
- **Tokens granted twice or never.** A period or refund applied twice must not change the result. Idempotency per purchase and period start is the guard.
- **Paying twice.** A second subscription would charge the same person twice; the app and BCO both refuse it.
- **Trial abuse.** A second account gets a second trial. The operator accepts this risk.

## Required evidence
- Purchase sync: the whole list is fetched each run; `active` grants once per period; a re-poll does not grant again; the next `period_start` grants again; `token_package` grants once; `refunded` removes the remaining tokens of that purchase and ends access; `cancel_scheduled` keeps access until `period_end`; `ended` ends access. Tested with a fake transport.
- Cancel and resume reach the transport, store the returned state, and pass a `409` code through.
- Credential: the payment client sends the enrollment credential on checkout, purchase list, cancel and resume; a set `BCO_PAYMENTS_TOKEN` is named by the removed-settings check.
- A second `personal_monthly` checkout answers `409 already_subscribed` and makes no BCO call; a token package checkout beside an active subscription is accepted.
- Expiry: subscription tokens of a period and trial tokens are gone after their end, package tokens stay, and a debit takes the earliest-expiring tokens first.
- App API: `me/` returns the fields above for a user with a purchase, a trial and none; cancel and resume on another user's purchase answer 404; `checkout/` without a valid `currency` answers 400; the removed routes answer 404.
- Features: an active purchase or trial gives exactly its entry's declared keys, an undeclared key is ignored, and every sync run sends the declaration, also when it is unchanged.
- Trial: activation grants tokens and its entry's features for `duration_days`; a second activation on the same account is refused, also after expiry; no BCO call happens.
- The catalogue ignores unknown kinds.
- The removed central modules leave no import left in the core (import test or check); the legacy path suite stays green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Central client: `src/django_core_micha/billing/config.py:137` (`central_payment_settings`), `src/django_core_micha/ai_policy/transport.py:53` (enrollment credential), `src/django_core_micha/billing/central_payments.py:98` (checkout), `:110` (cancel), `:113` (withdraw), `:116` (pull), `:119` (acknowledge), refusal codes `:17`, `:79`
- Delivery machinery replaced: `src/django_core_micha/billing/central_sync.py:12`, `:39`, `src/django_core_micha/billing/payment_delivery.py:281`, `:287`, `:340`, `:376`, `src/django_core_micha/billing/payment_delivery_refunds.py`
- Central withdrawal and object checkout replaced: `src/django_core_micha/billing/central_withdrawal.py:29`, `:40`, `:72`, `:87`, `:115`, `src/django_core_micha/billing/central_object_checkout.py:17`, `src/django_core_micha/billing/central_object_delivery.py`
- Views: `src/django_core_micha/billing/views.py:76` (trial grant), `:564` (contract_cancel), `:603` (contract_withdraw); routes `src/django_core_micha/billing/urls.py:5`-`:7`
- Entitlement and plan features: `src/django_core_micha/billing/effective.py:121`, catalogue handling `src/django_core_micha/billing/offer_catalogue.py`
- Token grants and debit order: `src/django_core_micha/billing/services.py:95`
- Configuration state from DCM-BILL-27 (the stored `catalogue` field).
- Environment: PostgreSQL in CI; BCO is reached only through the transport (fake in tests); no Stripe call from the core on this path.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-28 --repo django-core-micha`. Check the precondition (DCM-BILL-27 on `main`) first.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-BILL-28 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. No version bump, unless this is the last WO of the joint major on dcm `main`: then bump the major to the version the operator approved, as recorded under `## Gate record`.

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

## Completion
