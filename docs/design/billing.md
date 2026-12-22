# Shared billing contract

`django_core_micha.billing` is opt-in. An application installs the app and mounts `billing.urls` at its chosen API prefix; applications that do not install it receive no billing tables or routes. bigler-consult is the seller and uses one Stripe account with Managed Payments. Stripe Checkout and the Stripe customer portal are the only payment flows in this contract.

## Team project billing

This section describes the legacy team packages (`TeamPackage`, seats and the binding request/confirm flow). Teams bought on the central purchase path work differently: see "Purchased teams" below.

Set `DCM_BILLING_TEAM_CONTEXT(request)` to an app callable. Resolve the authenticated project and current local membership server-side. Return `None` only for a personal context. For team work return a `billing.team_billing.TeamContext` with the app key, team UUID, authenticated member ID, active membership, package ID and local revision. Represent missing bindings with absent IDs and conflicting bindings with `ambiguous=True`. Never copy authorization, price, limits or membership from the browser. Without this integration legacy checkout remains available and creates no eligible project binding.

Checkout requires verified team authority. The central beneficiary is `{"type":"team","id":"<team UUID>"}`, separate from the payer. The accepted purchase reference, environment, price and contract identify the package. The stored term revision versions paid terms independently of the local binding. Only a verified purchase funds a package. Neither a seat nor the return URL grants spending rights.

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

The account route `portal/` was removed (DCM-BILL-28).

Object purchases use a dedicated Stripe customer per checkout attempt. Applications can call `billing.object_portal.create_object_portal(user=..., subscription_id=..., return_url=...)` with a trusted return URL to obtain a portal URL for the authenticated payer, including after project membership ends. The helper rejects another user and purchases whose customer isolation cannot be established. Its portal permits payment method and invoice access; subscription changes and cancellation are disabled. Legacy object records without an isolated customer fail closed and require a separate migration or operator resolution.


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

An active, trialing, or past-due personal subscription grants access through its unexpired period, as does an `active` or `cancel_scheduled` central `personal_monthly` purchase and a running trial. A running `team_monthly` purchase grants access to the team's payer and accepted members. A seat grants access while its package is active. Non-revoked operator-granted free access grants access without an end date. When no access remains the state is `read_only` (`ends_at` is the latest ended subscription/package/seat/free-access event, or null if the person never had access). Operator decision 2026-10-16: nothing is deleted automatically; there is no deletion date, no deletion notice and no state `none`; the app keeps export and download available. A later deletion policy is a separate decision.

The core offers no routes to manage the seats of a legacy team package; existing seat rows keep their effect, and a `state=pending, active=False` row grants nothing and is never billable. Operator commands `billing_grant_free_access <user-id|email> --reason ...` and `billing_revoke_free_access` grant and revoke free access. `billing_expire_tokens` closes expired grants.

Token balances use an append-only ledger. Term grants expire at term end; a period-specific reference prevents duplicate grants across checkout, subscription events, invoice events, and reconciliation. Purchases have no expiry while the owner has access. `debit_tokens(owner, amount, *, purpose, reference)` defaults to `precedence="expiration_first"`: it locks the owner's account and eligible credits, then consumes credits by `expires_at` ascending (no expiry last), `created_at`, and `pk`. The opt-in `precedence="trial_first"` consumes only grant entries with `purpose="trial"` before every other eligible credit, then applies that same expiry, creation-time, and identity ordering within each group. Other credit kinds, including time-limited grants such as benefit-code grants, keep their existing relative order. Consumers must explicitly pass `precedence="trial_first"` on every debit path that should spend trial grants first; omission retains expiration-first behavior. Unknown precedence values raise `ValueError` before creating an account. Insufficient balances leave credits and the debit ledger unchanged; retries with the same reference and amount return the original debit, while reusing a reference with a different amount raises `ValueError`. Account locking, account isolation, and team-pool isolation apply to either order. Expired credits are not spendable even before the expiry command runs. `tokens_for(rate_name, units)` multiplies integer units by the declared rate.

## EU/EEA consumer withdrawal

`DCM_BILLING_WITHDRAWAL_ENABLED` defaults to `True`; setting it to false makes all purchases ineligible with `withdrawal_disabled`. A purchase is eligible while active, at most 14 days old (inclusive), billed to a country in the EU/EEA list below, and without a business tax ID in Checkout. Switzerland and business purchases are excluded. The list is Austria, Belgium, Bulgaria, Croatia, Cyprus, Czechia, Denmark, Estonia, Finland, France, Germany, Greece, Hungary, Ireland, Italy, Latvia, Lithuania, Luxembourg, Malta, Netherlands, Poland, Portugal, Romania, Slovakia, Slovenia, Spain, Sweden, Iceland, Liechtenstein, and Norway.

The routes `withdrawal/...` were removed (DCM-BILL-28); withdrawals arrive as declarations (below).

Money is calculated in integer cents. For a time-based purchase, used time is whole days from term start rounded up and capped at term length; the time share is rounded up to the next cent. Token usage is consumed tokens from the purchase's grant references divided by tokens granted, times the paid amount, also rounded up. The used amount is the larger share and the refund is paid amount less used amount, floored at zero. Token packages use only the token share. Example: on a 1,000-cent 10-day term, 2 days used costs 200 cents; if 30% of its tokens were consumed, the token share is 300 cents, so the refund is 700 cents. Expired remaining tokens do not count as consumed.

Execution locks the purchase and ends the associated subscription or team package, records token expiry ledger entries, then requests the proportional refund from Stripe with a stable idempotency key. A Stripe failure leaves the local withdrawal unmarked so the confirmation can be retried. Subscription cancellation may already have reached Stripe; retries accept an already-canceled or missing subscription. A withdrawal email includes the date, plan, amount, calculation and original-payment-method timing; an email transport error is logged by exception class and does not reverse the withdrawal. Subscription events cannot reactivate a withdrawn purchase.

**Completing a withdrawal from Stripe's refund event (DCM-BILL-4).** The refund is created with the metadata `dcm_withdrawal` = `dcm-withdrawal:<app>:<purchase id>` (also its idempotency key), `app` and `purchase_id`. Ending the access, expiring the purchase's remaining tokens, marking the purchase `withdrawn` and registering the confirmation e-mail is ONE routine (`withdrawal.complete_withdrawal`) that locks the purchase row, re-reads the status under the lock and does nothing unless the purchase is still `active`. A declared withdrawal calls it right after `Refund.create`; the webhook and `billing_reconcile` call it for a refund event. So if the server crashes after Stripe accepted the refund but before the local commit, the refund event completes the withdrawal without any action by the person; whichever path runs second finds the purchase withdrawn (one stored result, one e-mail, one set of ledger rows). A refund counts as a withdrawal only if its `metadata.dcm_withdrawal` (or, for the refund events of refunds created by 3.5.0 to 3.6.0 before the metadata key existed, the idempotency key of the request that created it, carried by the event) is the key of an ACTIVE purchase of this app, its status is `succeeded`, its payment intent equals the purchase's, its currency equals the purchase's and its amount is an integer between 1 and the amount paid; manual refunds in the Stripe dashboard and disputes never match and keep being recorded as no-ops. Handled events: `refund.created`, `refund.updated` (the event object is the refund) and `charge.refunded` (only when an active purchase has the charge's payment intent: the charge's refunds are then listed from the API). The Stripe webhook endpoint of each app must subscribe at least `refund.created` and `refund.updated`. `billing_reconcile` additionally lists the refunds since `--since` and completes pending withdrawals, so a missed webhook is repaired. Such an older refund is therefore completed from its `refund.created`/`refund.updated` event (also through `billing_reconcile`'s event pass), but not from `charge.refunded` or the refund list, which carry no request key.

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
| `GET operator/declarations/` | operator guard | Queue of declarations needing review and overdue refunds; no Stripe ids. |

**Cancellation.** The effective date is the current period end (the initial term end during the first year, the monthly period end afterwards) or, for a later requested date, the first period end on or after it. During the first year the schedule is cut to phase 1 with `end_behavior: cancel`, so the continuation never starts; afterwards the subscription gets `cancel_at_period_end`. A later date stays `scheduled` and is applied by `billing_process_declarations` once it is the current period end. Access stays until the effective date. Packages do not renew: their cancellation is recorded as effective at the package end.

## Full-refund withdrawal policy (DCM-BILL-8)

For contracts with `withdrawal_policy: full` the deadline is 14 days from the later of contract start and legal-information delivery (`info_delivered_at`, set when the checkout carried the terms version), and 12 months plus 14 days from the start when there is no delivery evidence. Renewal invoices open no new window. The EU/EEA billing country remains the consumer-law gate; a business tax id alone sets the consumer status to `unknown` and sends the declaration to review instead of refusing it. Ineligible or doubtful withdrawals are stored and reviewed, never discarded.

A valid withdrawal, in separately committed steps: stop future charges (cancel the subscription, release or cancel the schedule), revoke the remaining grants attributable to the contract, then create one `Refund` per contract payment with a remaining refundable amount (amount paid minus what the charge already shows as refunded). Each row fixes its amount and its idempotency key `dcm-refund:<app>:<refund id>` before Stripe is called, so a retry after a timeout repeats the same request. Refund events find their row by `metadata.dcm_refund` or the request's idempotency key and are checked against app, currency, payment intent and amount. A refund is `succeeded` only on Stripe's word; `pending`, `requested`, `requires_action` and `failed` are shown as such. Every refund is due 14 days after the declaration's receipt; overdue ones are counted in `operator/overview/` (`refunds_overdue`, `declarations_needing_review`).

The account routes `contracts/...` and `withdrawal/...` were removed (DCM-BILL-28).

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
- `billing_sync_purchases`: apply the central purchase states and send the declared features; register it in `SCHEDULED_COMMANDS`.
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

An FX snapshot (`FxRateSnapshot`) is a USD-base quote containing `provider`,
`base`, `quote_date`, UTC `published_at` and `effective_at`, `rates` as decimal
strings and a positive `revision`, with a content identity of the normalized
payload. CHF per USD is `rates.CHF`; CHF per EUR is `rates.CHF / rates.EUR` from
the same snapshot. CHF needs no snapshot. `pin_fx_snapshot` uses the latest
already-effective quote through 72 hours after publication; stale, missing,
partial, future or unsupported quotes block foreign reservations. The former
push acceptor `accept_fx_snapshot` is removed; this package no longer has a
delivery path for new quotes.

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

An app can opt into published offers with `catalogue: published` in `billing.yaml`, replacing the legacy `currency` and `plans` keys. Published snapshots define CHF and optional fixed EUR prices per term; no accepted snapshot means no offers. The former acceptor `accept_validated_catalogue_snapshot` is removed; the catalogue content comes with the app configuration state (DCM-BILL-28).
## Published catalogues and installments

An app opts in with `app: <app-key>`, `catalogue: published`, and `token_rates` in its YAML; legacy `currency` and `plans` cannot be combined with this mode. The former acceptor `accept_validated_catalogue_snapshot` is removed (the delivery path is DCM-BILL-28's). Each scope (`offers` for subscriptions, `packages` for team and token packages) has a positive externally supplied revision and content shaped as `{"offers": [...]}`. An offer has `key`, `kind`, `name`, `tax_code`, and `prices`; optional `available` is boolean. Subscription prices use `month` and/or `year`; team and token packages use `once`. Team packages also specify `seats`, `term_months` and optionally `token_allowance`; token packages specify `tokens`. Subscriptions may specify `token_allowance` for the monthly term and must specify `monthly_allowance` for an annual term. Each price map contains positive integer minor units under `chf` and optionally an independently fixed `eur`. Missing EUR is unavailable; no conversion or zero-price fallback occurs. Quantities do not depend on currency.

Recurring team offers use a distinct `team_subscription` kind in `offers`, with positive integer `seats` and explicit positive integer `monthly_allowance`, and `month` and/or `year` prices. They have neither `term_months` nor a one-off `token_allowance`. The existing `team_package` stays in `packages` with its one-time terms. The app-facing `/billing/me` plan list includes recurring team offers only when the reader opts in with `team_subscriptions=1`; each projected term includes `interval`, `seats`, `credit_per_month`, `prices` and `offer_revision`. The allowance is the same explicit monthly amount for either term, never a division of the annual price or grant. For example, `team_5` revision 7 can specify five seats, `monthly_allowance: 10000`, monthly CHF 12000 / EUR 11000 and annual CHF 120000 / EUR 110000 (minor units). Its annual CHF reference uses the existing SHA-256 derivation over UTF-8 `maana|team_5|year|chf|7|120000`.

The latest accepted revision is retained independently per app and scope. An identical replay is idempotent; lower revisions and conflicting equal revisions are rejected. No missing revision is minted locally. BCO owns the restore procedure and must preserve and redeliver the latest accepted values across a staging restore.

### Recurring team API (DCM-BILL-22)

Authenticated GET `me/?team_subscriptions=1` requests the extended representation. Only a server-verified team context can return top-level `team_subscription` and recurring entries in `plans`. The host supplies the team display name (for example Team Nord). The query flag grants no rights. Require current membership, administration and purchase permission for checkout. Recheck app, environment, team and binding on every operation. Missing fields mean unavailable.

Synthetic eligible state for maana (other response fields omitted)

```json
{"team_subscription":{"team_uuid":"11111111-1111-4111-8111-111111111111","can_purchase":true,"pending":false,"contract":null},"plans":[{"kind":"team_subscription","key":"team_5","name":"Team 5","interval":"year","seats":5,"credit_per_month":10000,"prices":{"chf":120000,"eur":110000},"offer_revision":7}]}
```

Published team checkout, its portal and its cancellation were removed with the delivery path (DCM-BILL-28; team purchases are DCM-BILL-29). Existing state is still reported.

Synthetic paid state for the authorized payer

```json
{"team_subscription":{"team_uuid":"11111111-1111-4111-8111-111111111111","can_purchase":false,"pending":false,"contract":{"reference":"demo_team_5","plan_key":"team_5","interval":"year","currency":"chf","amount_cents":120000,"seats":5,"credit_per_month":10000,"current_period_start":"2026-01-31T00:00:00Z","current_period_end":"2027-01-31T00:00:00Z","renews":true,"cancel_at_period_end":false,"can_portal":true,"can_cancel":true}}}
```

Accepted catalogue snapshots keep immutable identities per revision, offer, term and currency, with the opaque reference stored in `PublishedPriceIdentity.price_ref`. Published sales are ignored on the Stripe webhook path. Activation gate for a published catalogue: `python manage.py billing_check_catalogue` (read-only) must succeed.

New annual subscriptions pay once per year and receive the stated monthly allowance in twelve windows. The first is due at paid term start; later boundaries add calendar months to that original UTC day and time, clamping short months. Credits expire at the next boundary or earlier entitlement loss. Webhook, delayed scheduler, access and reconciliation catch up idempotently; expired missed windows are recorded without spendable credits. Existing paid lump-sum annual terms retain their grant and cadence. The consuming app registers the catch-up command in its own settings, for example `SCHEDULED_COMMANDS = ["billing_issue_installments@60m"]`.

Cancellation at term end preserves paid windows. Purchased tokens survive cancellation and term end on their original account and app and may be spent on eligible free features. They require an explicit purchase; exhaustion creates no payment.


## Central purchases (DCM-BILL-28)

The central BCO payment path reads the current state of each purchase. There are no sequences, gap queue, overlap window, acknowledgements or rejected deliveries. It knows monthly subscriptions (`personal_monthly`), token packages (`token_package`) and a free trial (`trial`); cancellation happens inside the app. It does not depend on `billing.yaml` products.

**Configuration.** `BCO_PAYMENTS_URL`, `BCO_PAYMENTS_ENVIRONMENT` (`production`, `staging`, `local`, or `test`), `DCM_BILLING_APP` and `DCM_AI_POLICY_ENROLLMENT_CREDENTIAL`, the app's one credential for BCO. `BCO_PAYMENTS_TOKEN` and `DCM_BILLING_PLAN_FEATURES` were removed and are reported by the removed-settings check. HTTP is allowed only in local or test environments for loopback, localhost, .localhost, .test or single-label service hosts; all other hosts require TLS. The client sends bearer authentication and `X-BCO-App` and `X-BCO-Environment` headers, does not follow redirects, and uses a bounded timeout.

**Features.** `DCM_BILLING_FEATURES = [{"key": "chat", "label": "Chat"}]` declares the app's features. Every sync run sends the list with `PUT /api/app-config/features/` (body `{"features": [...]}`, also when unchanged; it uses the `DCM_AI_POLICY_BASE_URL` transport), without revision or acknowledgement. A feature key in a catalogue entry that the app no longer declares is ignored. An app that declares nothing is not feature-checked.

**Catalogue.** The `catalogue` of the app configuration state; an entry is `{id, kind, name, prices: {chf, usd, eur}, tokens, features, duration_days, max_members}`. Entries of other kinds are ignored.

**Purchase state.** `billing_sync_purchases` fetches the whole list with `GET /v1/purchases/` (`{purchases: [...]}`; each with `id`, `account_ref`, `product_id`, `kind`, `status`, `period_start`, `period_end`, `tokens_per_period`, `updated_at`) and applies each state idempotently. Status is `pending`, `active`, `cancel_scheduled`, `ended` or `refunded`. Register the command in `SCHEDULED_COMMANDS`, for example `SCHEDULED_COMMANDS = ["billing_sync_purchases@15m"]`. It also sends the features. Central unavailability is retried by the next run; a refused request or a purchase that could not be applied ends the command with an error.

- A `personal_monthly` purchase grants its tokens once per paid period and, while active, the features listed in its catalogue entry. These tokens expire at the end of the period they were granted for.
- A `token_package` grants its tokens once; they never expire.
- A refund ends access and removes the remaining tokens of that purchase.
- A `team_monthly` purchase creates the payer's team, also when it includes no tokens, and grants its tokens to the team pool once per paid period; see "Purchased teams".
- Spending uses the tokens that expire first.

**Trial.** Free, without payment details and without a BCO call. It can be activated once per account and app, and that record survives the trial's end. While active it gives the features listed in its entry; its tokens expire at the end of the trial.

**Groups.** `privileged` and `operator` users hold every declared feature while the group holds. A plain user holds exactly the features of the active subscription, the active trial and the running team purchase of their team.

**App API** (all for the signed-in user; `401 {"detail":"authentication_required"}` otherwise; CSRF on every POST; `no-store`):

| Endpoint | Request | Response |
| --- | --- | --- |
| `GET me/` | | Adds `usage_state`, `balance`, `purchases` (`id`, `kind`, `status`, `period_end`, `product_id`), `trial` (`{"state": "available" or "used"}` or `{"state": "active", "ends_at", "tokens_remaining"}`), `catalogue` (`id`, `kind`, `name`, `prices`, `tokens`, `features`, `duration_days`) and `price_card` (`{model_id: card}`). |
| `POST checkout/` | `product_id`, `currency` (`chf`, `usd`, `eur`), optional `locale` (`de`, `en`, `fr`; default the active language, else `de`) | `{"url", "attempt"}`, the attempt with its `reference`. A checkout the user left unpaid is repeated with the same reference (same product, currency, locale); a running `personal_monthly` is never repeated. Errors: 400 `invalid_currency`, `unknown_product`, `invalid_locale`; 403 `purchase_not_allowed`; 409 `already_subscribed` (before any BCO call), `already_in_team` (a team product while in a team) or the BCO code; 502 `payments_unavailable`. |
| `GET checkout/attempts/<reference>/` | | `paid` once a purchase of the attempt's product, created after the attempt, is active; else `expired` after `expires_at` (BCO sends none: 24 hours after the start), else the stored status. At most one sync per attempt in 10 seconds. |
| `POST trial/` | | The trial state. Errors: 403 `purchase_not_allowed`; 404 `no_trial`; 409 `trial_already_used`. |
| `POST purchases/<id>/cancel/`, `.../resume/` | | The purchase row. Errors: 404 `purchase_not_found` (also for another user's purchase); the BCO code and status (409); 502 `payments_unavailable`. |

**BCO calls.** `POST /v1/checkouts` takes `purchase_ref` (the idempotency key), `product_id`, `account_ref`, `currency`, `locale` and `return_context`, answers `provider_ref`, `url` and `expires_at` (null today), and `409 already_subscribed`; the same `purchase_ref` with the same body returns the same session until it ends, then `409 payments_refused`; a second pending purchase of the account is `409 payments_refused`. `return_context` `app` must be registered in BCO for each app and environment. `POST /v1/purchases/<id>/cancel` (cancels at the end of the period) and `/resume` (while the period runs) return the new purchase state; a refused request returns 409 with a code.

The routes `contracts/...`, `withdrawal/...` and `portal/` were removed. Contracts sold through the former delivery path cannot be cancelled or withdrawn here; such a declaration is stored for operator review with `central_contract_requires_bco`.

## Purchased teams (DCM-BILL-29)

One person pays a `team_monthly` purchase (the payer), invites members by e-mail and binds app projects to the team. A person is in at most one live team, as its payer or as a member. The catalogue's `max_members` caps the payer, the members and the pending invitations together. The pool holds the tokens of the paid period; they expire with it. An ended or refunded purchase empties the pool and dissolves the team with its memberships, bindings and pending invitations; the ledger stays, and a dissolved team is never revived. The rules live in `billing.team_service`.

A project is identified by an opaque reference of the app (not empty, up to 200 characters, no leading or trailing blanks, no `NUL` and no comma, because `team/sources/` separates references by commas; binding, unbinding and asking refuse anything else with `invalid_project`). The app attests the reference of the project it is working in; never take it unchecked from a client.

### Which tokens pay

The app passes the project reference to the guard: `ai_guard.reserve(user, reference=..., ..., team="<project_ref>")`. The core decides from the user's membership and the team's bindings.

| Situation | Source |
| --- | --- |
| Member or payer in a bound project, the pool covers the call | Team pool: mode `pool`, `pool_team_id` set |
| The same, the pool cannot cover the call | Own tokens: mode `tokens`, `pool_fallback` true |
| Any other project, or not in the team that bound it | Own tokens: mode `tokens`, `pool_fallback` false |
| `privileged` or `operator`, or an app that does not sell | No tokens: mode `free`, monthly cap |

One call has one source and is never split. With neither enough pool nor own tokens the call is denied `insufficient_tokens`. The app reads `pool_fallback` from the returned reservation to show a notice. The only per-person limit of a member is the group cap; there are no per-member ceilings.

The pool covers a call when its token maximum fits the pool balance minus the open pool reservations. A hold is only the reservation row; `release` frees it. `settle` debits the pool the reservation was made against, at most its balance, with the ledger reference `ai-guard:<reference>`, also when the member has left or the team has dissolved since; a shortfall is recorded in `overrun_tokens`. A reference reused with another project is refused `ai_guard_reference_reused`.

A `TeamContext` passed as `team` keeps the legacy route; `None` is the own-tokens path.

### App API

All routes need a signed-in user (`401 {"detail":"authentication_required"}`), enforce CSRF on every mutation, answer `Cache-Control: no-store` and refuse with `{"detail": <code>}`.

| Endpoint | Who | Request | Response |
| --- | --- | --- | --- |
| `GET team/` | anyone | | `{"team": null or {...}, "invitations": [...]}`, see below |
| `POST team/invitations/` | payer | `{"email": <string>}` (required) | 202 `{"status":"invited"}`. 400 `invalid_email`; 409 `team_full`; 403 `not_team_payer` |
| `DELETE team/invitations/<id>/` | payer | | 200 `{"status":"withdrawn"}`. 403 `not_team_payer` (also for an id that is not of the payer's team); 410 `invitation_gone` (no longer pending) |
| `POST team/invitations/<id>/accept/` | addressee | | 200 `{"status":"accepted"}`. 403 `not_invited`; 410 `invitation_gone`; 409 `already_in_team`, `team_full` |
| `POST team/invitations/<id>/decline/` | addressee | | 200 `{"status":"declined"}`. 403 `not_invited`; 410 `invitation_gone` |
| `DELETE team/members/<user_id>/` | payer | | 200 `{"status":"removed"}`. 403 `not_team_payer`; 404 `unknown_member` (the payer or a non-member) |
| `POST team/leave/` | member | | 200 `{"status":"left"}`. 403 `not_team_member` (also for the payer) |
| `PUT team/bindings/<project_ref>/` | payer | | 200 `{"project_ref":...,"bound":true}`, idempotent. 400 `invalid_project`; 403 `not_team_payer` |
| `DELETE team/bindings/<project_ref>/` | payer | | 200 `{"project_ref":...,"bound":false}`, also when it was not bound. Same errors |
| `GET team/sources/?projects=<ref>,...` | anyone | at most 100 references | `{"sources": {"<ref>": {"source", "balance"}}}`. 400 `invalid_project`, `too_many_projects` |

`team` in `GET team/` is, for the payer, `{"role":"payer","name","payer_name","pool_balance","max_members","members":[{"user_id","name","email"}],"invitations":[{"id","email","created_at"}],"projects":[<ref>]}` with the pending invitations of the team; for a member `{"role":"member","name","payer_name","pool_balance","projects":[<ref>]}`. A member's `email` is the address they were invited under and have verified, never the account's primary address, and null when none matches. `max_members` is null when the current catalogue no longer states it. The top-level `invitations` are the pending invitations to the caller's verified addresses: `{"id","team_name","payer_name","can_accept"}`; `can_accept` is false while the person is in a team or about to pay their own, and when the team no longer has room. `payer_name` is the payer's full name, else their e-mail, else their username.

An invitation answers the same for every well-formed address, whoever holds it; only a full team of the payer differs. An address that the payer or a member has verified creates no invitation and no mail and takes no place. The person with an account under that verified address answers it in the app. The invitation mail goes only to an address an active account has verified, is sent detached from the request and at most once per team and address per 24 hours.

`team/sources/` names for the signed-in user which tokens a call in each project is paid from: `team_pool` with the pool balance (member or payer, bound project, pool balance above zero), `own_account` with `null` (groups that pay no tokens), otherwise `own_tokens` with the own balance. It matches the guard when the pool is empty or large enough. With a partly used pool it shows `team_pool`, and a call larger than what is left (after open reservations) falls back at reserve and is marked `pool_fallback`.


## Token prices

Token prices come from the price card of the app's current AI configuration state
(`ai_policy.ai_guard.price_card(model)`: `usd_per_million_input`,
`usd_per_million_output` and the token equivalents). The former `sync_ai_prices`
command and its revisioned cost policy are removed; keep the state fresh with
`sync_ai_policy`. Billing migration `0026_drop_central_snapshots` drops the old
tables. Token entries require USD input and output rates; cache rates use the input
rate of the card. Central rows have no tiers.

Pricing reads the current state on each call, falling back to the existing table for
unlisted models or an absent state. Application table wrappers continue to supply
their own duration routes. Cost records identify the pricing basis (`source` and the
card); a replay of a recorded call after a price refresh keeps the recorded cost and
is not a conflict. Reservations pin the rates they were made with through settlement.

## Effective billing after the configuration state

The billing rule snapshots (`store_billing_snapshot`, `BillingRuleSnapshot`), the operator
attestation and the monthly token allowance are removed. `resolve_effective_billing` and
`require_purchase_permission` stay with their public surface: the group comes from
`ai_policy.groups.group_for`, all limits are `None`, `purchase_allowed` is true for every
group except `operator`, and `internal_usage` is true only for `operator`. The group, the monthly
USD cap and the release come from the configuration state through `ai_policy.ai_guard`.

`GET <prefix>/me/` returns an `effective` block (group, features, null limits) once the app declares features. The plan is the product of the active central subscription, else of the active trial, else the legacy plan, else `free`; features follow "Central purchases" above.
