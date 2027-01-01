# Shared billing contract

`django_core_micha.billing` is opt-in. An application installs the app and mounts `billing.urls` at its chosen API prefix; applications that do not install it receive no billing tables or routes. Payments run through the central BCO payment service: the core starts a checkout there, reads the current state of each purchase and applies it locally. The core has no payment provider integration and no webhook of its own.

The paid product kinds are a personal monthly subscription (`personal_monthly`), a team subscription with one payer (`team_monthly`) and token packages (`token_package`); there is also a free trial (`trial`). Cancellation happens inside the app.

## Configuration

Settings are read with `getattr(settings, name, default)`.

| Setting | Purpose |
| --- | --- |
| `DCM_AI_PAID` | Whether people pay for AI in this app: `True` or `False` (default), see "Paid and free apps". |
| `DCM_BILLING_APP` | The application key. Purchases, trials, checkout attempts and cost records are scoped by it. |
| `DCM_BILLING_FEATURES` | The app's features as `[{"key": "chat", "label": "Chat"}]` (see "Central purchases"). Unset means that nothing is declared; a set but unusable value is the system check error `dcm_billing.E006`. |
| `DCM_BILLING_REPORT_TOKEN_SHA256` | A list of lowercase SHA-256 hex digests of the bearer tokens accepted by the cost report. Empty by default. |
| `DCM_BILLING_HOLD_SECONDS` | Lifetime of a metering hold before reconciliation marks it uncertain (default 3600). |
| `BCO_PAYMENTS_URL` | Base URL of the central payment service. |
| `BCO_PAYMENTS_ENVIRONMENT` | `production`, `staging`, `local` or `test`. |
| `DCM_AI_POLICY_ENROLLMENT_CREDENTIAL` | The app's one credential for BCO, used for payments too. |

Outside `ENV_TYPE` `local` and `test`, a missing payment URL or credential or an invalid environment is the system check error `dcm_billing.E005`. HTTP is allowed only in local or test environments for loopback, localhost, `.localhost`, `.test` or single-label service hosts; all other hosts require TLS. The client sends bearer authentication and `X-BCO-App` and `X-BCO-Environment` headers, does not follow redirects and uses a bounded timeout. Secret values must not be logged or returned.

The same connection and client serve the payments of an app's own orders (`django_core_micha.shop`, below `v1/shop-payments`, see `shop.md`). That module does not need this app and checks the connection itself (`dcm_shop.E003`).

The following settings are not supported. Each one still set fails the system check `dcm_ai_policy.E001` (the entries of `REMOVED_SETTINGS` in `ai_policy/checks.py` tagged `DCM-BILL-30`): `DCM_BILLING_FILE`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `DCM_BILLING_AUTOMATIC_TAX`, `DCM_BILLING_SUCCESS_URL`, `DCM_BILLING_CANCEL_URL`, `DCM_BILLING_CHECKOUT_CONTEXTS`, `DCM_BILLING_TEAM_CONTEXT`, `DCM_BILLING_PORTAL_RETURN_URL`, `DCM_BILLING_WITHDRAWAL_ENABLED`, `DCM_BILLING_DECLARATION_CONFIRM_URL`, `DCM_BILLING_CANCELLATION_URL`, `DCM_BILLING_REMINDER_ENABLED` and `DCM_BILLING_REMINDER_LANGUAGE_FALLBACK`. The check is registered by `ai_policy`, so it runs only where that app is installed and `manage.py check` runs.

## Paid and free apps

Whether an app sells is its own declaration `DCM_AI_PAID`, never a consequence of the catalogue. It is written into the app's settings, the same in staging and production, and is not an environment variable. The system check `dcm_ai_policy.E002` refuses a paid app without the billing app and `dcm_ai_policy.E003` a value that is neither `True` nor `False`; a process that runs without the checks treats such a value as paid.

| | Paid app (`True`) | Free app (`False` or unset) |
| --- | --- | --- |
| Who pays a call | A person of the group `user` with tokens, also while the catalogue is empty (`insufficient_tokens`, never free) | Nobody; the group's monthly cap applies |
| Features of a `user` | Those of the subscription, team or trial | Every declared feature |
| `access` of a `user` | By subscription, team or trial | `active`, source `free`, no end |
| `catalogue` of `me/` | The entries of the configuration state | Empty |
| `checkout/`, `trial/` | As described below | Refused: `purchase_not_allowed`, or `unknown_product` for a product the catalogue does not hold |
| `purchases/<id>/cancel/`, `purchases/<id>/resume/` | As described below | A running subscription can be cancelled; `resume/` is refused: `purchase_not_allowed` |
| `effective.purchase_allowed` | True except for `operator` | False |

`privileged` and `operator` users pay nothing in both. The served flag, the released models, the caps and masking apply in both.

A change from paid to free loses nothing: purchases are still synchronised and listed, a running subscription can be cancelled (and a scheduled cancellation taken back), teams keep their members and bindings, and tokens stay on the account and the team pool without being used. They still expire as before. The operator's account list of a free app shows every account with source `free`, but its `plan_key` and `term_ends_at` still name a running subscription, team or trial, so the operator sees who is still being charged.

The declaration does not reach the metering functions an app calls itself (`billing.metering.reserve_ai_cost`, `reserve_ai_duration`), which debit tokens in either kind of app.

The rest of this contract describes a paid app where it speaks of buying or paying.

## Central purchases

**Catalogue.** The `catalogue` of the app configuration state; an entry is `{id, kind, name, prices: {chf, usd, eur}, tokens, features, duration_days, max_members}`; the `catalogue` of `me/` lists every entry with these fields, `max_members` being the team size of a `team_monthly` entry and null for the others. Entries of other kinds are ignored, as is a `team_monthly` entry without a positive whole `max_members`.

**Features.** `DCM_BILLING_FEATURES` declares the app's features. Every sync run sends the list with `PUT /api/app-config/features/` (body `{"features": [...]}`, also when unchanged; it uses the `DCM_AI_POLICY_BASE_URL` transport), without revision or acknowledgement. A feature key in a catalogue entry that the app does not declare is ignored. An app that declares nothing is not feature-checked.

**Purchase state.** `billing_sync_purchases` fetches the whole list with `GET /v1/purchases/` (`{purchases: [...]}`; each with `id`, `account_ref`, `product_id`, `kind`, `status`, `period_start`, `period_end`, `tokens_per_period`, `updated_at`, and for information `currency` (a three-letter code) and `amount_minor` (a non-negative integer), and `renewal_failed_at`) and applies each state idempotently. A missing or unusable `currency` or `amount_minor` is stored as null and never makes the item invalid; a refunded purchase still takes a price value it did not have. `renewal_failed_at` (ISO date-time with zone, or null) is when BCO reports that the renewal of a running subscription could not be collected; it is information only. A missing, unusable or naive value is stored as null and never makes the item invalid or keeps its state from being applied, so an older BCO without the field keeps working. It is stored from the list and from the answers of `cancel` and `resume`, returns to null when BCO reports null, and is always null for a token package and for a pending, ended or refunded purchase. The status stays `active` while a renewal is failed; there is no extra status. Status is `pending`, `active`, `cancel_scheduled`, `ended` or `refunded`. An item without a valid `updated_at` (ISO date-time with zone) is not applied and counts as invalid; a state older than the stored one is ignored and a refund is final. An item whose stored state matches and that has no period grant or team left to apply is not written again (it counts as applied), and the number of queries does not grow with such items. Register the command in `SCHEDULED_COMMANDS`, for example `SCHEDULED_COMMANDS = ["billing_sync_purchases@15m"]`. It also sends the features. Central unavailability is retried by the next run; a refused request, a purchase that could not be applied, an item of invalid shape or a feature declaration that did not arrive ends the command with an error.

- A `personal_monthly` purchase grants its tokens once per paid period and, while it gives access (see "Access and tokens"), the features listed in its catalogue entry. When these tokens expire is stated there too.
- A `token_package` grants its tokens once; they never expire.
- A refund ends access and removes the remaining tokens of that purchase, including those a reversed debit gave back from it before the refund; a reversal after the refund records them as not spendable. The one credit of an AI settlement reversal can hold tokens of several purchases: debits take those of the other purchases first, oldest debit first. A refund therefore removes the refunded share from what is left, a reversal withholds only what its debit took beyond the other tokens, and spending and reversing the kept rest later gives all of it back. Each removal has its own `expiry` ledger row, so the ledger's sum stays the balance.
- A `team_monthly` purchase creates the payer's team, also when it includes no tokens, and grants its tokens to the team pool once per paid period; see "Purchased teams".

**Trial.** Free, without payment details and without a BCO call. It can be activated once per account and app, and that record survives the trial's end. While active it gives the features listed in its entry; its tokens expire at the end of the trial.

**Groups.** `privileged` and `operator` users work without a purchase: `access` is `active` with source `free` and no end, and they hold every declared feature while the group holds. Withdrawing the group (or deactivating a superuser) returns the person to the purchase rules. A plain user holds exactly the features of the active subscription, the active trial and the running team purchase of their team.

**BCO calls.** `POST /v1/checkouts` takes `purchase_ref` (the idempotency key), `product_id`, `account_ref`, `currency`, `locale` and `return_context`, answers `provider_ref`, `url` and `expires_at` (null today), and `409 already_subscribed`; the same `purchase_ref` with the same body returns the same session until it ends, then `409 payments_refused`; a second pending purchase of the account is `409 payments_refused`. `POST /v1/checkouts/expire` takes `purchase_ref` and answers `{"status": "expired" | "complete" | "open"}`, 404 for a reference it does not hold, 409 refused and 503 when the outcome is unknown. `return_context` `app` must be registered in BCO for each app and environment. `POST /v1/purchases/<id>/cancel` (cancels at the end of the period; when the renewal of the subscription failed, BCO ends it at once and answers `ended` instead of `cancel_scheduled`) and `/resume` (while the period runs) return the new purchase state. The core takes the state over at once: access from the subscription ends, a new subscription can be started and the subscription no longer holds up the deletion of the own account. A full refund ends the subscription at BCO as well (state `refunded`).

## Access and tokens

**Renewal grace.** The payment provider bills a renewal about an hour after the period's end, and BCO reports the new period only once that invoice is paid. A subscription with status `active` therefore gives access until two days after its `period_end`; this covers everything it gives: access state, plan, features, team access of payer and members, the project's token source and the operator's overview. `cancel_scheduled` ends exactly at `period_end`, `ended` and `refunded` end at once, and trials end at their end. The monthly tokens of a period, personal and team, expire with that access: two days after `period_end` while `active`, at `period_end` once the state applied for the period is `cancel_scheduled` or `ended` (a cancellation taken back restores the two days). The next period is granted as soon as it arrives, and the older tokens are spent first. Every `period_end` and `ends_at` in a response stays the real date, so in the grace it lies in the past. The rule is `billing.services.access_end`. A failed renewal changes none of this: the state stays `active` and the two days of grace stay; `me/` shows it with `renewal_failed_at` and `access_until` (see `purchases` below).

**Access** is `active` through a `personal_monthly` purchase that gives access by this rule, through such a team purchase (payer and accepted members) or through a running trial. `access.source` is `subscription`, `team` or `trial`; with several, the one that ends last is named. Operators and privileged users are the exception: for them `access` is always `{status: "active", source: "free", ends_at: null}`, whatever they bought (see Groups). For everybody else, without any of them the state is `read_only`, `source` is null and `ends_at` is the latest end of an earlier personal subscription, trial or team access, else null. Team access ends for a member who leaves or is removed, and for payer and members when the team dissolves: at that moment while the period ran, else when it had stopped. The latest such end is kept once per person and app (`TeamAccessEnd`, removed with the account); an earlier end never overwrites a later one, and access ended before this rule has no record. Operator decision 2026-10-16: nothing is deleted automatically; there is no deletion date and no deletion notice, and the app keeps export and download available. A later deletion policy is a separate decision.

**Ledger.** Token balances use an append-only ledger. A period-specific reference prevents a second grant for the same paid period. Expired credits are not spendable even before `billing_expire_tokens` closes them.

`debit_tokens(owner, amount, *, purpose, reference)` defaults to `precedence="expiration_first"`: it locks the owner's account and eligible credits, then consumes credits by `expires_at` ascending (no expiry last), `created_at` and `pk`. The opt-in `precedence="trial_first"` consumes grant entries with `purpose="trial"` before every other eligible credit, then applies the same ordering within each group. Consumers must pass `precedence="trial_first"` on every debit path that should spend trial grants first. Unknown values raise `ValueError` before an account is created. An insufficient balance leaves credits and the debit ledger unchanged; a retry with the same reference and amount returns the original debit, and reusing a reference with a different amount raises `ValueError`. Account locking, account isolation and team-pool isolation apply to either order.

Apps can reverse an action debit after a provider fault with `reverse_debit(owner, reference=action_id, reason=...)`. Each portion goes back with the expiry of the credit it was taken from; a portion whose source has expired or whose purchase was refunded, and anything restored to the pool of a dissolved team, is recorded but not spendable, with a matching `expiry` row. A refund also removes what an AI settlement reversal gave back before it, and `reverse_ai_settlement` run after the refund records it as not spendable in the same way. One source writes `reversal:<action_id>`, several write `reversal-part:<action_id>:<source pk>`; repeated calls create nothing new. Unknown debits raise `ValueError("unknown_debit")` and an empty reason is rejected.

## App API

All paths are under the billing URL prefix. Except for `cost-report/` (bearer token) and the operator routes (their own guard, see below), every route is for the signed-in user and answers `401 {"detail":"authentication_required"}` otherwise. Every POST, PUT and DELETE enforces CSRF. A refusal is `{"detail": <code>}`.

### Account: `GET me/`

`no-store`.

| Key | Content |
| --- | --- |
| `access` | `{status, source, ends_at}`: `status` is `active` or `read_only`; `source` is `subscription`, `team`, `trial`, `free` (operators and privileged users, no end) or null; `ends_at` is an ISO timestamp or null. |
| `tokens` | `{balance, grants}`; each grant is `{source, origin, amount, remaining, expires_at}`, soonest expiry first. `source` is `plan` (a grant) or `package` (a purchase); `origin` is `package`, `plan` (subscription allowance), `trial` or `credit`. Only the user's own unexpired grant and purchase entries with a remainder are listed; restored amounts count in `balance` only. The team pool is not part of it. |
| `usage_state` | `{group, cap_usd, used_usd, remaining_usd, pays_with_tokens, resets_on}` of this month; null without the `ai_policy` app. `resets_on` is the first day of the next month as a calendar date (`YYYY-MM-DD`) in the server's `TIME_ZONE`, always present. |
| `balance` | The same number as `tokens.balance`. |
| `purchases` | The user's purchases of this app, newest first: `{id, kind, status, period_end, product_id, currency, amount_minor, refunded_at, renewal_failed_at, access_until}`; `currency` and `amount_minor` are null when BCO sent none, `refunded_at` is an ISO timestamp or null. `renewal_failed_at` is an ISO timestamp when BCO reports that the renewal could not be collected, else null (also for an older BCO). `access_until` is an ISO timestamp: until when this subscription gives access by the rule of "Renewal grace" (the end of the period, plus the two days of grace while `active`); it may lie in the past, and it is null for a token package and for a pending, ended or refunded purchase. Only the payer's own `purchases` carry the values; members of a team learn nothing about the payer's payment. |
| `trial` | `{"state": "available"}`, `{"state": "used"}` or `{"state": "active", "ends_at", "tokens_remaining"}`. |
| `catalogue` | Entries as `{id, kind, name, prices, tokens, features, duration_days}`. |
| `price_card` | `{model_id: card or null}` for the released models; empty without the `ai_policy` app. |
| `price_card_audio` | `{route: {usd_per_audio_second, tokens_per_audio_second}}` for every speech route with a price in the app configuration; `{}` without speech prices or without the `ai_policy` app. |
| `effective` | Only when features are declared: `{group, plan, features, monthly_tokens, monthly_chf, request_chf, warning, purchase_allowed, expires_at, reason}` (see "Effective billing"). |

The expiry line of the credit is `access.ends_at`, labelled by `access.source`. The expiry of one particular credit is `tokens.grants[].expires_at`, which can differ (a token package never expires).

### Purchases and trial

| Endpoint | Request | Response |
| --- | --- | --- |
| `POST checkout/` | `product_id` (required), `currency` (required: `chf`, `usd`, `eur`), `locale` (optional: `de`, `en`, `fr`; omitted means the active language, else `de`) | `{"url", "attempt"}`. No other request field is read. |
| `GET checkout/attempts/<reference>/` | | `{"url", "attempt"}`; `no-store`. |
| `POST trial/` | | The trial state, as in `me/`. |
| `POST purchases/<id>/cancel/`, `POST purchases/<id>/resume/` | | The purchase row, as in `me/`. |

`attempt` is `{reference, context, plan_key, status, created_at, expires_at}`; `plan_key` holds the product id and `context` is `app`. `url` is the checkout URL while the attempt is `open` and has a session, else null.

A checkout the user left unpaid is repeated with the same reference when product, currency and locale match; once BCO refuses that repeat, the old attempt is `expired` and a new reference follows. A running subscription of the same kind is never bought again.

**Restart.** A subscription checkout in another currency, language or product first ends every own unpaid checkout of the same kind with `POST /v1/checkouts/expire` (an attempt that lapsed locally is ended only when it lapsed within the last day and BCO still holds a purchase of the kind as pending), then syncs under the repeat limit below, and only then starts. A checkout found paid answers `already_subscribed`. When an end is not confirmed (BCO answers `open`, refuses or is unreachable, the sync does not run, or a pending purchase of the kind remains) the answer is `payments_unavailable`, no checkout starts, the attempt stays `open` and the same request can be repeated. A merely open checkout never answers `already_subscribed`. Errors of `checkout/`:

| Status | Code | When |
| --- | --- | --- |
| 400 | `plan_key_not_supported` | The body has `plan_key`. |
| 400 | `product_id_required` | The body is no JSON object or has no `product_id`. |
| 400 | `invalid_locale` | `locale` is present and not one of the three, including null. |
| 400 | `invalid_currency`, `unknown_product` | Unsupported currency; no sellable catalogue entry with a price in it. |
| 403 | `purchase_not_allowed` | The user's group may not purchase (`operator`). |
| 409 | `already_in_team` | A team product while the user is in a team. |
| 409 | `already_subscribed` | A running subscription of that kind, also one a repeat or restart finds paid. |
| 400, 404, 409, 422 | The BCO code | A business refusal of BCO; a new attempt is stored as `failed`. |
| 502 | `payments_unavailable` | BCO is unreachable, refuses the app itself or answers invalidly. The attempt stays `open`, and a repeat sends the same reference. Also: BCO refuses the repeat of an unpaid subscription checkout and the stored state could not be brought up to date (see below), so no new checkout starts, or the end of another open subscription checkout is not confirmed (see "Restart"). |

`GET checkout/attempts/<reference>/` answers 404 `attempt_not_found` for an unknown reference and for another user's or app's attempt. It reports `paid` once a purchase of the attempt's product, created after the attempt, is `active` or `cancel_scheduled`; else `expired` after `expires_at` (BCO sends none: 24 hours after the start); else the stored status. The return from the checkout is never evidence of payment, and an attempt grants no access on its own.

**Syncs triggered by requests.** Polls of open attempts trigger at most one full sync per app in 10 seconds, whatever the number of users and attempts; the sync applies everybody's purchases, so a polling page still sees its payment. The limit lives in the cache; when the cache fails, polls do not sync and the scheduled run does. When BCO refuses the repeat of an unpaid checkout, `checkout/` syncs under a limit of its own, which polls do not use: once per user and five times per app in 10 seconds; while the cache fails, each process keeps this count itself. After such a sync the old attempt is `expired` and a new checkout starts, or a subscription that turns out to be paid answers `already_subscribed`. Without one (the list is unavailable or refused, an item of this user could not be applied or has an invalid shape, or the limit is reached) the old attempt stays `open`: a subscription answers 502 `payments_unavailable` and the same repeat works once the list can be fetched and the user's items apply (an item that stays unusable keeps the answer until the attempt lapses); a token package starts a new checkout, and polling the old attempt still syncs.

`POST trial/` errors: 403 `purchase_not_allowed`; 404 `no_trial`; 409 `trial_already_used`.

`resume/` first stores `resume_requested_at` on the purchase (account row locked, then the purchase row, in a transaction that ends before the service call); an own account deletion refuses for 60 seconds after it (see `account-deletion.md`). `cancel/` and `resume/` errors: 403 `purchase_not_allowed` (`resume/` in a free app, whatever the id, see "Paid and free apps"); 404 `purchase_not_found` (also for another user's purchase); 400, 404, 409 or 422 with the BCO code; 502 `payments_unavailable`.

### Teams

See "Purchased teams" for the `team/...` routes.

### Cost report: `GET cost-report/?month=YYYY-MM`

Requires `Authorization: Bearer <token>` whose SHA-256 digest is listed in `DCM_BILLING_REPORT_TOKEN_SHA256`; a missing or wrong token is an empty 401. The month defaults to the current UTC month; an invalid one answers 400 `invalid_month`. It returns `app`, `month`, `calls`, `ai_cost_usd_micros`, `input_tokens`, `output_tokens`, `cache_tokens`, `audio_seconds`, `tokens_debited`, `by_model` and `by_purpose`, without user identifiers or e-mail addresses.

This report reads the billing app's cost records. Independently of it and of the billing app, `sync_ai_policy --watch` sends BCO the sums per paying account from the guard's reservations (see `assistant-chat.md`).

### Operator data

Operator means exactly the accounts allowed to use the shared Users tab (`can_view_users_admin`). The guard runs first for every method: anonymous 401 `authentication_required`, any other account 403 `forbidden`, an unsupported method by an operator 405 `method_not_allowed`. Every response is `no-store` and contains no purchase ids, ledger references, payloads or secrets.

- `GET operator/overview/?month=YYYY-MM` (default the current UTC month, invalid: 400 `invalid_month`) returns aggregates only, under the keys `app`, `month`, `accounts`, `tokens` and `ai_cost`.
  - `accounts` is `{active, by_source}` as of now, with `by_source = {"subscription": {<product_id>: n}, "team": n, "trial": n, "free": n}`; each person is counted once, under the source that ends last, and operators and privileged users under `free` whatever they bought.
  - `tokens` is `{granted, used, expired}` for the month; ledger rows tagged with another app are ignored.
  - `ai_cost` is `{calls, usd_micros, audio_seconds, by_model, by_purpose, usd_micros_per_used_token}` from this app's cost records; `by_model` is sorted by cost, and `usd_micros_per_used_token` is null when no token was used.
- `GET operator/accounts/?q=&page=&page_size=` lists people ordered by e-mail and returns `{count, page, page_size, results}`. A row is `{user_id, email, name, access, plan_key, term_ends_at, token_balance}`; `access` is as in `me/`, `plan_key` is the product id of the named source and, like `term_ends_at`, null when read-only or free. `q` (at most 100 characters, else 400 `invalid_query`) searches e-mail, names and username case-insensitively; `page` 1 to 10000 and `page_size` 1 to 100 (default 25), else 400 `invalid_page`.

## Operator commands

- `billing_sync_purchases`: apply the central purchase states and send the declared features; register it in `SCHEDULED_COMMANDS`.
- `billing_expire_tokens`: close expired token grants.

No Django admin registration is provided.

## Purchased teams

One person pays a `team_monthly` purchase (the payer), invites members by e-mail and binds app projects to the team. A person is in at most one live team, as its payer or as a member. The catalogue's `max_members` caps the payer, the members and the pending invitations together. The pool holds the tokens of the paid period; they expire as described under "Access and tokens". An ended or refunded purchase empties the pool and dissolves the team with its memberships, bindings and pending invitations; the ledger stays, and a dissolved team is never revived. The rules live in `billing.team_service`.

A project is identified by an opaque reference of the app (not empty, up to 200 characters, no leading or trailing blanks, no `NUL` and no comma, because `team/sources/` separates references by commas; binding, unbinding and asking refuse anything else with `invalid_project`). The app attests the reference of the project it is working in; never take it unchecked from a client.

An app whose projects belong to one person each sets `DCM_BILLING_PROJECTS` instead of binding projects, see "Projects that count by their owner".

### Deleting the own account (5.13.0)

An app with billing can switch on `ACCOUNT_DELETION_ENABLED` (`docs/design/account-deletion.md`). Billing adds the matters `active_subscription` (a personal or team subscription in state `active`, also with an unpaid renewal) and `unfinished_payment` (a `pending` purchase, or a started checkout that can still be paid, `billing.purchase_checkout.payable_checkouts`); a `cancel_scheduled` subscription, left tokens, a trial and a seat do not stop it. The deletion removes the person's token account, reservations, purchases, checkouts, trial mark, memberships, the team the person pays (members' end of access is kept in `TeamAccessEnd`) and invitations to the person's addresses. `AICostRecord` rows stay with `user` cleared and a new `reference` and `operation_reference`. The state is asked fresh through `sync_purchases` before deleting, only for a person with a purchase or checkout row, once per person in 10 seconds, never while the account row is locked; an unanswered request deletes nothing. `purchase_sync.apply_purchase` raises `AccountGone` for an account deleted meanwhile; the sync counts it as `ignored`, a cancel or resume answers `purchase_not_found` (404). The rules live in `billing.account_deletion`.

### Which tokens pay

The app passes the project reference to the guard: `ai_guard.reserve(user, reference=..., ..., team="<project_ref>")`. `team` is a string or `None`; anything else raises `ValueError("team_must_be_a_project_reference")`. The core decides from the user's membership and the team's bindings, or with `DCM_BILLING_PROJECTS` from the user's membership and the project's owner.

For the calls the core makes itself the app passes the same reference this way. The reference of `team` and of the hook comes from the app's server side: the guard checks team membership and binding (or owner), not whether the user may work in that project, so an app never forwards a client's value without checking that access.

| Call | How the project reaches the guard | Where the fallback shows |
| --- | --- | --- |
| `complete` / `acomplete` | argument `team` | `CompletionResult.pool_fallback` |
| `extract_document` | argument `team` | `ExtractionResult.pool_fallback` |
| Chat turn, title, summary | setting `DCM_ASSISTANT_BILLING_PROJECT` (assistant-chat.md) | turn JSON `pool_fallback` |

`billing.team_service.source_balance(user, project_ref)` returns `{"source", "balance"}`, the answer `GET team/sources/` gives for that project; apps use it instead of repeating the rule. It is a snapshot: a call whose token maximum exceeds what is left of the pool after open reservations still falls back, and `pool_fallback` is the authoritative answer for that call. `read_receipts` takes no `team`; receipt reading is paid from the user's own tokens.

A reservation has one of three modes: `free`, `tokens` or `pool`.

| Situation | Source |
| --- | --- |
| Member or payer in a bound project, the pool covers the call | Team pool: mode `pool`, `pool_team_id` set |
| The same, the pool cannot cover the call | Own tokens: mode `tokens`, `pool_fallback` true |
| No project, any other project, or not in the team that bound it | Own tokens: mode `tokens`, `pool_fallback` false |
| `privileged` or `operator`, or a free app | No tokens: mode `free`, monthly USD cap (`monthly_cap_reached`) |

With `DCM_BILLING_PROJECTS`, read "a project of the team's payer" for "a bound project": the pool pays exactly when the project belongs to the payer of the live team the caller pays for or has a seat in. Own tokens pay everywhere else, also in a seat holder's own project and in a project the app does not know.

One call has one source and is never split. With neither enough pool nor own tokens the call is denied `insufficient_tokens`. To show a notice, the app reads `pool_fallback` from the returned reservation, or from the completion result, the extraction result or the turn JSON. The only per-person limit of a member is the group cap; there are no per-member ceilings.

**Abandoned holds.** A reservation a crashed worker left open is released without a charge: a text call after one hour, a speech call after 24 hours, in every mode, which frees own tokens, team pool and monthly cap. No job is needed: the next `reserve` it would weigh on closes it, and `usage_state` closes the user's own. References starting `chat-turn:` are left to the assistant's settlement by estimate. A `settle` that arrives afterwards debits nothing and does not count against the cap; it writes the cost record and returns the released row. A `reserve` that repeats the reference is admitted anew.

The pool covers a call when its token maximum fits the pool balance minus the open pool reservations. A hold is only the reservation row; `release` frees it. `settle` debits the pool the reservation was made against, at most its balance, with the ledger reference `ai-guard:<reference>`, also when the member has left or the team has dissolved since; a shortfall is recorded in `overrun_tokens`. A reference reused with another project is refused `ai_guard_reference_reused`.

### Team API

All routes need a signed-in user, enforce CSRF on every mutation and answer `Cache-Control: no-store`.

| Endpoint | Who | Request | Response |
| --- | --- | --- | --- |
| `GET team/` | anyone | | `{"team": null or {...}, "invitations": [...]}`, see below; with `DCM_BILLING_PROJECTS` also `"projects_by_owner": true` |
| `POST team/invitations/` | payer | `{"email": <string>}` (required) | 202 `{"status":"invited"}`. 400 `invalid_email`; 409 `team_full`; 403 `not_team_payer` |
| `DELETE team/invitations/<id>/` | payer | | 200 `{"status":"withdrawn"}`. 403 `not_team_payer` (also for an id that is not of the payer's team); 410 `invitation_gone` (no longer pending) |
| `POST team/invitations/<id>/accept/` | addressee | | 200 `{"status":"accepted"}`. 403 `not_invited`; 410 `invitation_gone`; 409 `already_in_team`, `team_full` |
| `POST team/invitations/<id>/decline/` | addressee | | 200 `{"status":"declined"}`. 403 `not_invited`; 410 `invitation_gone` |
| `DELETE team/members/<user_id>/` | payer | | 200 `{"status":"removed"}`. 403 `not_team_payer`; 404 `unknown_member` (the payer or a non-member) |
| `POST team/leave/` | member | | 200 `{"status":"left"}`. 403 `not_team_member` (also for the payer) |
| `PUT team/bindings/<project_ref>/` | payer | | 200 `{"project_ref":...,"bound":true}`, idempotent. 400 `invalid_project`; 403 `not_team_payer`; 409 `projects_follow_owner` (with `DCM_BILLING_PROJECTS`) |
| `DELETE team/bindings/<project_ref>/` | payer | | 200 `{"project_ref":...,"bound":false}`, also when it was not bound. Same errors |
| `GET team/sources/?projects=<ref>,...` | anyone | at most 100 references | `{"sources": {"<ref>": {"source", "balance"}}}`. 400 `invalid_project`, `too_many_projects`; 503 `project_owner_unavailable` |
| `GET team/people/` | payer | | `{"people": [{"user_id", "email", "name", "seat", "invited"}]}`. 404 `projects_not_by_owner`; 403 `not_team_payer`; 503 `project_people_unavailable` |
| `POST team/seats/` | payer | `{"user_id": <integer>}` (required) | 200 `{"status":"seated"}`, also when a person `people` still names already has a seat here. 404 `projects_not_by_owner`, `not_project_member`; 403 `not_team_payer`; 400 `invalid_user`; 409 `cannot_take_seat`, `team_full`; 503 `project_people_unavailable` |
| `POST team/name/` | payer | `{"name": <string or null>}` (required) | 200 `{"name","own_name"}`. 400 `invalid_name`; 403 `not_team_payer` |

The team name is trimmed and holds 1 to 80 characters without control characters, format characters (bidirectional overrides and zero-width characters, the joiner of combined emoji included), line or paragraph separators and other blank characters (such as the Hangul fillers). `null` or an empty name returns to the product name; a missing field or a body that is no JSON object is `invalid_name`. Every `name` and `team_name` of the team API is the own name (`own_name`), else the product name. The own name belongs to the team, so a new team after a dissolved one starts without it.

`team` in `GET team/` is, for the payer, `{"role":"payer","name","own_name","payer_name","pool_balance","period_end","max_members","members":[{"user_id","name","email"}],"invitations":[{"id","email","created_at"}],"projects":[<ref>]}` with the pending invitations of the team; for a member `{"role":"member","name","payer_name","pool_balance","period_end","projects":[<ref>]}`. The team's `period_end` is the end of its current period (ISO date-time or null), without the renewal grace; `own_name` is a string or null. A member's `email` is the address they were invited under and have verified, never the account's primary address, and null when none matches. `max_members` is null when the current catalogue does not state it. The top-level `invitations` are the pending invitations to the caller's verified addresses: `{"id","team_name","payer_name","can_accept","period_end"}`; `period_end` is the end of the inviting team's current period (ISO date-time or null). Accepting closes the team's other pending invitations to the person's verified addresses; `can_accept` is false while the person is in a team or about to pay their own, and when the team has no room. `payer_name` is the payer's full name, else their e-mail, else their username.

An invitation answers the same for every well-formed address, whoever holds it; only a full team of the payer differs. An address that the payer or a member has verified creates no invitation and no mail and takes no place. The person with an account under that verified address answers it in the app. The invitation mail goes only to an address an active account has verified, is sent detached from the request and at most once per team and address per 24 hours (with `DCM_BILLING_PROJECTS`: at most one seat mail per payer and person, see below).

For apps, in Python only:

- `team_service.invite(team, payer, email, app_sends_message=True)` makes the same invitation and answer, and the core sends no mail because the app tells the person itself. The HTTP API cannot set it.
- `team_service.withdraw_by_address(payer, email)` ends the pending invitation of the payer's live team to that address and returns whether there was one. No team, no pending invitation or an unusable address is `False`, not an error.

`team/sources/` names for the signed-in user which tokens a call in each project is paid from: `team_pool` with the pool balance (member or payer, bound project, pool balance above zero), `own_account` with `null` (groups that pay no tokens, and everybody in a free app), otherwise `own_tokens` with the own balance. It matches the guard when the pool is empty or large enough. With a partly used pool it shows `team_pool`, and a call larger than what is left (after open reservations) falls back at reserve and is marked `pool_fallback`.

### Projects that count by their owner (`DCM_BILLING_PROJECTS`)

Opt-in for an app whose projects belong to one person each and that knows who is invited to them. Unset (or empty), everything above applies unchanged. The setting is an object of the app, or its dotted path, with two answers:

```python
class Projects:
    def owners(self, project_refs):  # {project_ref: owner's user id (int)}, no entry for an unknown reference
        ...

    def people(self, payer):  # [{"user_id": int | None, "email": str | None, "name": str}, ...]
        ...

projects = Projects()  # in myapp/billing_projects.py: the object the setting names, not the class

# settings.py
DCM_BILLING_PROJECTS = "myapp.billing_projects.projects"
```

**The contract.**

- Both answers only read: they use the app's database only, make no external call and write nothing. `owners` runs under the locks of the AI guard and more than once per call; `give_seat` asks `people` under the locks of the person and the team.
- `owners(project_refs)` answers many references in one call, with a mapping that holds only references it was asked for. Each value is the integer user id of the one owner; an unknown reference has no entry (not `None`).
- `people(payer)` lists the persons of the projects this payer owns. A member has a `user_id` and, only if the app shows it to the payer anyway, an `email`. An open project invitation has `user_id` `None` and the address the payer typed. Every entry has a display name `name` (a string). Repeated entries of one person or address are merged, an open invitation to an address (case-insensitive) that a listed member has is that member, and an entry of the payer is ignored. The core shows the payer what this list names and never adds an address from an account.

A setting that cannot be imported, or names a class or an object without both answers, fails the system check `dcm_billing.E007`.

**When the app cannot answer.** An answer that raises or does not have the shape above is never replaced by a guess:

- `owners`: the guard refuses the call without a charge, `AIUsageDenied("project_owner_unavailable")` (also `ExtractionDenied` with status 503 and the chat turn's `error_code`, for protected calls too). `paying_source` and `source_balance` raise `billing.config.ProjectsUnavailable`, and `team/sources/` answers 503 `project_owner_unavailable`. It is asked only for a person in a live team who pays tokens: everybody else pays as before whatever the app would say.
- `people`: `team/people/` and `team/seats/` answer 503 `project_people_unavailable`. `GET team/` still answers; a member without a name on the account then has an empty `name`.

**Bindings.** Stored bindings are kept and have no effect: `GET team/` lists `projects` as `[]`, and binding or unbinding (also `team_service.bind` and `unbind`) is refused `projects_follow_owner`.

**Given seats.** `team_service.give_seat(team, payer, user_id)` (`POST team/seats/`) gives a member of the own projects a seat that is valid at once, without their consent. `people` must name them as a member (with this `user_id`); an open project invitation is not enough (`not_project_member`). Whoever has a seat elsewhere, pays for a team or has an unfinished team purchase gets none, and neither does an inactive account or an account without an e-mail address, so that every given seat has its mail; all are `cannot_take_seat`, so the payer learns no reason. A person `people` still names who already has the seat here keeps it and is answered as before. A full team is `team_full`. A pending seat invitation of this team to a verified address of the person, or to the address the app names, is ended and holds no second place; the payer sees it disappear, so a payer who invited a guessed address and then gives the seat learns from this that the address is a verified address of the person. The person can give the seat back (`POST team/leave/`); while they hold it they cannot buy a team themselves. A person who leaves the payer's projects keeps the seat until the app or the payer takes it back (`team_service.remove_member`).

**Persons of the page.** In `GET team/people/`, `seat` says whether the `user_id` holds a seat in this team, and `invited` whether a seat invitation is open for the address the app names (never one of the account). In `GET team/`, a member's `name` is the account's full name, else the app's name from `people`.

**Seat mails.** The mail about a given seat (to the account's address) and the invitation mail speak of a seat in a subscription, in German and English, with the project name and without an address or a price. At most one of them is sent per payer and person in 24 hours, detached from the request: who was mailed an invitation and is given the seat within that time gets no second mail, so the invitation mail already says that the payer can give the seat directly, without a consent, and how to give it back.

## Effective billing

`resolve_effective_billing` derives the current entitlements locally; `require_purchase_permission` raises `PermissionDenied` when they do not allow a purchase. The group comes from `ai_policy.groups.group_for`, all limits are `None`, `purchase_allowed` is true in a paid app for every group except `operator`, and `internal_usage` is true only for `operator`. The monthly USD cap of a group and the model release come from the configuration state and are enforced by `ai_policy.ai_guard`.

`effective.plan` is the product id of the active personal subscription, else of the running team purchase of the user's team, else of the active trial, else `free`. `effective.features` follows "Central purchases" above.

## AI cost metering and token debits

Deleting a member keeps settled guard calls paid by another person's team for monthly reporting.
The paying team, month, model, pinned price, usage and amounts remain. The guard removes the user,
clears the fingerprint, purpose and release reason, and replaces each reference with an independent
random value. The creation timestamp is set to the start of the recorded month, and the resolution
timestamp is cleared. Own-token, free and unfinished calls disappear. Deleting the payer removes
the team's anonymised pool calls. Calls belonging to surviving members remain, and open calls
settle without a debit once the team is gone. A payer and a member deleted in two transactions at
the same moment can leave that member's anonymised rows of the gone team; they name nobody and no
report counts them. The team is not locked for this, because that would deadlock with a settlement.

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
partial, future or unsupported quotes block foreign reservations. This package
has no delivery path for new quotes.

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
`ai_reservation_reference_reused`, `ai_usage_conflict`, `ai_unit_mismatch`, `reservation_released`,
`reservation_settled`, `unknown_reservation`, `unknown_settlement`,
`reference_and_purpose_required`, `unsupported_debit_precedence`,
`reason_required`, `invalid_usage`, `reference_too_long` (reservation
references are limited to 200 characters because ledger references add a prefix)
and `ai_debit_reference_conflict` (a foreign debit already uses `ai:<reference>`;
settlement is refused and the hold stays open). An AI settlement debit can only be
restored through `reverse_ai_settlement`: `reverse_debit` refuses it
with `use_reverse_ai_settlement`, so no path restores the same tokens twice.

An overrun is absorbed, never debited or posted as an adjustment. Supplier
invoice differences are reviewed manually and never restate a debit or carry.
There is no automatic top-up, overdraft or cross-account funding. Purchased
tokens stay in the original app and account, including after cancellation.
Subscription-billed and internal usage is recorded without a fictional charge.
`record_ai_call` writes the cost record and charges nothing.

`debit_tokens` also respects open holds and fractional carry, and `token_balance`
reports whole tokens only. The single conversion rounding at 1e-12 CHF is at most
0.5e-12 CHF per call, far below any realistic call cost, and is never a per-call
minimum or a cent rounding.

Financial history is never rewritten; correct forward (the one exception is the DCM-BILL-30 removal of the legacy payment path, see "Removed legacy path"). `audit_ai_metering(owner)`
checks the settlement/carry invariant and reports holds exceeding capacity as a
warning; `repair_ai_carry(owner)` repairs the carry and ledger atomically under
the account lock, failing if credits are insufficient.

Boundaries recorded for the consumers. An AI settlement reversal restores whole tokens as a non-expiring adjustment on the original account, so it does not recreate an expired grant's original expiry. Deleting an account removes its reservations, settlements and ledger rows together with it; `FxRateSnapshot` rows are shared and survive.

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

Release, reversal, expiry reconciliation, account deletion and trial-first
precedence follow the token rules. Apps own audio measurement and the provider
adapter; these functions do not call a speech provider.

`record_ai_call(..., audio_seconds="42.5", purpose="transcription")` records
unit `audio_second` and zero token counts in `AICostRecord` (`unit`, default
`token`, and `audio_seconds`); reserve/settle owns the charge.
`price_audio_usage(model, audio_seconds)` supplies rounded USD micros for valid
USD duration rows only; EUR/CHF, invalid, missing and token rows leave cost null.
Cost-record seconds are stored at millisecond precision; metering uses the full
measured precision. The cost report and the operator overview add summed
`audio_seconds` strings at totals and per-model entries, with
`unit="audio_second"` for groups containing only duration rows.

## Speech routes on the model call guard

The central configuration serves a speech route under `prices` only, never under `models`, so it needs no model release. `ai_guard.reserve(user, reference=..., purpose=..., model=<route>, max_audio_seconds=<bound>, team=...)` admits a route whose price is an audio price (`usd_per_audio_second`, `tokens_per_audio_second`); `settle(reference, audio_seconds=<measured>)` charges the measured seconds at the card pinned at reserve time, and `release` frees the hold. Who pays follows the token calls: the group's monthly cap, own tokens or the team pool.

| Route | `reserve` |
| --- | --- |
| Audio price, `max_audio_seconds` | admitted |
| No price, asked for audio seconds only | `unpriced_route` |
| Not released, with a token price (a language model), whatever it is asked for | `model_not_released` |
| Not released, no price, not asked for audio seconds only | `model_not_released` |
| App not served | `not_served` |

The cost record of such a call has unit `audio_second` and the cost of the pinned card. Where the app configures its own duration tariff for the route (`AI_MODEL_PRICES_USD_PER_MILLION`, see Duration-priced workloads), the record follows that tariff as before; the charge always follows the card.

## Token prices

Token prices come from the price card of the app's current AI configuration state
(`ai_policy.ai_guard.price_card(model)`: `usd_per_million_input`,
`usd_per_million_output` and the token equivalents); keep the state fresh with
`sync_ai_policy`. Token entries require USD input and output rates; cache rates use
the input rate of the card. Central rows have no tiers.

Pricing reads the current state on each call, falling back to the application's
price table for unlisted models or an absent state. Application table wrappers
supply their own duration routes. Cost records identify the pricing basis
(`source` and the card); a replay of a recorded call after a price refresh keeps
the recorded cost and is not a conflict. Reservations pin the rates they were made
with through settlement.

## Removed legacy path

DCM-BILL-30 removed, without replacement in the core unless stated:

- the direct Stripe path: checkout by `plan_key` (also contextual checkout with `context`), the customer portal, the webhook and `billing.yaml` with its plans and token rates;
- annual plans, installments, subscription schedules (yearly to monthly continuation), contracts and the published catalogue with recurring team offers;
- team packages with seats, and the old team flow with binding request/confirm, binding revision, per-member ceilings and the `TeamContext` route of `ai_guard` (replaced by purchased teams);
- object subscriptions, including their portal and operator grants;
- operator free access (the groups `privileged` and `operator` take its place for features);
- public declarations, withdrawal, annual term reminders and termination;
- the commands `billing_check`, `billing_check_catalogue`, `billing_sync_plans`, `billing_reconcile`, `billing_grant_free_access`, `billing_revoke_free_access`, `billing_issue_installments`, `billing_process_declarations` and `billing_resolve_declaration`.

The migrations are forward-only:

- `dcm_billing.0029` deletes every token account owned by a team package, with its ledger entries, reservations and settlements.
- `dcm_billing.0030` drops the tables and columns of the removed parts, with their data.
- `dcm_ai_policy.0010` releases every guard reservation still open on the removed team route (`mode="team"`, `status="reserved"`); `dcm_ai_policy.0011` removes the guard mode `team` and the column `team_reservation_id`.

**Deployment note.** Before an app adopts the major:

- A released team reservation holds nothing any more and is never settled; a call that was in flight on the removed team route at the upgrade is not charged to anyone (a cost the core absorbs; the removal report names it for the operator).
- The core keeps no local record of the removed Stripe state. An app that still has running legacy Stripe subscriptions, schedules, pending refunds or unanswered declarations must settle them on the Stripe side before the migration, because the webhook, portal, reconcile and declaration processing are gone with the records. The removal assumes none exist.
- Retire the old credentials, not only the settings: revoke the Stripe secret key, delete the Stripe webhook endpoint and remove `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` from the app's secret declarations. The system check `dcm_ai_policy.E001` for a still-set removed setting runs only where `ai_policy` is installed; an app without it must remove them itself.
- Operator free-access grants are dropped with their table. Export the holders first if they matter; the groups `privileged` and `operator` take its place for access as well as features (`access` is `active`, source `free`).
