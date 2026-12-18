# Shared billing contract

`django_core_micha.billing` is opt-in. An application installs the app and mounts `billing.urls` at its chosen API prefix; applications that do not install it receive no billing tables or routes. bigler-consult is the seller and uses one Stripe account with Managed Payments. Stripe Checkout and the Stripe customer portal are the only payment flows in this contract.

## Team project billing

Set `DCM_BILLING_TEAM_CONTEXT(request)` to an app callable. Resolve the authenticated project and current local membership server-side. Return `None` only for a personal context. For team work return a `billing.team_billing.TeamContext` with the app key, team UUID, authenticated member ID, active membership, package ID and local revision. Represent missing bindings with absent IDs and conflicting bindings with `ambiguous=True`. Never copy authorization, price, limits or membership from the browser. Without this integration legacy checkout remains available and creates no eligible project binding.

Checkout requires verified team authority. The central beneficiary is `{"type":"team","id":"<team UUID>"}`, separate from the payer. The accepted purchase reference, environment, price and contract identify the package. The delivery sequence versions paid terms independently of the local binding. Future renewals stay pending until due. Only a verified purchase funds a package. Neither a seat nor the return URL grants spending rights.

After checking local administration rights the package owner calls `confirm_binding(actor, context, ceilings={str(member.pk): 10})`. Supply the complete per-term map of whole tokens. Omission means no separate ceiling, zero blocks spending. Increase the app revision for replacements, limit edits or revocation. Replay identical snapshots after restore. Never invent a revision. The app owns the durable link and supplies its latest version on every request.

Use `reserve_team_cost(actor, context, **cost)` for team work with a stable team-wide operation reference and the same bounded cost arguments as personal metering. Retain the reservation ID. Trusted jobs reload that reservation and use `original_payer(row)` and `row.reference` for settlement, release or reversal even after a rebind. A denial stops the operation without a purchase or personal retry. Personal work continues to use the user's account.

In team context GET `me/` returns only `team_billing`. CHF amounts are exact decimal strings. A funded response includes app, team_uuid, package_id, revision, term_revision, ends_at, team_remaining_chf, member_limit_tokens and member_remaining_chf. The last two are null without a separate ceiling. Check available and reason before enabling use. Exhaustion returns team_exhausted or member_limit. Invalid contexts return only available=false and a reason. The executable response fixture is in `tests/test_team_billing.py::test_context_only_response_and_limits`.

Migration 0020 leaves historic packages unbound. Abort before use by leaving the integration disabled. After use suspend writes and correct with a higher verified revision, retaining the schema, operation references and financial history.

## Configuration

Settings are read with `getattr(settings, name, default)`. Configure `DCM_BILLING_APP` to the application key, `DCM_BILLING_FILE` to its UTF-8 `billing.yaml` (default: `BASE_DIR / "billing.yaml"`), `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `DCM_BILLING_SUCCESS_URL`, `DCM_BILLING_CANCEL_URL`, and `DCM_BILLING_PORTAL_RETURN_URL`; optionally `DCM_BILLING_CHECKOUT_CONTEXTS` for contextual checkout (DCM-AUTH-12, below) and `DCM_BILLING_AUTOMATIC_TAX` (default `False`, see "Stripe plan sync and payments"). The cost report accepts a bearer token whose lowercase SHA-256 digest is in `DCM_BILLING_REPORT_TOKEN_SHA256`. Secret values must not be logged or returned.

The legacy YAML has exactly `app`, `currency`, `plans`, and `token_rates`. `app` must match `DCM_BILLING_APP`; `currency` is `usd` or `chf` and applies to every legacy plan (Stripe converts at checkout through Adaptive Pricing; dcm never converts). Plan keys match `[a-z0-9_]{1,40}` and are unique. Subscription plans require `interval: month|year`; team packages require positive `term_months` and `seats`; token packages require positive `tokens`. All plans require a name, positive `amount_cents`, and Stripe `tax_code`. Subscription and team plans may set a positive `token_allowance` (omitted means zero). Token rates map names to positive integer tokens per unit. `billing_check` and the Django system check use the same loader and validation. Published catalogues use the separate opt-in below.

Example:

```yaml
app: maana
currency: usd
plans:
  - key: personal_monthly
    kind: subscription
    name: Personal monthly
    amount_cents: 1500
    interval: month
    token_allowance: 100000
    tax_code: txcd_10103001
  - key: team_6m_5
    kind: team_package
    name: Team, 5 seats, 6 months
    amount_cents: 60000
    term_months: 6
    seats: 5
    token_allowance: 600000
    tax_code: txcd_10103001
  - key: tokens_100k
    kind: token_package
    name: 100k tokens
    amount_cents: 1000
    tokens: 100000
    tax_code: txcd_10103001
token_rates:
  chat_1k_input_tokens: 10
  chat_1k_output_tokens: 40
```

Use Stripe test credentials in local and staging settings and live credentials only in production. Provision secrets through the consuming application's normal secret flow.

## Stripe plan sync and payments

Run `billing_sync_plans [--dry-run]`. Each plan has a Stripe Product with metadata `app` and `plan_key`, and a Price with lookup key `<app>:<plan_key>:v<version>`. The fingerprint covers amount, currency, interval, kind, and tax code. An unchanged fingerprint makes no Stripe call. A changed fingerprint creates a new Price version; old Prices are not updated or deleted, so existing subscriptions retain their Price. Dry run makes no Stripe calls.

`POST <prefix>/checkout/` requires a session-authenticated user and JSON `{"plan_key":"personal_monthly"}`; it returns `{"url":"https://..."}`. An optional `locale` accepts `de`, `en`, or `fr` and is forwarded to Stripe Checkout. An invalid explicit value, including `null`, returns HTTP 400 `{"detail":"invalid_locale"}` before customer creation or a Checkout Session call. Omitting `locale` omits Stripe's `locale` parameter, preserving Stripe's normal language selection. Subscription plans use Checkout `mode=subscription`; team and token packages use `mode=payment`. The session and, for subscriptions, subscription metadata include `app`, `plan_key`, and `user_id`. Checkout explicitly enables Stripe Managed Payments and requires billing address collection. It does not request Stripe automatic tax: Stripe lists `automatic_tax` as unavailable on a Checkout Session with Managed Payments, which computes, collects and remits the tax itself (DCM-BILL-7). `DCM_BILLING_AUTOMATIC_TAX = True` (a real boolean; any other value counts as off) adds `automatic_tax: {"enabled": true}` again; because Managed Payments stays always on in this contract, that is the combination Stripe lists as unavailable, so the option is only for a future mode without Managed Payments. Stripe's tax code is attached to the Product. Checkout uses the configured success and cancel URLs. The `managed_payments.enabled` parameter is present in the installed Stripe 16 `SessionCreateParams` definition.

A request with a `context` key is a contextual checkout instead (next section); a request without it, or with `context: null`, is handled exactly as described here, including its response shape and destinations.

`POST <prefix>/portal/` requires a session-authenticated user and returns `{"url":"https://..."}`. It returns 404 `{"detail":"no_customer"}` when the user has no Stripe customer. Cancellation, payment methods, and receipts are handled in Stripe's portal using `DCM_BILLING_PORTAL_RETURN_URL`.

Object purchases use a dedicated Stripe customer per checkout attempt. Applications can call `billing.object_portal.create_object_portal(user=..., subscription_id=..., return_url=...)` with a trusted return URL to obtain a portal URL for the authenticated payer, including after project membership ends. The helper rejects another user and purchases whose customer isolation cannot be established. Its portal permits payment method and invoice access; subscription changes and cancellation are disabled. The account portal retains its personal functions for isolated purchases. Legacy object records without an isolated customer fail closed and require a separate migration or operator resolution.


A failed object Checkout session creation keeps the reservation and isolated customer; even a rejection can reflect an idempotency mismatch with a concurrently created session. A verified event can bind the missing session. Within 23 hours the original buyer can retry with the same input and provider idempotency key to recover the session. Changed provider parameters can cause Stripe to reject the retry; the reservation remains blocked. After that window automatic retries stop because Stripe can prune idempotency keys; a verified event or operator reconciliation is needed.

## Webhook and reconciliation

`POST <prefix>/webhook/` is CSRF-exempt and has no session authentication. It requires `Stripe-Signature`, verifies the raw body with Stripe's default signature tolerance, and returns an empty 400 on invalid signatures or payloads. The event id is stored uniquely before processing. Duplicate ids return 200 without running side effects. Foreign-app events and unknown event types are stored as `ignored`. A processing error rolls back effects, stores only its exception class, and returns 500 so Stripe retries. Signature headers and payloads are never logged.

| Stripe event | Billing effect |
| --- | --- |
| `checkout.session.completed` (subscription) | Retrieve and upsert the subscription; grant its current term allowance idempotently. |
| `checkout.session.completed` (team package) | Create the prepaid package and team token grant once. |
| `checkout.session.completed` (token package) | Credit the purchased token amount once. |
| `customer.subscription.created` / `.updated` | Upsert status and period; active, trialing, and past-due periods grant access and allowance. |
| `customer.subscription.deleted` | Upsert status and end time (Stripe's `ended_at`, falling back to `canceled_at`). A cancellation scheduled for the period end keeps access until then; an immediate cancellation (portal "cancel now", withdrawal) ends access at once, because only active, trialing and past-due subscriptions grant access. |
| `invoice.paid` | Retrieve and upsert the subscription; grant the new period allowance once per period. |
| `invoice.payment_failed` | Mark the known subscription past due; access remains during its current period. |
| `checkout.session.async_payment_succeeded` | Same effect as a paid `checkout.session.completed`. |
| `checkout.session.async_payment_failed` / `checkout.session.expired` | Only a contextual checkout attempt changes status (next section); otherwise ignored. |

Every event is checked against `metadata.app`; invoice processing also looks at invoice line metadata or retrieves its subscription when necessary. `billing_reconcile [--since ISO_TIMESTAMP]` (default seven days ago) lists subscriptions and recent events, filters by app metadata client-side, and applies the same idempotent handlers. Reconciliation failures report an exception class, not provider data.

## Contextual checkout and attempt resolution (DCM-AUTH-12)

A contextual checkout lets an application send a person to Stripe Checkout from a specific flow (for example a first-use setup) and find that flow again when the person returns, without trusting the return itself. It is opt-in per request: nothing changes for a request without `context`.

**Configuration.** `DCM_BILLING_CHECKOUT_CONTEXTS` maps context keys (`[a-z0-9_]{1,40}`) to exactly `{"success_url": ..., "cancel_url": ...}`; both are absolute `http` or `https` URLs with a host and must not already carry a `checkout_attempt` query parameter. Absent or empty means no context is accepted. A malformed value is the system check error `dcm_billing.E002`, and at runtime no context is accepted. Destinations come only from this setting; the browser never supplies a return URL.

```python
DCM_BILLING_CHECKOUT_CONTEXTS = {
    "setup": {"success_url": "https://maana.example/setup/plan/done", "cancel_url": "https://maana.example/setup/plan"},
    "account": {"success_url": "https://maana.example/account/billing/done", "cancel_url": "https://maana.example/account/billing"},
}
```

**Migration.** `dcm_billing.0003_checkoutattempt` adds one table (`CheckoutAttempt`) and changes no existing billing table or row.

**Starting a checkout.** `POST <prefix>/checkout/` (session-authenticated, CSRF-protected) with

```json
{"plan_key": "personal_monthly", "context": "setup", "idempotency_key": "6f1c0e9a-3b6d-4f7e-9d7a-2a5b8c1d0e4f"}
```

`idempotency_key` is generated by the client for one deliberate checkout (a click on "pay"), matches `[A-Za-z0-9_-]{16,64}`, and is reused unchanged when the same request is retried after a network interruption. A new key is a new, explicit attempt. `locale` is optional; when present it accepts only `de`, `en`, or `fr`, and invalid explicit values return 400 `invalid_locale`. Omission leaves Stripe's normal language selection in place. The server creates an attempt bound to the signed-in person, `DCM_BILLING_APP`, the plan and the context, with an opaque server-generated `reference` (`[A-Za-z0-9_-]`, 16 to 64 characters, unguessable). The reference version encodes the selected locale while retaining the full random token; existing unversioned references represent omitted locale. It creates one Stripe Checkout Session for it with the context's destinations, each carrying the added query parameter `checkout_attempt=<reference>` (existing query parameters are kept), `client_reference_id` = reference, and metadata `checkout_attempt` and `checkout_context` next to the existing `app`, `plan_key` and `user_id`. Everything else (mode, Managed Payments, tax, address collection, plan metadata) is the same as for a checkout without context. The Stripe request uses the idempotency key `dcm-checkout:<app>:<reference>` and the price stored on the attempt, so a retry can never produce a second session (see Limits for a retry across a configuration change). Reusing the same key with a different locale returns 409 `idempotency_key_reused` before another Stripe call.

Response 200:

```json
{
  "url": "https://checkout.stripe.com/c/pay/cs_test_...",
  "attempt": {
    "reference": "Qm9sZC1yZWYtZXhhbXBsZS0xMjM0NTY",
    "context": "setup",
    "plan_key": "personal_monthly",
    "status": "open",
    "created_at": "2026-10-21T09:15:02.120000+00:00",
    "expires_at": "2026-10-22T09:15:03+00:00"
  }
}
```

Replaying the same `idempotency_key` with the same plan and context returns the same attempt and the same `url` without a second Stripe session; if an earlier call failed before the session was stored, the replay repeats the identical Stripe request. Errors write no attempt unless stated:

| Status | Body | When |
| --- | --- | --- |
| 401 | `{"detail": "authentication_required"}` | not signed in |
| 400 | `{"detail": "unknown_context"}` | `context` is not a configured key (also when none is configured) |
| 400 | `{"detail": "invalid_idempotency_key"}` | key missing or malformed |
| 400 | `{"detail": "unknown_plan"}` | plan not declared or not synced to Stripe |
| 409 | `{"detail": "idempotency_key_reused"}` | the key belongs to an attempt with another plan or context |
| 409 | `{"detail": "attempt_not_open", "attempt": {...}}` | the key's attempt is no longer open (paid, processing, failed or expired); start a new attempt with a new key |
| 502 | `{"detail": "checkout_unavailable"}` | Stripe failed; the attempt is kept without a session and a replay with the same key retries the identical Stripe request |

**Resolving a return.** `GET <prefix>/checkout/attempts/<reference>/` (session-authenticated, `no-store`) answers 200 with the same `{"url", "attempt"}` shape. It answers 404 `{"detail": "attempt_not_found"}` for an unknown or malformed reference, for another person's attempt and for another app's attempt alike, and 401 when not signed in. `url` is the Stripe Checkout URL while the attempt is `open` and its session has not expired, so the person can resume the same payment after a cancellation; otherwise `null`. The application reads `context` to return to the originating flow; the `checkout_attempt` parameter, the destination used and any other query parameter are never evidence of payment.

**Status.** Only verified Stripe events processed by the webhook or `billing_reconcile` change it, inside the same transaction as the existing grant logic; the browser return, the success destination or an added query parameter never do.

| `status` | Meaning | Changed by |
| --- | --- | --- |
| `open` | No verified completion yet. After a success return the webhook may still be in flight: keep resolving. After a cancellation nothing was paid; `url` resumes the same session. | creation |
| `processing` | Checkout completed, payment not yet settled (delayed payment method). No entitlement yet. | `checkout.session.completed` with `payment_status: unpaid` |
| `paid` | Payment verified; the plan's existing grant (subscription, team package or token credit) was applied in the same transaction. | `checkout.session.completed` with `paid` or `no_payment_required`, `checkout.session.async_payment_succeeded` |
| `failed` | The delayed payment failed. Retry with a new key. | `checkout.session.async_payment_failed` |
| `expired` | The Checkout Session expired unpaid. Retry with a new key. Also reported for an `open` attempt whose session `expires_at` has passed. | `checkout.session.expired` |

Transitions only move forward: `open` to any other status, `processing` to `paid` or `failed`; `paid`, `failed` and `expired` are final, so a late or repeated event never moves an attempt back. A completion event whose plan or person cannot be resolved is ignored as before and leaves the attempt unchanged, and an event whose `user_id`, `plan_key` (or `checkout_context`, when present) differs from the attempt's never changes it. Duplicate events, delayed events and reconciliation keep the existing idempotent grant behaviour: one grant per payment, whichever path runs first. An event finds its attempt by the session id; if the session id was not stored yet, by `metadata.checkout_attempt` together with matching `app` and `user_id`, which then stores it. Entitlement itself is still read from `GET <prefix>/me/` (`access`, `tokens`); an attempt never grants access on its own. The webhook endpoint of an application that uses contextual checkout must subscribe `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed` and `checkout.session.expired`.

**Limits.** A replay rebuilds the Stripe request from the stored price and the current configuration; if the context's destinations or the plan's metadata in `billing.yaml` changed between a failed call and its replay, Stripe refuses the changed request under the same idempotency key, the replay answers 502 `checkout_unavailable`, and no second session exists; the client then starts a new attempt with a new key. A new attempt does not close an older open one: two open attempts are two payable sessions until Stripe expires them, as with two checkouts without context today. A checkout without `context` creates no attempt and its retries are not idempotent.

## Access, seats, and tokens

An active, trialing, or past-due personal subscription grants access through its unexpired period. A seat grants access while its package is active. Non-revoked operator-granted free access grants access without an end date. When no access remains the state is `read_only` (`ends_at` is the latest ended subscription/package/seat/free-access event, or null if the person never had access). Operator decision 2026-10-16: nothing is deleted automatically; there is no deletion date, no deletion notice and no state `none`; the app keeps export and download available. A later deletion policy is a separate decision.

Team owners manage seats through `GET|POST|DELETE <prefix>/team/seats/`; only the package owner may use it. `POST` answers `202 {"status":"invited"}` for every address (registered, unknown, already seated; an unknown address is never an error, `400` only for a malformed body). The owner request body is `{"email": ...}` or `{"user_id": <int>}`. `DELETE` answers `200 {"status":"removed"}` uniformly, and `GET` lists active seats only. Seat holders use `GET team/invitations/` (`{"invitations": [{"id","plan_key","plan_name","ends_at","payer_name"}]}` with `Cache-Control: no-store`; a pending invitation is listed only while its package is running), `POST team/invitations/<id>/accept/` (`200 {"status":"accepted"}`; `409 team_ended`, `seat_limit` or `seat_exists`; `404` for another user's or a non-pending invitation) and `POST team/invitations/<id>/decline/` (`200 {"status":"declined"}`). An unauthenticated call to any of them answers `401 {"detail":"authentication_required"}`. Invitations are `state=pending, active=False` rows and are never billable; each package enforces its purchased seat count when an invitation is accepted. The notification mail goes to registered holders only, is sent detached from the request, and is sent at most once per package and address per 24 hours. Operator commands `billing_grant_free_access <user-id|email> --reason ...` and `billing_revoke_free_access` grant and revoke free access. `billing_expire_tokens` closes expired grants.

Token balances use an append-only ledger. Term grants expire at term end; a period-specific reference prevents duplicate grants across checkout, subscription events, invoice events, and reconciliation. Purchases have no expiry while the owner has access. `debit_tokens(owner, amount, *, purpose, reference)` defaults to `precedence="expiration_first"`: it locks the owner's account and eligible credits, then consumes credits by `expires_at` ascending (no expiry last), `created_at`, and `pk`. The opt-in `precedence="trial_first"` consumes only grant entries with `purpose="trial"` before every other eligible credit, then applies that same expiry, creation-time, and identity ordering within each group. Other credit kinds, including time-limited grants such as benefit-code grants, keep their existing relative order. Consumers must explicitly pass `precedence="trial_first"` on every debit path that should spend trial grants first; omission retains expiration-first behavior. Unknown precedence values raise `ValueError` before creating an account. Insufficient balances leave credits and the debit ledger unchanged; retries with the same reference and amount return the original debit, while reusing a reference with a different amount raises `ValueError`. Account locking, account isolation, and team-pool isolation apply to either order. Expired credits are not spendable even before the expiry command runs. `tokens_for(rate_name, units)` multiplies integer units by the declared rate.

## EU/EEA consumer withdrawal

`DCM_BILLING_WITHDRAWAL_ENABLED` defaults to `True`; setting it to false makes all purchases ineligible with `withdrawal_disabled`. A purchase is eligible while active, at most 14 days old (inclusive), billed to a country in the EU/EEA list below, and without a business tax ID in Checkout. Switzerland and business purchases are excluded. The list is Austria, Belgium, Bulgaria, Croatia, Cyprus, Czechia, Denmark, Estonia, Finland, France, Germany, Greece, Hungary, Ireland, Italy, Latvia, Lithuania, Luxembourg, Malta, Netherlands, Poland, Portugal, Romania, Slovakia, Slovenia, Spain, Sweden, Iceland, Liechtenstein, and Norway.

`GET <prefix>/withdrawal/` lists the signed-in user's purchases and eligibility. `GET <prefix>/withdrawal/<id>/preview/` returns `eligible`, `reason`, `amount_paid_cents`, `currency`, `time_share_cents`, `token_share_cents`, `used_cents`, `refund_cents`, and a display-ready `calculation` line. `POST <prefix>/withdrawal/<id>/` with `{"confirm":true}` records one withdrawal. Other users' purchase IDs return 404; an ineligible purchase returns 409 with its reason code. Repeated confirmation returns the stored result with `already_withdrawn:true`.

Money is calculated in integer cents. For a time-based purchase, used time is whole days from term start rounded up and capped at term length; the time share is rounded up to the next cent. Token usage is consumed tokens from the purchase's grant references divided by tokens granted, times the paid amount, also rounded up. The used amount is the larger share and the refund is paid amount less used amount, floored at zero. Token packages use only the token share. Example: on a 1,000-cent 10-day term, 2 days used costs 200 cents; if 30% of its tokens were consumed, the token share is 300 cents, so the refund is 700 cents. Expired remaining tokens do not count as consumed.

Execution locks the purchase and ends the associated subscription or team package, records token expiry ledger entries, then requests the proportional refund from Stripe with a stable idempotency key. A Stripe failure leaves the local withdrawal unmarked so the confirmation can be retried. Subscription cancellation may already have reached Stripe; retries accept an already-canceled or missing subscription. A withdrawal email includes the date, plan, amount, calculation and original-payment-method timing; an email transport error is logged by exception class and does not reverse the withdrawal. Subscription events cannot reactivate a withdrawn purchase.

**Completing a withdrawal from Stripe's refund event (DCM-BILL-4).** The refund is created with the metadata `dcm_withdrawal` = `dcm-withdrawal:<app>:<purchase id>` (also its idempotency key), `app` and `purchase_id`. Ending the access, expiring the purchase's remaining tokens, marking the purchase `withdrawn` and registering the confirmation e-mail is ONE routine (`withdrawal.complete_withdrawal`) that locks the purchase row, re-reads the status under the lock and does nothing unless the purchase is still `active`. The POST path calls it right after `Refund.create`; the webhook and `billing_reconcile` call it for a refund event. So if the server crashes after Stripe accepted the refund but before the local commit, the refund event completes the withdrawal without any action by the person; whichever path runs second finds the purchase withdrawn (the POST then answers `already_withdrawn: true` with the stored result, one e-mail, one set of ledger rows). A refund counts as a withdrawal only if its `metadata.dcm_withdrawal` (or, for the refund events of refunds created by 3.5.0 to 3.6.0 before the metadata key existed, the idempotency key of the request that created it, carried by the event) is the key of an ACTIVE purchase of this app, its status is `succeeded`, its payment intent equals the purchase's, its currency equals the purchase's and its amount is an integer between 1 and the amount paid; manual refunds in the Stripe dashboard and disputes never match and keep being recorded as no-ops. Handled events: `refund.created`, `refund.updated` (the event object is the refund) and `charge.refunded` (only when an active purchase has the charge's payment intent: the charge's refunds are then listed from the API). The Stripe webhook endpoint of each app must subscribe at least `refund.created` and `refund.updated`. `billing_reconcile` additionally lists the refunds since `--since` and completes pending withdrawals, so a missed webhook is repaired. Such an older refund is therefore completed from its `refund.created`/`refund.updated` event (also through `billing_reconcile`'s event pass), but not from `charge.refunded` or the refund list, which carry no request key.

Apps can reverse an action debit after a provider fault with `reverse_debit(owner, reference=action_id, reason=...)`. The service writes one non-expiring adjustment entry with reference `reversal:<action_id>` for exactly the debit amount; repeated calls return that entry. Unknown debits raise `ValueError("unknown_debit")` and an empty reason is rejected.

## Contracts and continuation (DCM-BILL-8)

An app opts in with a top-level `contract:` block in `billing.yaml`:

```yaml
contract:
  terms_version: "2026-11-04"          # required; also sent as checkout metadata
  seller: "<seller of record>"          # required; stored on each contract
  withdrawal_refund: full               # full | prorated (default prorated)
  public_declarations: true             # default false; false = public endpoints answer 404
  transition_guard_days: 7              # default 7, 1..60
```

Without the block every existing endpoint answers as before (`me/` carries no `contract` key) and the new endpoints answer 404. A subscription plan with `interval: year` may name `continuation: <key>`, a plan of kind `continuation` (`interval: month`, `amount_cents`, `token_allowance`, `tax_code`). Continuation plans are synced to Stripe like monthly prices but are never purchasable and are not listed; the annual plan row in `me/` `plans` carries `continuation: {amount_cents, interval, token_allowance}`. Any purchasable plan may set `available: false`; checkout then refuses it with `unknown_plan` and it is not listed.

Every purchase gets a `Contract` (reference, terms version, seller, withdrawal policy, consumer status, start, initial term end, continuation terms copied at creation, phase, status, schedule state, review flag) and every paid invoice a `ContractPayment` (tax-inclusive amount paid, payment intent, charge, invoice). The policy recorded on a contract never changes with later configuration. Migration `0004` backfills one legacy contract (`prorated`, no terms version) and one payment per existing purchase.

**Annual-to-monthly transition.** After the first payment of an annual plan with a continuation, a Stripe subscription schedule is attached to the Checkout-created subscription (`from_subscription`, idempotency key `dcm-schedule:<app>:<subscription>`): phase 1 is the current annual period as Stripe returns it, phase 2 the continuation price with `proration_behavior: none`, `duration: {interval: month, interval_count: 1}` and metadata naming the continuation plan, `end_behavior: release`. After that month the schedule releases the subscription, which keeps renewing monthly. `phases[].iterations` is rejected by current Stripe API versions. The plan of a paid period is resolved from the invoice line's price (`StripePrice`), metadata only as a fallback, so the continuation allowance is granted and the annual allowance never twice. Verified in Stripe test mode with Managed Payments on 2026-11-04 (maana MAANA-APP-40 Part C). `billing_process_declarations` retries a missing schedule; when none exists `transition_guard_days` before the initial term ends, it sets the subscription to end at the period end and flags the contract for review (`transition_schedule_missing`) rather than letting the annual price renew.

**Annual reminder (DCM-BILL-13).** Consumers may opt in with `DCM_BILLING_REMINDER_ENABLED=True`, set `DCM_BILLING_CANCELLATION_URL` and optionally `DCM_BILLING_REMINDER_LANGUAGE_FALLBACK` (`de`, `en`, or `fr`; default `en`). The existing `billing_process_declarations` command processes eligible annual contracts from 30 days before the initial term ends. Terms and currency come from the contract and purchase or initial payment; missing data produces an unresolved record. The owner is the sole recipient. A late run is recorded as late. The transport requires the configured Resend backend and sends a stable request with an HTTP idempotency key. Provider acceptance is not inbox delivery. An ambiguous result is retried only within Resend's 24-hour retention window, with a five-minute safety margin; thereafter it becomes unresolved and is never automatically resent. The command reports unresolved reminder and contract references and reason codes. Consumer adoption and operational scheduling are separate deployment decisions.

**Payment references.** Current Stripe API versions no longer put `payment_intent` on invoices; the payment intent is read from the invoice's `InvoicePayment` (`InvoicePayment.list(invoice=…)`), with the old field as a fallback.

## Declarations: cancellation and withdrawal (DCM-BILL-8)

A `Declaration` is stored with its `received_at` before anything else happens; that time never changes. Kinds `cancellation` and `withdrawal`, channels `public`, `account` and `operator`, statuses `received`, `awaiting_confirmation`, `needs_review`, `accepted`, `scheduled`, `effective`, `rejected`.

| Endpoint | Auth | Effect |
| --- | --- | --- |
| `GET public/declarations/csrf/` | none | Sets the CSRF cookie, returns `{}`. |
| `POST public/declarations/` | none, CSRF, 10/hour per client IP and 3/hour per submitted address | Stores the declaration and answers 201 `{reference, kind, received_at, submitted, status: "received"}` whether or not anything matched. An acknowledgement goes to the submitted address. If exactly one active contract of the app belongs to an account with that address and `DCM_BILLING_DECLARATION_CONFIRM_URL` (a frontend URL containing `{token}`) is set, the account address also gets a signed, single-use confirmation link valid 14 days; otherwise the declaration goes to review. A public declaration never changes a contract by itself. |
| `POST public/declarations/confirm/` | none, CSRF | `{token}` applies the declaration as an owner action with its original receipt time; an invalid, expired or used token answers 400 `invalid_token`. |
| `GET contracts/` | session | The user's own contracts: phase, status, dates, next charge, cancellation date, withdrawal eligibility and deadline, declarations, refunds. |
| `POST contracts/<reference>/cancel/` | session, CSRF | `{cancellation_type, requested_end_date?, reason?}`; ordinary cancellation is applied at once, extraordinary goes to review. Another user's reference answers 404. |
| `POST contracts/<reference>/withdraw/` | session, CSRF | `{confirm: true}`; runs the withdrawal below. |
| `GET operator/declarations/` | operator guard | Queue of declarations needing review and overdue refunds; no Stripe ids. |

**Cancellation.** The effective date is the current period end (the initial term end during the first year, the monthly period end afterwards) or, for a later requested date, the first period end on or after it. During the first year the schedule is cut to phase 1 with `end_behavior: cancel`, so the continuation never starts; afterwards the subscription gets `cancel_at_period_end`. A later date stays `scheduled` and is applied by `billing_process_declarations` once it is the current period end. Access stays until the effective date. Packages do not renew: their cancellation is recorded as effective at the package end.

## Full-refund withdrawal policy (DCM-BILL-8)

For contracts with `withdrawal_policy: full` the deadline is 14 days from the later of contract start and legal-information delivery (`info_delivered_at`, set when the checkout carried the terms version), and 12 months plus 14 days from the start when there is no delivery evidence. Renewal invoices open no new window. The EU/EEA billing country remains the consumer-law gate; a business tax id alone sets the consumer status to `unknown` and sends the declaration to review instead of refusing it. Ineligible or doubtful withdrawals are stored and reviewed, never discarded.

A valid withdrawal, in separately committed steps: stop future charges (cancel the subscription, release or cancel the schedule), revoke the remaining grants attributable to the contract, then create one `Refund` per contract payment with a remaining refundable amount (amount paid minus what the charge already shows as refunded). Each row fixes its amount and its idempotency key `dcm-refund:<app>:<refund id>` before Stripe is called, so a retry after a timeout repeats the same request. Refund events find their row by `metadata.dcm_refund` or the request's idempotency key and are checked against app, currency, payment intent and amount. A refund is `succeeded` only on Stripe's word; `pending`, `requested`, `requires_action` and `failed` are shown as such. Every refund is due 14 days after the declaration's receipt; overdue ones are counted in `operator/overview/` (`refunds_overdue`, `declarations_needing_review`).

The existing withdrawal endpoints keep their paths: for a full-policy purchase the list rows add `deadline` and `policy`, the preview returns `{policy, eligible, reason, deadline, amount_paid_cents, refunded_cents, refund_cents, currency}`, and the POST returns `{status, declaration_reference, refund_status, refund_cents, withdrawn_at}`. Prorated purchases answer exactly as before.

Public-intake mails are sent off the request thread, so the response time does not reveal whether an address matched; acknowledgement (German and English) and confirmation mails are marked sent only after the mail backend accepted them, and `billing_process_declarations` retries failures without touching the receipt time. All batch helpers act on the configured app's records only. A refund Stripe definitively failed is retried as a new row with a new key; a timeout repeats the same row and key. Decisions on queued declarations: `manage.py billing_resolve_declaration <reference> --accept [--contract <reference>] [--effective YYYY-MM-DD] [--refund-cents N] | --reject --note "..."`. For an accepted extraordinary cancellation, `--effective` may lie before the period end (today or earlier ends the contract at once; a later date sets Stripe's `cancel_at` without proration) and `--refund-cents` refunds prepaid time, newest payment first.

## Operator data and the account view (DCM-BILL-5)

**Operator endpoints** (all under the billing url prefix). Operator means exactly the accounts allowed to use the shared Users tab (`can_view_users_admin`), no new role. The guard runs first for every method: anonymous -> 401 `{"detail": "authentication_required"}`, any other account -> 403 `{"detail": "forbidden"}`, an unsupported method by an operator -> 405. Every response is `no-store`, aggregates and account rows never contain Stripe ids, ledger references, payloads or secrets.

- `GET operator/overview/?month=YYYY-MM` (default the current UTC month, invalid -> 400 `invalid_month`) returns aggregates only: `accounts.active` and `accounts.by_source` (`subscription` per plan key, `team_seat`, `free_access`; each person counted once, as of now, by the precedence of `access_state`), `subscriptions.new` (first payments in the month) and `.ended`, `team` (`packages_active`, `packages_sold`, `seats_total`, `seats_used`), `token_packages` (`sold`, `tokens`), `tokens` (`granted`, `used`, `expired`; withdrawals are not expiry; ledger rows tagged with another app are ignored), and `ai_cost` (`calls`, `usd_micros`, `by_model` sorted by cost, `usd_micros_per_used_token` or null) from this app's AI cost records. The number of queries does not depend on the data.
- `GET operator/accounts/?q=&page=&page_size=` lists people (email, name, `access` as `access_state` returns it, `plan_key`, `term_ends_at`, `token_balance`, `free_access` with reason, `granted_by`, `granted_at`), ordered by email. `q` (at most 100 characters, else 400 `invalid_query`) searches email, names and username case-insensitively; `page` 1 to 10000 and `page_size` 1 to 100 (default 25), else 400 `invalid_page`. The values equal what `access_state` and `token_balance` return, computed for the page with a constant number of queries.
- `POST operator/accounts/<user_id>/free-access/` `{"reason": "..."}` grants free access (reason mandatory, at most 1000 characters, else 400 `reason_required`; 201, or 200 with the existing grant when one is already open) and `DELETE` revokes every open grant (200, `revoked` true or false). Unknown person 404 `user_not_found`, CSRF enforced. Both answer `{user_id, free_access, access}`. The operator's email is stored as `granted_by`, the audit log entry carries the operator as actor, concurrent switches for one person are serialised, and revoking deletes nothing: subscriptions, tokens and seats stay and the person falls under the read-only rules.

**`GET <prefix>/me/`** keeps its keys and adds `subscription` (null, or `plan_key`, `plan_name`, `status`, `current_period_start`, `current_period_end`, `renews`, `cancel_at_period_end`), `tokens.grants` (the person's own credits that still count, `source` `plan` or `package`, `amount`, `remaining`, `expires_at` or null, soonest expiry first, no ids or references), `team` (null unless the person pays for an active team package: `plan_key`, `plan_name`, `ends_at`, `seats_total`, `seats_used`, `seat_holders` with `user_id`, `name`, `email`) and, for a person who holds a seat, `seat` (`plan_key`, `plan_name`, `ends_at`) without any other holder. The response is `no-store`. Token origins, team pool and seat payer (DCM-BILL-6, additive): every `tokens.grants` row also carries `origin` (`plan` for a subscription or team allowance with purpose `plan:<key>`, `package` for a purchased package, `trial` for purpose `trial`, `credit` for every other grant; `source` is unchanged). `tokens.pool` is always present: `null`, or `{plan_key, plan_name, amount, remaining, expires_at}` for the payer of an active team package and for a seat holder of one (the payer's own package wins when a person is both): the sum of the package account's unexpired grant and purchase entries, `remaining` may be 0, `expires_at` is the package end; it is never part of `tokens.grants` or `tokens.balance` and is `null` once the package ended. A seat holder's `seat` also carries `payer_name`: the owner's full name, else the e-mail, else the username, never an id.

## API responses and security

`GET <prefix>/me/` requires a session-authenticated user and returns `access` (`status` is `active` or `read_only`, `source`, `ends_at`), `tokens.balance`, and declared `plans`. `GET <prefix>/cost-report/?month=YYYY-MM` defaults to the current UTC month and requires `Authorization: Bearer <token>`; missing or incorrect tokens return an empty 401. It returns only app/month, aggregate call and token counts, aggregate USD micros, token debits, and grouped provider/model totals. No user identifiers or email addresses are returned.

The API never returns Stripe secret keys, webhook secrets, signatures, or raw event payloads. Stripe SDK and YAML imports are lazy; importing the billing package does not require the optional `django-core-micha[billing]` extra. No Django admin registration is provided.

## Operator commands

- `billing_check`: validate the declared YAML file.
- `billing_sync_plans [--dry-run]`: create versioned Stripe Products and Prices.
- `billing_reconcile [--since ISO_TIMESTAMP]`: reconcile subscriptions and events.
- `billing_grant_free_access <user-id|email> --reason ...` / `billing_revoke_free_access`: manage operator access.
- `billing_expire_tokens`: close expired token grants.



Object subscription plan changes are unavailable. Paid invoices for a future service start or a different plan are ignored and logged at error level with invoice and subscription identifiers for operator resolution.

### Object billing integration

Object plans have `kind: object_subscription` and a `member_limit` in `billing.yaml`. The host owns object existence and permissions; object keys are scoped by `DCM_BILLING_APP`. Call `billing.object_checkout.start_object_checkout(user=..., object_key=..., plan_key=..., idempotency_key=..., authorize=..., success_url=..., cancel_url=...)` with authenticated user, trusted server-configured URLs and an ASCII idempotency key of 16–64 letters, digits, `_` or `-`. `authorize(user, object_key)` must return exactly `True` only when the object exists and the user may purchase for it. The returned attempt has `stripe_checkout_url`; send only that URL to the buyer, never its customer, session, price or internal reference. A browser return is not payment evidence. Verified webhooks or reconciliation establish payment. Competing buyers and unresolved attempts block new checkout; retry the same buyer and key with the same arguments.

`billing.object_access.object_access_state(user=..., object_key=..., authorize=...)` requires an authenticated user and the host's exact-`True` object-access callback. It returns `source` (`none`, `subscription`, or `operator_grant`), `plan_key`, `plan_name`, effective `member_limit` (null means unlimited when a grant is active), `paid_member_limit` (the paid plan's limit while paid access is valid, otherwise null), `billing_status`, `paid_through`, `cancel_at_period_end`, and `payer` (a user instance or null). Dates are Python datetimes. The host must serialize only fields its requesting role may see; in particular, do not expose the payer or billing details to ordinary object members merely because they can access the object. No grant reason is returned.

`billing.object_access.set_object_grant(operator=..., object_key=..., reason=..., grant=..., authorize=...)` requires an authenticated operator, nonblank audit reason and an exact-`True` callback that checks operator authority and object existence. It creates or revokes the audited grant and returns its model row (or null when there is nothing to revoke); do not serialize the row or its audit reasons to object members. A grant does not alter the underlying subscription or its paid limit. Hosts must enforce authorization on every route; these helpers do not infer membership, operator authority or cross-app access from a key.

### Object access notes

Call `start_object_checkout` outside any enclosing database transaction. A blocking subscription or attempt raises `ObjectCheckoutConflict`; authorization, invalid input and unknown plans raise `PermissionError`, `ValueError` and `LookupError`, respectively.

Under an unlimited operator grant, `member_limit` is `None`; the subscription's other details remain available. A `None` limit without a grant does not itself establish unlimited access: inspect `source`.

These helpers scope subjects to the configured billing app and object key; a consumer must never trust an object key or callback result supplied directly by a client. Payer-only contract operations have their own payer checks, and consumers must not expose provider identifiers or unrelated purchase details.




## AI cost metering and token debits (DCM-BILL-18)

A token is CHF 0.01. Amounts are integer pico-CHF (10^-12 CHF); conversion
rounds once per call at that quantum, never at the cent. Each account retains
its own fractional carry, which immediately reduces spendable value. CHF 0.004
plus CHF 0.006 consumes one token with no carry. CHF 0.004 plus CHF 0.009
consumes one token and leaves CHF 0.003; CHF 0.007 then consumes another token.
Carry persists across periods and is never transferred between accounts.

`accept_fx_snapshot(payload, now=...)` accepts a USD-base snapshot containing
`provider`, `base`, `quote_date`, UTC `published_at` and `effective_at`,
`rates` as decimal strings and a positive `revision`. A content identity is
computed from the normalized payload. CHF per USD is `rates.CHF`; CHF per EUR
is `rates.CHF / rates.EUR` from the same snapshot. CHF needs no snapshot.
BCO production imports the last completed UTC date; staging uses its restored
snapshot. Per provider and date, lower revisions and conflicting equal revisions
are rejected. An identical replay is idempotent and never renews publication
age (BCO-UI-35). Never invent a missing production revision. The latest
already-effective quote can be used through 72 hours after publication; stale,
missing, partial, future or unsupported quotes block foreign reservations.

`reserve_ai_cost(owner, reference=..., purpose=..., model=..., max_input_tokens=...,
max_output_tokens=...)` pins payer, tariff version, currency and snapshot, and
holds the bounded worst case. Unknown prices and unbounded calls fail before
dispatch. `settle_ai_reservation(owner, reference, input_tokens=...,
output_tokens=...)` records immutable actual usage once and debits whole tokens
through the existing precedence. Repeating identical usage returns the original;
conflicting usage fails. `release_ai_reservation(owner, reference, reason=...)`
releases a pre-dispatch failure once. `reconcile_ai_reservations(now=..., owner=...)`
marks expired holds uncertain without freeing their capacity. Resolve uncertain
outcomes explicitly. `reverse_ai_settlement(owner, reference, reason=...)` is
idempotent and retains the original account and pinned costing provenance.

`ai_balance(owner, now=...)` returns JSON-serialisable strings for CHF values.
For two tokens and a CHF 0.004 hold the response is:

```json
{"currency":"CHF","token_value_chf":"0.01","tokens":2,"fractional_carry_chf":"0","open_holds_chf":"0.004","spendable_chf":"0.016","settled_chf":"0","overrun_chf":"0","settlements":0}
```

After settling CHF 0.004 and CHF 0.009 it is:

```json
{"currency":"CHF","token_value_chf":"0.01","tokens":1,"fractional_carry_chf":"0.003","open_holds_chf":"0","spendable_chf":"0.007","settled_chf":"0.013","overrun_chf":"0","settlements":2}
```

Stable errors include `insufficient_tokens`, `unpriced_route`, `unbounded_cost`,
`fx_quote_stale`, `fx_quote_missing`, `fx_currency_unsupported`,
`fx_snapshot_invalid`, `fx_conflicting_revision`, `fx_revision_regressed`,
`ai_reservation_reference_reused`, `ai_usage_conflict`, `ai_unit_mismatch`, `reservation_released`,
`reservation_settled`, `unknown_reservation`, `unknown_settlement`,
`reference_and_purpose_required`, `unsupported_debit_precedence`,
`reason_required`, `invalid_usage`, `reference_too_long` (reservation
references are limited to 200 characters because ledger references add a prefix)
and `ai_debit_reference_conflict` (a foreign debit already uses `ai:<reference>`;
settlement is refused and the hold stays open). An AI settlement debit can only be
restored through `reverse_ai_settlement`: the legacy `reverse_debit` refuses it
with `use_reverse_ai_settlement`, so no path restores the same tokens twice.

An overrun is absorbed, never debited or posted as an adjustment. Supplier
invoice differences are reviewed manually and never restate a debit or carry.
There is no automatic top-up, overdraft or cross-account funding. Purchased
tokens stay in the original app and account, including after cancellation.
Subscription-billed and internal usage is recorded without a fictional charge.
The existing `record_ai_call` and settlement hook remain unchanged.

Migration 0010 is additive. Before the first dependent write, abort adoption by not calling the metering functions; the additive schema stays in place. There is no down migration at any point. After use, suspend affected writes and correct forward: `audit_ai_metering(owner)` checks the settlement/carry invariant and reports holds exceeding capacity as a warning; `repair_ai_carry(owner)` repairs the carry and ledger atomically under the account lock, failing if credits are insufficient. Financial history is never rewritten.

The legacy `debit_tokens` also respects open holds and fractional carry; accounts without either are unchanged, and `token_balance` still reports whole tokens only. The single conversion rounding at 1e-12 CHF is at most 0.5e-12 CHF per call, far below any realistic call cost, and is never a per-call minimum or a cent rounding.

Boundaries recorded for the consumers. Snapshot revision checks use the snapshots present in the database; preserving the latest accepted snapshot across a staging restore is the restore procedure's duty (BCO-UI-35), because a row removed by a restore leaves no evidence inside DCM. A reversal restores whole tokens as a non-expiring adjustment on the original account, as `reverse_debit` does, so it does not recreate an expired grant's original expiry. Deleting an account removes its reservations, settlements and ledger rows together with it; `FxRateSnapshot` rows are shared and survive.

The following three dictionaries show the same scenario in order: before any hold; after settling CHF 0.004; and after reversing that first settlement once CHF 0.009 was settled, restoring one token and leaving carry CHF 0.009:

```json
{"currency":"CHF","token_value_chf":"0.01","tokens":2,"fractional_carry_chf":"0","open_holds_chf":"0","spendable_chf":"0.02","settled_chf":"0","overrun_chf":"0","settlements":0}
{"currency":"CHF","token_value_chf":"0.01","tokens":2,"fractional_carry_chf":"0.004","open_holds_chf":"0","spendable_chf":"0.016","settled_chf":"0.004","overrun_chf":"0","settlements":1}
{"currency":"CHF","token_value_chf":"0.01","tokens":2,"fractional_carry_chf":"0.009","open_holds_chf":"0","spendable_chf":"0.011","settled_chf":"0.009","overrun_chf":"0","settlements":2}
```

## Duration-priced workloads

Duration routes use the same price table, account, CHF ledger, FX snapshots,
fractional carry and debit precedence as token routes. For example:

```python
AI_MODEL_PRICES_USD_PER_MILLION = {
    "speech": {"unit": "audio_second", "price_per_audio_second": "0.0001",
               "currency": "CHF", "version": "speech-1"},
}
```

Currency is USD by default; USD, EUR and CHF are supported. Version is optional
and otherwise derived from the row's content. A duration row cannot contain
token rates or tiers, and a token row cannot contain a duration price or unit.
The rate must be finite and non-negative; an explicit zero makes a test provider
free. Missing or invalid routes fail with `unpriced_route`, never a zero fallback.
`price_usage` refuses duration rows with `ValueError("unit_mismatch")`.

```python
from django_core_micha.billing.metering import reserve_ai_duration
from django_core_micha.billing.metering_settlement import settle_ai_duration

hold = reserve_ai_duration(user, reference="transcription:42", purpose="transcription",
                          model="speech", max_audio_seconds="60")
result = settle_ai_duration(user, "transcription:42", audio_seconds="42.5",
                           provider_audio_seconds="43")
# hold.reserved_pico == 6000000000
# result.charged_pico == 4250000000
# result.usage == {"unit": "audio_second", "audio_seconds": "42.5",
#                  "provider_audio_seconds": "43"}
```

Seconds accept integers, Decimals or numeric strings, never floats or booleans.
The bound must be positive (`unbounded_cost`); measured and optional provider
seconds must be finite and non-negative (`invalid_usage`). Equivalent decimal
representations have the same identity. Reservation retries keep the pinned
tariff and FX even after a tariff change. Settlement charges at most the hold
and available funds, records excess as overrun and releases unused capacity.
Repeating measured seconds returns the original settlement; changing them fails
with `ai_usage_conflict`. Provider duration is observational only: it never
changes the charge or fingerprint, and a different retry observation changes
nothing. Settling a token hold through the duration call, or vice versa, fails
with `ai_unit_mismatch` before any ledger effect. Token and duration requests
cannot reuse one reference (`ai_reservation_reference_reused`).

Release, reversal, expiry reconciliation, account deletion, team context refusal
and trial-first precedence retain the token rules. Apps own audio measurement
and the provider adapter; these functions do not call a speech provider.

### Duration workloads on a team package (DCM-BILL-24)

A team project reserves a duration workload with
`reserve_team_duration(actor, context, reference=..., purpose=..., model=..., max_audio_seconds=...)`
from `billing.team_billing`. It applies the same app-attested access check,
team-operation key (`team_operation_conflict` for another member or account),
member ceiling and package-then-account lock order as `reserve_team_cost`; both
share one private body. `reserve_team_cost` stays token-only: a request carrying
`max_audio_seconds` or a non-token `unit` fails with `team_duration_entry_required`
before any access check or ledger effect.

The member ceiling counts reserved and charged CHF of token and duration rows
together; a duration hold above the remaining allowance fails with `member_limit`,
and `team_preview` shows the remaining CHF after duration holds and settlements.
Pending seats are not seats and are not counted.

Trusted jobs settle, release and reverse through `original_payer(row)`:
`settle_ai_duration(original_payer(row), row.reference, audio_seconds=...)`,
`release_ai_reservation` and `reverse_ai_settlement`. Charges match personal
duration (the reserved bound caps the charge, sub-cent carry accumulates). A retry
returns the existing reservation with its pinned tariff, so a changed price table
does not affect it. A token and a duration reservation cannot share a reference
(`ai_reservation_reference_reused`). A direct `reserve_ai_duration(package, ...)`
on a team package is still refused with `team_context_required`.

Additive migration `0022_ai_cost_duration` adds `AICostRecord.unit` (default
`token`) and nullable `audio_seconds` (14 digits, three decimal places).
`record_ai_call(..., audio_seconds="42.5", purpose="transcription")` records
unit `audio_second`, zero token counts and `settlement_status="not_required"`;
reserve/settle owns the charge. `price_audio_usage(model, audio_seconds)` supplies
rounded USD micros for valid USD duration rows only; EUR/CHF, invalid, missing
and token rows leave cost null. Cost-record seconds are stored at millisecond
precision; metering uses the full measured precision. Cost reports preserve
existing fields and add summed `audio_seconds` strings at totals and per-model
entries, with `unit="audio_second"` for groups containing only duration rows.
The bearer-authenticated `GET /billing/cost-report/` retains its authentication,
month query and errors; operator overview retains its operator guard. No
additional request fields are introduced by these report additions.

An app can opt into published offers with `catalogue: published` in `billing.yaml`, replacing the legacy `currency` and `plans` keys. Published snapshots define CHF and optional fixed EUR prices per term; no accepted snapshot means no offers. Deliver snapshots through `accept_validated_catalogue_snapshot`.
## Published catalogues and installments

An app opts in with `app: <app-key>`, `catalogue: published`, and `token_rates` in its YAML; legacy `currency` and `plans` cannot be combined with this mode. Deliver snapshots with `accept_validated_catalogue_snapshot(app=..., scope=..., revision=..., content=...)`. Each scope (`offers` for subscriptions, `packages` for team and token packages) has a positive externally supplied revision and content shaped as `{"offers": [...]}`. An offer has `key`, `kind`, `name`, `tax_code`, and `prices`; optional `available` is boolean. Subscription prices use `month` and/or `year`; team and token packages use `once`. Team packages also specify `seats`, `term_months` and optionally `token_allowance`; token packages specify `tokens`. Subscriptions may specify `token_allowance` for the monthly term and must specify `monthly_allowance` for an annual term. Each price map contains positive integer minor units under `chf` and optionally an independently fixed `eur`. Missing EUR is unavailable; no conversion or zero-price fallback occurs. Quantities do not depend on currency.

Recurring team offers use a distinct `team_subscription` kind in `offers`, with positive integer `seats` and explicit positive integer `monthly_allowance`, and `month` and/or `year` prices. They have neither `term_months` nor a one-off `token_allowance`. The existing `team_package` stays in `packages` with its one-time terms. The app-facing `/billing/me` plan list includes recurring team offers only when the reader opts in with `team_subscriptions=1`; each projected term includes `interval`, `seats`, `credit_per_month`, `prices` and `offer_revision`. The allowance is the same explicit monthly amount for either term, never a division of the annual price or grant. For example, `team_5` revision 7 can specify five seats, `monthly_allowance: 10000`, monthly CHF 12000 / EUR 11000 and annual CHF 120000 / EUR 110000 (minor units). Its annual CHF reference uses the existing SHA-256 derivation over UTF-8 `maana|team_5|year|chf|7|120000`.

The latest accepted revision is retained independently per app and scope. An identical replay is idempotent; lower revisions and conflicting equal revisions are rejected. No missing revision is minted locally. BCO owns the restore procedure and must preserve and redeliver the latest accepted values across a staging restore.

### Recurring team API (DCM-BILL-22)

Authenticated GET `me/?team_subscriptions=1` requests the extended representation. Only a server-verified team context can return top-level `team_subscription` and recurring entries in `plans`. The host supplies the team display name (for example Team Nord). The query flag grants no rights. Require current membership, administration and purchase permission for checkout. Recheck app, environment, team and binding on every operation. Missing fields mean unavailable.

Synthetic eligible state for maana (other response fields omitted)

```json
{"team_subscription":{"team_uuid":"11111111-1111-4111-8111-111111111111","can_purchase":true,"pending":false,"contract":null},"plans":[{"kind":"team_subscription","key":"team_5","name":"Team 5","interval":"year","seats":5,"credit_per_month":10000,"prices":{"chf":120000,"eur":110000},"offer_revision":7}]}
```

POST `checkout/` with the existing idempotency key and `{"plan_key":"team_5","term":"year","currency":"chf","offer_revision":7,"team_uuid":"11111111-1111-4111-8111-111111111111"}`. The UUID is a required match against the trusted context. Pending means `pending:true`, `can_purchase:false` and no new sale.

Synthetic paid state for the authorized payer

```json
{"team_subscription":{"team_uuid":"11111111-1111-4111-8111-111111111111","can_purchase":false,"pending":false,"contract":{"reference":"demo_team_5","plan_key":"team_5","interval":"year","currency":"chf","amount_cents":120000,"seats":5,"credit_per_month":10000,"current_period_start":"2026-01-31T00:00:00Z","current_period_end":"2027-01-31T00:00:00Z","renews":true,"cancel_at_period_end":false,"can_portal":true,"can_cancel":true}}}
```

POST `portal/` with `{"contract_reference":"demo_team_5"}` returns `{"url":"https://example.invalid/portal"}`. After confirmation POST `contracts/demo_team_5/cancel/` with `{"cancellation_type":"ordinary"}`, then refresh. Scheduled cancellation changes `renews` and `can_cancel` to false and `cancel_at_period_end` to true. The same period end becomes the effective end. Monthly grants continue until then. Only the verified payer in the matching team can use these operations. Another account receives no payer reference or management rights.

Accepted catalogue snapshots create immutable identities per revision, offer, term and currency, with the opaque reference stored in `PublishedPriceIdentity.price_ref`. Published checkout requires `plan_key`, `term`, `currency` and integer `offer_revision`, and binds the identity to the BCO request. Invalid or missing revision returns `invalid_offer_revision`; an older revision returns `stale_offer_revision`; unavailable currency returns `currency_unavailable`; an unknown offer or term returns `unknown_offer`. A missing or mismatched identity returns `published_price_unavailable`. A current paid personal subscription returns `personal_subscription_active`. BCO validates the payment and DCM validates its delivery against the accepted identity and original snapshot. Published sales are ignored on the Stripe webhook path and fulfilled only from BCO deliveries.

New annual subscriptions pay once per year and receive the stated monthly allowance in twelve windows. The first is due at paid term start; later boundaries add calendar months to that original UTC day and time, clamping short months. Credits expire at the next boundary or earlier entitlement loss. Webhook, delayed scheduler, access and reconciliation catch up idempotently; expired missed windows are recorded without spendable credits. Existing paid lump-sum annual terms retain their grant and cadence. The consuming app registers the catch-up command in its own settings, for example `SCHEDULED_COMMANDS = ["billing_issue_installments@60m"]`.

Cancellation at term end preserves paid windows. Confirmed entitlement-ending revocation or refund stops future windows and affects only the relevant purchase under the existing withdrawal rules. Purchased tokens survive cancellation and term end on their original account and app and may be spent on eligible free features. They require an explicit purchase; exhaustion creates no payment. The pilot allows ordinary renewal and end-of-term cancellation; a different plan, interval or currency requires a fresh purchase after the current subscription ends. Team subscriptions are separate purchases. Portal, withdrawal and applicable proration remain available; discretionary refunds are handled manually in Stripe.


## Central payments contract v1

For a published team package, `payer_ref` identifies the authenticated local payer. If team context is supplied or required, checkout verifies the context and the payer's team administration authority, and the `team` beneficiary ID is the verified team UUID. Missing required context, invalid context, or missing administration authority refuses checkout before any provider request. Only when no team context is supplied or required does the `team` beneficiary ID use the payer's local user ID. A confirmed payment creates a separate team package and its own token account using the accepted catalogue terms; refunds and withdrawals reverse only that package's credit. Personal subscriptions and purchased personal tokens remain separate.

Synthetic examples (IDs are illustrative):

- Verified team context: payer `42` administers team `123e4567-e89b-12d3-a456-426614174000`; checkout sends `"payer_ref":"42"` and `"beneficiary":{"type":"team","id":"123e4567-e89b-12d3-a456-426614174000"}`.
- No supplied or required team context: payer `42` sends `"payer_ref":"42"` and `"beneficiary":{"type":"team","id":"42"}`.
- Required context is missing, invalid, or lacks administration authority: checkout is refused before a provider request; it does not fall back to payer `42` as beneficiary.

Delivery must match the original stored payer and beneficiary: the verified team UUID for a team-bound attempt, or the payer ID for an attempt without team context. A later membership change never redirects credit to another beneficiary.

A published catalogue uses BCO exclusively. Configure `BCO_PAYMENTS_URL`, a billing-scoped `BCO_PAYMENTS_TOKEN`, and `BCO_PAYMENTS_ENVIRONMENT` (`production`, `staging`, `local`, or `test`) for each enrolled app and environment. HTTP is allowed only in local or test environments for loopback, localhost, .localhost, .test or single-label service hosts; all other hosts require TLS. Rotate or revoke a compromised token at BCO, provision its replacement through the normal secrets workflow, and do not fall back to an app Stripe key. BCO must reject revoked credentials and wrong app or environment bindings. The client sends bearer authentication and `X-BCO-App` and `X-BCO-Environment` headers, does not follow redirects, and uses a bounded timeout.

`POST /v1/checkouts` accepts `purchase_ref`, `app`, `environment`, `payer_ref`, `beneficiary` (`type` and `id`), `offer_key`, `term`, `currency`, `offer_revision`, `price_ref`, `amount_minor`, `locale`, and `return_context`. The app resolves the payer and beneficiary and selects a registered return context; browser amounts, provider IDs, roles and return URLs are not authoritative. BCO returns `provider_ref`, `url`, and `expires_at`. The local `CheckoutAttempt` is reserved before the request: its existing `stripe_session_id` and `stripe_checkout_url` columns hold the BCO provider reference and checkout URL. `purchase_ref` is the idempotency key. An identical retry returns the same provider session; a changed request for that key is refused. A timeout or 5xx has an unknown outcome: retain the open attempt and retry the identical request with the same reference. Never create a direct Stripe fallback. A 4xx carries a stable refusal `code`, such as `idempotency_key_reused`, `stale_offer_revision`, `currency_unavailable`, or `payments_refused`.

**Legacy contracts in a switched app.** `catalogue: published` is an app-wide opt-in with no app Stripe key. Stripe webhook events, Stripe reconciliation and the legacy Stripe portal are not served for that app; Stripe events for published offers are ignored in any case. Contracts paid earlier through direct Stripe keep their local entitlements and balances until their paid term ends, but receive no further Stripe renewal, cancellation or refund events. An app with live legacy subscriptions stays on its legacy catalogue until BCO takes those contracts over; DCM does not convert them.

Without a client key, the local key hashes the selection and the count of the user's non-open attempts for that app and price. An open retry retains its key; a later purchase gets a new generation.

Project offers use the `object_subscription` kind and carry a `project` beneficiary whose ID is the app's object key. An authorized actor reserves an object checkout under the subject lock; BCO owns the isolated project customer. Only the payer may open its billing portal. A subject-authorized actor may request term-end cancellation, and local cancellation state follows the confirmed delivery. The accepted offer revision supplies the paid member limit.

Other POST operations are `/v1/checkouts/expire` and `/v1/checkouts/status` with `purchase_ref`; `/v1/portal` with `payer_ref`, `contract_ref`, `return_url`; `/v1/cancellations` with `contract_ref`, `actor_ref`; `/v1/withdrawals` with `contract_ref`, `calculation`, `idempotency_key`; `/v1/deliveries/pull` with `cursor`, `limit`; and `/v1/deliveries/acknowledge` with `results`. Pull returns `deliveries` and `next_cursor`.

After commit, a mixed acknowledgement can be
`{"results":[{"delivery_id":"d1","outcome":"applied"},{"delivery_id":"d2","outcome":"duplicate"},{"delivery_id":"d3","outcome":"rejected","reason":"payer"}]}`.
Only a rejection includes a stable local reason. Omit pending deliveries. Correct d3 under a new delivery ID at the original sequence before later sequences can proceed.

A payment-delivery v1 object contains `version: 1`, `delivery_id`, `app`, `environment`, `purchase_ref`, `contract_ref`, a per-contract `sequence` starting at 1, `kind` (`payment_confirmed`, `payment_failed`, `payment_expired`, `cancellation_scheduled`, `entitlement_ended`, `withdrawal_confirmed`, or `refund_confirmed`), `payer_ref`, `beneficiary`, `price` (`offer_key`, `term`, `currency`, `offer_revision`, `price_ref`, `amount_minor`), `term_start`, `term_end`, `payment_ref`, `amount_paid_minor`, `refund_minor`, `currency`, and `occurred_at`. Timestamps are ISO strings. The recipient verifies the local purchase and accepted catalogue, rejects wrong targets or mismatched immutable terms, queues sequence gaps, deduplicates delivery and business effect, commits local effects before acknowledgement, and treats redirect data only as a pull trigger. A replay after a lost acknowledgement must not grant credit twice.

For a `refund_confirmed` that fulfills a withdrawal, BCO includes `withdrawal_ref` equal to the idempotency key of the original or resubmitted withdrawal request, for example `"withdrawal_ref":"dcm-withdrawal:sample:decl-123"`. The amount, currency and original purchase payment must also match that request. An ordinary refund without that reference does not confirm a declaration. `withdrawal_confirmed` retains its existing matching rules.

Renewal terms must start at the latest recorded payment term end or are rejected as `term_gap`. A purchase reference binds to one contract for every payer type. A full refund ends the paid entitlement; a partial refund leaves it active.

Monthly terms end one calendar month after their start; team terms end after their configured number of calendar months, clamped to the last day of short months in UTC. An effect duplicate consumes the next contiguous sequence and releases pending successors; a distant duplicate does not close a gap. Partial refunds retain credits and installments until the payment is fully refunded; confirmed withdrawal ends entitlement immediately.

A rejected delivery never advances the sequence and does not consume its effect: later deliveries of that contract stay pending until the central service sends a corrected redelivery for the same sequence under a new `delivery_id`, which applies and releases the successors. A rejection is therefore an operator alarm (the row, its `reason` and the pending successors are visible in `PaymentDelivery`), never a silent skip. A second contract for a project that already has a blocking one is rejected as `contract_binding` under the subject lock and recorded; it cannot raise or loop.

Activation gate: before an app switches to the published catalogue, `python manage.py billing_check_catalogue` must succeed. It is read-only: the accepted snapshots validate and every price has its identity. The system check stays free of database queries (it runs before `migrate`); snapshots are also validated when accepted and at every configuration load.

Synthetic examples: a retry of purchase `purchase-1` after timeout sends the same body and returns the existing `provider_ref`; changing its currency returns `idempotency_key_reused`. Delivery `delivery-1` with sequence 1 and kind `payment_confirmed` may be delivered twice; the second application has no additional effect. Sequence 3 arriving before 2 stays pending until the gap is resolved. An unknown checkout outcome remains open, with no entitlement until a verified delivery arrives.

Participating apps register `billing_pull_payments` in their `SCHEDULED_COMMANDS` for bounded catch-up. The command reports counts and treats central unavailability as a retryable outage. Returns trigger one bounded pull and report local state; reconciliation queries expired open attempts without granting credit from status.

For example, HTTP 409 with `{"code":"amount_exceeds_refundable"}` marks the local withdrawal
`refused` with that code. It is final and changes neither access nor credits. BCO checks the
purchase binding, currency and remaining refundable amount against the app's calculation.
Only HTTP 409 or 422 with a stable code is final. A timeout, transport failure, 5xx,
401, 403, 408, 429, any other 4xx, or a response without a stable code leaves the
identical request pending. For example, a coded 400 is retried with the same key and body.
Codes are ASCII identifiers of at most 128 characters starting with a letter and containing
letters, digits, underscores, dots or hyphens.

Central withdrawal declarations retain their receipt time and the original local calculation. The
stored request starts `pending`, with its idempotency key and calculation fixed before BCO is
called. An outage or unknown outcome leaves it pending for the next pull or reconciliation using
the same key; an accepted execution is `requested` and is not resent. Only a verified
`withdrawal_confirmed` delivery changes it to `confirmed` and ends local access and installments.
The declaration remains valid after refusal, retaining its receipt time and original calculation;
the user sees the refusal code and cannot submit another declaration for that purchase. An operator
can run `billing_resubmit_withdrawal <reference> <calculation-json>` with a corrected calculation.
It preserves the original calculation and refusal history and creates a fresh idempotency key;
unknown outcomes retry the corrected request unchanged. A matching confirmed withdrawal or refund
stops further retries, including when it arrives after refusal or resubmission.
Extraordinary termination requiring an immediate or dated termination is refused with
`central_contract_requires_bco`, because the central API has no such operation; ordinary
term-end cancellation uses BCO.


## Central token prices

An enrolled app can run `sync_ai_prices` to pull its cost policy from
`/api/ai-policy/cost-policy/enrollment/`. Configure the existing enrollment transport
and `DCM_AI_POLICY_APP_ID` (or `DCM_BILLING_APP`; if both are set they must agree).
Apply billing migration `0023_central_token_prices` before importing. The command
sends its independently persisted revision and canonical content identity on every
pull. Invalid content, identity conflicts, regressed policy or tariff revisions,
and price changes without a higher tariff revision leave the snapshot unchanged.
Removed models retain tariff revision history. Token entries require USD input
and output rates; omitted cache rates use the input rate. Central rows have no tiers.

Pricing reads the last imported snapshot on each call, falling back to the existing
table for unlisted models or absent snapshots. Application table wrappers continue
to supply their own duration routes. Cost records identify the pricing basis;
metering reservations pin it with the rates and retain central policy and tariff
revisions through settlement. Schedule the command in the consuming app at least
hourly to adopt provider price changes within an hour; scheduling is app-owned.

## Managed effective billing

A trusted server stores group and account rules with `store_billing_snapshot(app, scope_type, scope_key, revision, revoked, payload)`. Revisions are positive, monotonic per scope; identical replays are idempotent and revocations are retained as tombstones. An account scope key is the local user primary key. A synthetic fixture is a `user` group with `{"monthly_tokens": 100, "monthly_chf": 500, "request_chf": 20, "purchase_allowed": true}` and an account rule `{"group": "user"}`. Limits are integers, CHF limits in minor units; null personal limits inherit and zero is an explicit limit. Caps narrow limits. Aware ISO expiry is exclusive.

Configure `DCM_BILLING_APP` and the trusted `DCM_BILLING_PLAN_FEATURES(app, plan)` callable to opt in. The optional `DCM_BILLING_OPERATOR_ATTESTATION(app, user)` must return exactly `True` for an active user; operator rules require explicit monthly and per-request CHF limits. The underlying user plan comes from a current subscription, then active team seat or owned package, otherwise `free`; a temporary group plan does not replace that agreement. Purchased credits remain on their account and do not grant feature access. The monthly token allowance covers usage without creating ledger credits. It is measured against the current month’s settled unreversed usage and open holds, including usage before a role change. Reservations record the covered amount; settlement charges purchased credits only for the remainder, and reversal releases the corresponding usage. Purchases remain usable when the allowance is exhausted, subject to the CHF limits. Revoked account rules fall back to User benefits with purchase denied. Central checkout requires explicit current purchase authorization even without the feature mapper. Team-account metering retains its separate legacy policy and never inherits a person's policy.

During a privilege, paid features remain available alongside the assigned features. The higher allowance and cost limits apply within mandatory caps. Expiry removes the temporary benefits. An active legacy free grant contributes the features mapped to `free`.

Operator and personal usage have separate monthly totals. Each hold and settlement counts in the capacity in which it was reserved. Switching roles preserves both totals. Operator usage leaves the personal allowance, CHF limits and purchased balance untouched.

Authenticated `GET <prefix>/me/` adds `effective` only when managed resolution succeeds. It includes the group, plan, feature keys, monthly token allowance, monthly and per-request CHF limits, warning, purchase permission, expiry and reason. Unmanaged responses retain their existing shape. This response does not alter app masking decisions.
