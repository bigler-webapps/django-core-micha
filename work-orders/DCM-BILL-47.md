# DCM-BILL-47 — Online payment, shipping and VAT for shop orders

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app with its own orders lets customers pay them online through BCO, without knowing Stripe, and calculates shipping and VAT by the same rules as every other shop.
- Today: the core only knows subscriptions and token packages. Each shop calculates shipping itself, and none can take an online payment.
- Expected outcome, with a minor version:
  - **BILL47-01 Opt-in.** A module of its own, which an app switches on. It works without the subscription module being installed. Apps that do not switch it on notice nothing.
  - **BILL47-02 Start a payment.** The app hands over its order, the amount and the order number and receives the address of the payment page. Each payment has a reference that cannot be guessed. A second start for the same unpaid order returns the open payment instead of a new one. When the amount of the order changed, the old payment is ended first.
  - **BILL47-03 Public state.** A customer without an account reads the state of a payment by its reference: `open`, `processing`, `paid`, `expired` or `cancelled`, with the address of the payment page while it is open and the time until which it is open. The answer holds nothing else about the order or the person. When BCO cannot be reached, the last known state is returned. Reading, paying again and cancelling are limited per visitor.
  - **BILL47-04 The app hears it once.** The app names an object with its reactions to: paid, ended without payment, refunded amount changed, disputed. Each reaction runs in the same transaction as the change of state and takes effect exactly once, also when the return page and the regular run arrive together. A failing reaction changes nothing and is tried again in the next run.
  - **BILL47-05 Paid means paid.** An order counts as paid only when BCO reports `paid` with exactly the expected amount. Another amount leaves the order unpaid and writes an error for the operator. A payment ends without money only when BCO says so, never because of the app's own clock.
  - **BILL47-06 Change the order.** A customer can take back an unpaid order in order to change it. The open payment is ended first; when it was paid in the meantime the order counts as paid.
  - **BILL47-07 Regular run.** One management command, meant for every five minutes, brings open payments and refunds up to date. A closed browser therefore loses no order. One failing payment does not stop the others.
  - **BILL47-08 Availability.** The app can ask whether online payment is available, not set up, or currently unavailable. The answer is kept for a short time and never delays a page by more than a few seconds.
  - **BILL47-09 Shipping.** A pure function returns the price of shipping for articles with quantity, weight and size and for tariff steps with a maximum weight, a maximum size and a price. The cheapest matching step counts. A step matches when the total weight fits, every article fits in one of its orientations, and the summed volume fits. A step without a size has no size limit, an article without a size is not checked against the size. No matching step, or an article without a weight, means that shipping is not possible, with the reason. A free-shipping threshold is optional.
  - **BILL47-10 VAT.** A pure function returns the VAT included in a total for a rate, rounded to Rappen.
- Existing capabilities: the client for BCO with its refusals, the connection settings, the scheduler, the public throttles, the privacy module.

## Scope + non-goals
- In scope: the outcomes above, a design document, `README.md`, `CHANGELOG.md`, the version, tests, a transport for test settings of the apps with which their isolated acceptance stack answers without BCO.
- Contract with BCO: BCO-BILL-16, section «Contract», below `/v1/shop-payments`.
- Contract for ucm and the apps: state as in BILL47-03; amounts as decimal text in CHF at the app's side, in Rappen towards BCO.
- Decided:
  - Orders, articles, prices, tariffs and the VAT switch stay in the apps. There is no common order table.
  - The module stores the reference, the key of the order, amount, state and times, and no data of the customer.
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
- **An order that is paid but not processed.** The reaction runs in the same transaction and is repeated until it succeeds.
- **An order that is processed twice.** The return page, the regular run and a second browser tab can arrive at the same moment.
- **A payment that is ended although the customer is paying.** Only the answer of BCO ends it.
- **A public endpoint that reveals orders.** The reference cannot be guessed, and an unknown one gets the same answer as a malformed one.

## Required evidence
- DCM-BILL-47-T1 `src/django_core_micha/shop/tests/test_shop_payments.py` (new): BILL47-02, -04, -05 and -06, with a double of BCO.
- DCM-BILL-47-T2 `src/django_core_micha/shop/tests/test_shop_endpoints.py` (new): BILL47-03, limits per visitor, no further data, unknown reference.
- DCM-BILL-47-T3 `src/django_core_micha/shop/tests/test_shop_sync.py` (new): BILL47-07 and -08, foreign environment, failing reaction, simultaneous runs on PostgreSQL.
- DCM-BILL-47-T4 `src/django_core_micha/shop/tests/test_shop_pricing.py` (new): BILL47-09 and -10 with limits, orientations, volume, missing values, threshold, rounding.
- DCM-BILL-47-T5 `src/django_core_micha/shop/tests/test_shop_setup.py` (new), `src/django_core_micha/billing/tests/test_central_transport.py`, `src/django_core_micha/billing/tests/test_billing_migrations.py`: BILL47-01, system checks, migrations complete, the existing client unchanged.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Location of the module: `src/django_core_micha/shop/`, app label `dcm_shop`, tests in its `tests/`
- Client for BCO: `src/django_core_micha/billing/central_payments.py` (`CentralPaymentClient`, `CentralUnavailable`, `CentralRefused`, `set_transport`)
- Connection settings: `src/django_core_micha/billing/config.py:35` (`central_payment_settings`); app name: setting `DCM_BILLING_APP`
- Pattern for an object named by the app: `src/django_core_micha/billing/config.py` (`DCM_BILLING_PROJECTS`, `projects_setting_problem`)
- Pattern for system checks: `src/django_core_micha/billing/apps.py`
- Pattern for repeated runs and reconciliation: `src/django_core_micha/billing/purchase_checkout.py`, `src/django_core_micha/billing/purchase_sync.py`, `src/django_core_micha/billing/management/commands/billing_sync_purchases.py`
- Doubles: `src/django_core_micha/billing/tests/central_fakes.py`
- Routes of the core: `src/django_core_micha/api_urls.py`
- Scheduler and its rules for commands: `src/django_core_micha/scheduler/`
- Test settings and collection: `tests/settings.py`, `pyproject.toml` (`testpaths`, packages, version)
- Documents: `docs/design/billing.md` (section on the connection to BCO), `README.md`, `CHANGELOG.md`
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

WO review: <pending>

## Verification

`tests.py --wo DCM-BILL-47 --select` once after the last fix. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`. Release as a minor version by the normal flow of the core; the publish run executes the full suite. No step in a consumer.

## Gate record

## Completion
