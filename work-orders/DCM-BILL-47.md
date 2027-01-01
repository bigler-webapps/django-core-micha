# DCM-BILL-47 — Online payment, shipping and VAT for shop orders

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app with its own orders lets customers pay them online through BCO, without knowing Stripe, and calculates shipping and VAT by the same rules as every other shop.
- Today: the core only knows subscriptions and token packages. Each shop calculates shipping itself, and none can take an online payment.
- Expected outcome, with a minor version:
  - **BILL47-01 Opt-in.** A module of its own, which an app switches on. It works without the subscription module being installed. Apps that do not switch it on notice nothing.
  - **BILL47-02 Start a payment.** The app hands over the key of its order, the amount, the order number and the language, and receives the reference and the address of the payment page. The reference cannot be guessed. The name of the return destination is a setting with the default `shop`. The limits of BCO are checked before anything is stored or sent: an order number of 1 to 40 characters and CHF 0.50 to 10'000.00, otherwise a refusal with a code of its own; a language other than `de`, `en` or `fr` is sent as `en`. A second start for the same order with the same amount returns the same payment; with another amount it is refused, because the amount of an order never changes. One order has one payment: after `expired` or `cancelled` the customer places a new order. When BCO refuses or gives no answer, the app gets a refusal with a code and the payment is `expired` at once (BILL47-05), so that the app's reaction ends the order; the customer orders anew. A second start while the first is still running waits for its result; one after an interruption opens the same payment.
  - **BILL47-03 Public state.** A customer without an account reads the state of a payment by its reference: `open`, `processing`, `paid`, `expired` or `cancelled`, with the address of the payment page while it is open and the time until which it is open. The answer holds nothing else about the order or the person. It comes from the stored state. BCO is asked first only when the payment is `open` or `processing` and was last asked more than ten seconds ago, counted per payment and not per visitor, so that many questions never become as many questions to BCO and Stripe. Taking back always asks BCO. When BCO cannot be reached, the last known state is returned. Paying again means opening this address. Reading and taking back are limited per visitor.
  - **BILL47-04 The app hears it once.** The app names an object with its reactions to: paid, ended without payment, refunded amount changed, disputed. The state BCO reported is stored first and is visible to the customer at once. The reaction runs after that in a transaction of its own, together with the note that it ran, so that it takes effect exactly once, also when the return page and the regular run arrive together. A failing reaction changes nothing and is tried again in every run; at its first failure the app is told once through a reaction of its own, so that it can inform its staff. The app can ask which payments are paid but not processed. A payment that BCO reports as paid and the app does not know, as after a restore of its database, is stored without an order and told once in the same way, with order number, amount and time; outside production it is only logged, because staging loses its orders every night.
  - **BILL47-05 Paid means paid.** An order counts as paid only when BCO reports `paid` with exactly the expected amount. Another amount leaves the order unpaid and writes an error for the operator. A payment ends without money only when BCO says so, never because of the app's own clock. One exception: a payment whose address the app never received cannot be paid by anyone. It is `expired` at once when the opening was refused or got no answer, and after ten minutes when the start was interrupted. A payment that had an address never ends because BCO does not know it. Money reported for a payment that has ended is not processed; the app is told once.
  - **BILL47-06 Change the order.** A customer can take back an unpaid order in order to change it. It is `cancelled` only when BCO answers `expired`. With `paid` or `processing` the order stays and the answer names this state; when BCO cannot be reached, nothing changes and the refusal says so.
  - **BILL47-07 Regular run.** One management command, meant for every five minutes, brings `open` and `processing` payments, refunds and disputes up to date. Refunds and disputes come from BCO's list of changes; the time read so far advances only after the changes are stored. A closed browser therefore loses no order. One failing payment does not stop the others.
  - **BILL47-08 Availability.** The app can ask whether online payment is available, not set up, or currently unavailable. The answer is kept for a short time and never delays a page by more than a few seconds.
  - **BILL47-09 Shipping.** A pure function returns the price of shipping for articles with quantity, weight and size and for tariff steps with a maximum weight, a maximum size and a price. The cheapest matching step counts. A step matches when the total weight fits, every article fits in one of its orientations, and the summed volume fits. A step without a size has no size limit, an article without a size is not checked against the size. No matching step, or an article without a weight, means that shipping is not possible, with the reason. A free-shipping threshold is optional.
  - **BILL47-10 VAT.** A pure function returns the VAT included in a total for a rate, rounded to Rappen.
  - **BILL47-11 Tests without BCO.** The setting `DCM_SHOP_TEST_TRANSPORT`, refused by a system check and again when it is used unless `ENV_TYPE` is `local` or `test`, as the core does for its fake receipt reader, answers for BCO: available, opening with an address on the app's own host, and the states. A helper creates a payment with a given reference, order and state for fixtures.
- Existing capabilities: the client for BCO with its refusals, the connection settings, the scheduler, the public throttles, the privacy module.

## Scope + non-goals
- In scope: the outcomes above, a new document `docs/design/shop.md` with the concept and what an app has to do, `CHANGELOG.md`, the version, tests.
- Contract with BCO: BCO-BILL-16, section «Contract», below `/v1/shop-payments`.
- Contract for ucm and the apps: `GET shop/payments/<reference>/` and `POST shop/payments/<reference>/cancel/` below the routes of the core, present only when the module is switched on. Both answer `{reference, status, url, expires_at}`; `url` and `expires_at` are null unless `open`. Refusals: 404 `not_found`, 503 `payments_unavailable`, 429. Amounts are decimal text in CHF at the app's side, in Rappen towards BCO.
- Decided:
  - Orders, articles, prices, tariffs and the VAT switch stay in the apps. There is no common order table.
  - The module stores the reference, the key of the order, environment, amount, language, state, address of the payment page, refunded amount, dispute, times and the notes on the reactions, and no data of the customer.
  - Default limits per visitor: 60 readings and 10 cancellations per minute. They hold also when an app's own rates lack the scope, and an app can change them.
  - CHF only. Refunds are started by the shop in Stripe.
  - Rows of another environment, which the nightly restore brings to staging, are neither sent to BCO nor reported to the app.
  - Settings and credential are those of the existing connection to BCO.
- Carried: none
- Non-goals: subscriptions, token packages and their tables; e-mails; PDF; user interface (UCM-BILL-27); adoption in the apps (WSG-SHOP-15, GUS-PRT-44). Left out on purpose: 20209a3c, ed5af3f1, 20288156 and bf12cf58, which concern the subscription path.

## Tier · precondition / gate
- Tier: 3 (money, public endpoints). Effort: 6/10.
- Precondition: the contract of BCO-BILL-16 is approved. It can be built and released before BCO is deployed; the tests use a double.
- Rollback: free until an app adopts the module.

## Risks
- **An order that is paid but not processed.** The state is stored before the reaction, and the reaction is repeated until it succeeds.
- **An order that is processed twice.** The return page, the regular run and a second browser tab can arrive at the same moment.
- **A payment that is ended although the customer is paying.** Only the answer of BCO ends it.
- **A public endpoint that reveals orders.** The reference cannot be guessed, and an unknown one gets the same answer as a malformed one.

## Required evidence
- DCM-BILL-47-T1 `src/django_core_micha/shop/tests/test_shop_payments.py` (new): BILL47-02, -04, -05 and -06, with a double of BCO: limits of order number, amount and language, every answer and refusal of the contract, opening refused, without an answer and interrupted, two starts at once, unknown reference, money for an ended or unknown payment, failing reaction, first failure told once.
- DCM-BILL-47-T2 `src/django_core_micha/shop/tests/test_shop_endpoints.py` (new): BILL47-03, limits per visitor, no further data, unknown reference, many questions within ten seconds lead to one question to BCO.
- DCM-BILL-47-T3 `src/django_core_micha/shop/tests/test_shop_sync.py` (new): BILL47-07 and -08, foreign environment, list of changes after a failure, simultaneous runs on PostgreSQL.
- DCM-BILL-47-T4 `src/django_core_micha/shop/tests/test_shop_pricing.py` (new): BILL47-09 and -10 with limits, orientations, volume, missing values, threshold, rounding.
- DCM-BILL-47-T5 `src/django_core_micha/shop/tests/test_shop_setup.py` (new), `src/django_core_micha/billing/tests/test_central_transport.py`, `src/django_core_micha/billing/tests/test_billing_migrations.py`: BILL47-01 in a process of its own without the subscription module, BILL47-11 with every value of `ENV_TYPE`, system checks for the connection, migrations complete, the existing client unchanged.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Location of the module: `src/django_core_micha/shop/`, app label `dcm_shop`, tests in its `tests/`
- Client for BCO: `src/django_core_micha/billing/central_payments.py` (`CentralPaymentClient`, `CentralUnavailable`, `CentralRefused`, `set_transport`)
- Connection settings: `src/django_core_micha/billing/config.py:35` (`central_payment_settings`); app name: setting `DCM_BILLING_APP`
- Pattern for an object named by the app: `src/django_core_micha/billing/config.py` (`DCM_BILLING_PROJECTS`, `projects_setting_problem`)
- Pattern for system checks: `src/django_core_micha/billing/apps.py` (the check of the connection, E005, lives only there); for a setting that is allowed in local and test environments only: `src/django_core_micha/receipts/apps.py:21`, `src/django_core_micha/receipts/fake.py:7`
- Pattern for limits with a built-in rate: `src/django_core_micha/auth/throttles.py:45` (`DeviceActionThrottle`)
- Pattern for an installation without a module: `tests/settings_ai_policy_only.py`, `tests/test_ai_policy_only_install.py`
- Pattern for repeated runs and reconciliation: `src/django_core_micha/billing/purchase_checkout.py`, `src/django_core_micha/billing/purchase_sync.py`, `src/django_core_micha/billing/management/commands/billing_sync_purchases.py`
- Doubles: `src/django_core_micha/billing/tests/central_fakes.py`
- Routes of the core: `src/django_core_micha/api_urls.py`
- Scheduler and its rules for commands: `src/django_core_micha/scheduler/`
- Test settings and collection: `tests/settings.py`, `pyproject.toml` (`testpaths`, packages, version)
- Documents: `docs/design/shop.md` (new), `docs/design/billing.md` (section on the connection to BCO), `CHANGELOG.md`; the repository has no `README.md`
- Environment: PostgreSQL; locks and unique constraints are available

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-47 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently.

WO review: claude-code/sonnet (native; Codex switched off, Opus refused by the hook WS-GOV-243) · 10 raised · 10 accepted

Review of the concept of the whole package (`bigler-consult/work-orders/BCO-BILL-16-concept.md`): native reviewer/sonnet · 12 raised · 12 accepted, worked into the five orders on 2027-01-01.

Second review brought by the operator on 2027-01-01: 8 points for both orders, 6 on their content, all worked in.

## Verification

`tests.py --wo DCM-BILL-47 --select` once after the last fix. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`. Release as a minor version by the normal flow of the core; the publish run executes the full suite. No step in a consumer.

## Gate record

Gate #1 approved by the operator 2027-01-01 (message in the Expertenchat: «möchtest du nicht dcm auch starten?», in answer to the offer to start this order together with the release of version 5.20.0).

## Completion

Built as `django_core_micha.shop` (app label `dcm_shop`, migration `0001_initial`) for version 5.20.0; described in `docs/design/shop.md`. The BCO contract excerpt of BCO-BILL-16 was part of the implementer brief.

Points of behaviour Part A does not spell out:
- A paid amount that differs from the order leaves the payment `processing`, so no payment page is offered again; one error is logged.
- An app provides seven reactions: `paid`, `ended`, `refunded`, `disputed`, `failed`, `unknown_paid`, `late_money`.
- Taking back a payment that has already ended answers the stored state without asking BCO; every other taking back asks BCO.
- A second start of an order whose payment has ended returns it without an address, also after a refused opening.
- `shop.testing.create_test_payment` works in `local` and `test` only, like the test transport.

Carried: one defect in `work-orders/carried.md` (two overlapping runs can apply an older list entry after a newer one).


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-47-T1 | T | pass | 2027-01-01 15:01 | .claude/scratch/acceptance-DCM-BILL-47 @f05b423+6f14d7cf; scope backend, 44 tests, batched x5; shared batch wall 81.22s; reported test time 78.25s; files/classes: src.django_core_micha.billing.tests.test_billing_migrations 31.27s, src.django_core_micha.billing.tests.test_central_transport 22.74s, src.django_core_micha.shop.tests.test_shop_endpoints 1.63s, src.django_core_micha.shop.tests.test_shop_payments 13.50s, src.django_core_micha.shop.tests.test_shop_pricing 0.02s, src.django_core_micha.shop.tests.test_shop_setup 7.50s, src.django_core_micha.shop.tests.test_shop_sync 1.58s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-47-T2 | T | pass | 2027-01-01 15:01 | .claude/scratch/acceptance-DCM-BILL-47 @f05b423+6f14d7cf; scope backend, 12 tests, batched x5; shared batch wall 81.22s; reported test time 78.25s; files/classes: src.django_core_micha.billing.tests.test_billing_migrations 31.27s, src.django_core_micha.billing.tests.test_central_transport 22.74s, src.django_core_micha.shop.tests.test_shop_endpoints 1.63s, src.django_core_micha.shop.tests.test_shop_payments 13.50s, src.django_core_micha.shop.tests.test_shop_pricing 0.02s, src.django_core_micha.shop.tests.test_shop_setup 7.50s, src.django_core_micha.shop.tests.test_shop_sync 1.58s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-47-T3 | T | pass | 2027-01-01 15:01 | .claude/scratch/acceptance-DCM-BILL-47 @f05b423+6f14d7cf; scope backend, 15 tests, batched x5; shared batch wall 81.22s; reported test time 78.25s; files/classes: src.django_core_micha.billing.tests.test_billing_migrations 31.27s, src.django_core_micha.billing.tests.test_central_transport 22.74s, src.django_core_micha.shop.tests.test_shop_endpoints 1.63s, src.django_core_micha.shop.tests.test_shop_payments 13.50s, src.django_core_micha.shop.tests.test_shop_pricing 0.02s, src.django_core_micha.shop.tests.test_shop_setup 7.50s, src.django_core_micha.shop.tests.test_shop_sync 1.58s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-47-T4 | T | pass | 2027-01-01 15:01 | .claude/scratch/acceptance-DCM-BILL-47 @f05b423+6f14d7cf; scope backend, 13 tests, batched x5; shared batch wall 81.22s; reported test time 78.25s; files/classes: src.django_core_micha.billing.tests.test_billing_migrations 31.27s, src.django_core_micha.billing.tests.test_central_transport 22.74s, src.django_core_micha.shop.tests.test_shop_endpoints 1.63s, src.django_core_micha.shop.tests.test_shop_payments 13.50s, src.django_core_micha.shop.tests.test_shop_pricing 0.02s, src.django_core_micha.shop.tests.test_shop_setup 7.50s, src.django_core_micha.shop.tests.test_shop_sync 1.58s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-47-T5 | T | pass | 2027-01-01 15:01 | .claude/scratch/acceptance-DCM-BILL-47 @f05b423+6f14d7cf; scope backend, 35 tests, batched x5; shared batch wall 81.22s; reported test time 78.25s; files/classes: src.django_core_micha.billing.tests.test_billing_migrations 31.27s, src.django_core_micha.billing.tests.test_central_transport 22.74s, src.django_core_micha.shop.tests.test_shop_endpoints 1.63s, src.django_core_micha.shop.tests.test_shop_payments 13.50s, src.django_core_micha.shop.tests.test_shop_pricing 0.02s, src.django_core_micha.shop.tests.test_shop_setup 7.50s, src.django_core_micha.shop.tests.test_shop_sync 1.58s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 122 green 122 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-47/backend.json)
- Acceptance: 5 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-47.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 20 raised · 11 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-47-r1/collected.json, .claude/scratch/review-DCM-BILL-47-r1-patch-delta/collected.json)
- Findings not accepted: 62199c81 none-for-rejected already_handled; 7541604e none-for-rejected by_design; c0cd50d6 none-for-rejected other; f1b025cb none-for-rejected other; 21573923 none-for-rejected already_handled; f4db63bd none-for-rejected by_design; 606e5ac4 none-for-rejected by_design; 222dd084 none-for-rejected by_design; 6d714964 none-for-rejected other Reasons: a non-object list answer is already refused by the client; a throttle rate set to None keeping the built-in limit follows the other built-in limits of the core; six short transactions per due row and the scan for due reactions are no issue at shop volume; the address of the payment page comes from BCO over the authenticated connection, as in the existing checkout; taking back asks BCO every time and holds the row lock on purpose (Part A); the environment check is the rule of `dcm_billing.E005`; the method and body of the shop requests are checked by the double; `expires_at` written from an older answer on a `processing` row is never shown.
- Carried: opened d8497862; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high
- Part B: accurate
- Lessons learned: the Claude writer has no shell, so a hand-written migration and new tests are first run by the Orchestrator; a review patch for `--delta --diff-file` must lie inside `.claude/scratch/`.
<!-- closeout:end -->