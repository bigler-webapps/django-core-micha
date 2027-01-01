# Shop payments, shipping and VAT

`django_core_micha.shop` lets an app with its own orders have them paid online through BCO, without knowing Stripe, and calculates shipping and VAT by the same rules as every other shop. It is opt-in and does not need `django_core_micha.billing` to be installed. Orders, articles, prices, tariffs and the VAT switch stay in the app; the core has no order table.

## Concept

- One order has one payment. The amount of an order never changes. After `expired` or `cancelled` the customer places a new order.
- The shop is the seller and bears the fees. CHF only. Refunds are started by the shop in its own Stripe account.
- Stored per payment: reference, key and number of the order, environment, amount (Rappen), language, state, address of the payment page, refunded amount, dispute, times and the notes on the reactions. No data of the customer.
- States: `open`, `processing` (the customer finished the page, the money is not confirmed), `paid`, `expired`, `cancelled`.
- An order counts as paid only when BCO reports `paid` with exactly the expected amount. With another amount the payment stays `processing` and an error is logged for the operator.
- A payment ends without money only when BCO says so, never because of the app's clock. The exception is a payment whose address the app never received: it is `expired` at once when the opening was refused or got no answer, and after ten minutes when the start was interrupted.
- Paid stays paid and ended stays ended. Money reported for an ended payment is not processed.
- Rows of another environment (a restore brings them to staging) are neither sent to BCO nor reported to the app. The state endpoint still shows their stored state.

## What an app has to do

1. Add `django_core_micha.shop` to `INSTALLED_APPS` and run `migrate`. The routes appear below the routes of the core (`django_core_micha.api_urls`).
2. Configure the connection to BCO (`BCO_PAYMENTS_URL`, `BCO_PAYMENTS_ENVIRONMENT`, `DCM_AI_POLICY_ENROLLMENT_CREDENTIAL`, `DCM_BILLING_APP`), see `billing.md`.
3. Name the reactions in `DCM_SHOP_REACTIONS`.
4. Add `shop_sync_payments@5m` to `SCHEDULED_COMMANDS`.
5. Register the return destination `shop` in the checkout settings of BCO; BCO adds `?payment=<reference>` to it. The page there reads the state by that reference.

| Setting | Purpose |
| --- | --- |
| `DCM_SHOP_REACTIONS` | Object, or dotted path to an object (not a class), with the reactions below. |
| `DCM_SHOP_RETURN_CONTEXT` | Name of the return destination at BCO, default `shop`. |
| `DCM_SHOP_TEST_TRANSPORT` | `True`: a double answers for BCO. Local and test environments only. |

System checks: `dcm_shop.E001` (test transport outside `ENV_TYPE` `local`/`test`), `E002` (unusable reactions), `E003` (connection incomplete outside `local`/`test`).

### Start a payment

```python
from django_core_micha.shop.payments import ShopPaymentError, start_payment

started = start_payment(order.pk, str(order.total), order.number, language)
# started.reference, started.status, started.url (None unless open)
```

Call it **after the order is committed and outside a transaction** (with `ATOMIC_REQUESTS`, mark the view `non_atomic_requests`). A second call for the same order waits for a running one and returns the same payment, also after it ended (`status` `expired` or `cancelled`, `url` None); only the call during which BCO refuses or does not answer raises. The order key is a string or integer of up to 64 characters, the order number 1 to 40 characters, the amount decimal text or `Decimal` from CHF 0.50 to 10'000.00. A language other than `de`, `en`, `fr` is sent as `en`.

`ShopPaymentError` has `code` and `status`:

| Code | Meaning |
| --- | --- |
| `invalid_amount`, `invalid_order_number`, `invalid_order_key` | Nothing was stored or sent. |
| `amount_changed` | The order already has a payment with another amount. |
| `shop_not_connected`, `payments_refused`, `idempotency_key_reused` | BCO refused; the payment is `expired`. |
| `payments_unavailable` | BCO gave no usable answer; the payment is `expired`. |
After a refusal of BCO the `ended` reaction runs before the error is raised.

### Reactions

Each method receives the `ShopPayment` (`order_key`, `order_number`, `amount_chf`, `refunded_amount_chf`, `disputed`, `paid_at`). All are required.

| Method | When |
| --- | --- |
| `paid(payment)` | The order is paid. |
| `ended(payment)` | The payment ended without money (`expired` or `cancelled`). |
| `refunded(payment)` | The refunded amount of a processed payment changed. |
| `disputed(payment)` | A processed payment is disputed. |
| `failed(payment, reaction)` | The first failure of the named reaction, once; inform the staff. |
| `unknown_paid(payment)` | Production only: BCO reports a paid payment the app does not know (restored database). `order_key` is `None`. |
| `late_money(payment)` | Money was reported for an ended payment; it is not processed. |

A reaction runs in a transaction together with the note that it ran, so its database writes take effect exactly once. A raising reaction changes nothing and is tried again in every run. Because of that, send mails and other outside effects with `transaction.on_commit`. The state is committed before the reaction runs and is visible to the customer at once.

`unprocessed_payments()` (in `shop.payments`) lists the payments that are paid and not yet processed.

### Availability

`shop.availability.availability()` returns `available`, `not_connected` (not set up) or `unavailable`. The answer is cached for 60 seconds; BCO is asked with a timeout of 3 seconds.

### Shipping and VAT

```python
from django_core_micha.shop.pricing import Article, Step, included_vat, shipping_price

result = shipping_price(
    [Article(quantity=2, weight=300, size=(200, 150, 20))],
    [Step(max_weight=1000, price="7.00", max_size=(353, 250, 50))],
    goods_total="80.00", free_from="100.00")
# result.possible, result.price, result.reason ("missing_weight" or "no_matching_step")
included_vat("108.10", "8.1")  # Decimal("8.10")
```

Weights and sizes use any unit, the same for articles and steps. The cheapest matching step counts. A step matches when the total weight fits, every article fits in one of its orientations (edges compared in sorted order) and the summed volume fits. A step without a size has no size limit; an article without a size is not checked against the size. The free threshold is reached when `goods_total >= free_from` and does not make impossible shipping possible.

### Tests without BCO

With `DCM_SHOP_TEST_TRANSPORT = True` the availability is `available`, a start returns an address on the app's own host (`PUBLIC_ORIGIN` + `/shop-test-payment?payment=<reference>`), and every state is answered from the stored payment. `shop.testing.create_test_payment(reference, order_key, state, amount=..., order_number=..., language=...)` creates a payment for fixtures; its reactions run with the next `shop_sync_payments`. Both raise `ImproperlyConfigured` outside `local` and `test`.

## API contract

Both endpoints are public (no sign-in); knowing the reference is the permission. No request fields. Answers carry `Cache-Control: no-store`.

| Endpoint | Limit per visitor (throttle scope) |
| --- | --- |
| `GET shop/payments/<reference>/` | 60/min (`shop_payment_read`) |
| `POST shop/payments/<reference>/cancel/` | 10/min (`shop_payment_cancel`) |

Response `200`: `{"reference": str, "status": "open"|"processing"|"paid"|"expired"|"cancelled", "url": str|null, "expires_at": ISO|null}`; `url` and `expires_at` are null unless `open` (`url` is also null while a start is unfinished). Paying again means opening `url`.

Refusals: `404 {"code": "not_found"}` (unknown or malformed alike), `503 {"code": "payments_unavailable"}` (taking back only: BCO could not answer; nothing changed), `429`. An app changes a limit through `DEFAULT_THROTTLE_RATES`.

Reading asks BCO only for an `open` or `processing` payment that was not asked about for more than ten seconds, counted per payment; when BCO cannot be reached the stored state is answered. Taking back asks BCO for every payment that has not ended; it is `cancelled` only when BCO answers `expired`, and answers `paid` or `processing` otherwise.

## Regular run

`shop_sync_payments` expires interrupted starts, reads the state of pending payments, reads BCO's list of changes (refunds, disputes, money for ended or unknown payments) from ten minutes before the latest time stored, and runs every reaction still due. The time read advances only past stored entries. One failing payment does not stop the others. The command fails when an entry or a reaction failed or BCO refused; an unreachable BCO is left to the next run. Simultaneous runs and the return page are safe: rows are locked. The reactions and the expiry of interrupted starts skip a held row; applying a state waits for the lock.
