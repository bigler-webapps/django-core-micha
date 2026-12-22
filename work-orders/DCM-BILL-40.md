# DCM-BILL-40 — Two days of grace at renewal, clean restart of an abandoned checkout, no stuck token holds

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a paying person never loses access because of the payment provider's timing, an abandoned checkout never reads as an existing subscription, and tokens held by a crashed call come back.
- Expected outcome:
  - **Grace at renewal.** A subscription with status `active` keeps giving access for two days after its `period_end`. Background: Stripe leaves the renewal invoice as a draft for about an hour, and BCO reports the new period only once that invoice is paid. The grace covers everything the subscription gives: access state, plan, features, team access of payer and members, the project's token source, the operator's overview.
  - **Tokens of the period.** The monthly tokens of a subscription period, personal and team, expire two days after the period's end instead of at its end. The new period is granted as soon as it arrives, as today; the older tokens are spent first.
  - **No grace otherwise.** `cancel_scheduled` ends exactly at `period_end`; `ended` and `refunded` end at once, team pools included; trials end as today. A renewal that stays unpaid loses access after the two days.
  - **Dates on the wire.** `period_end` in every response stays the period's real end. Only status and access follow the grace.
  - **Restart of a checkout.** When a person starts a subscription checkout and an own unpaid checkout of the same kind with another currency, language or product is still open, the open one is ended centrally first (`POST /v1/checkouts/expire`), then the new one starts. If the open one turns out to be paid, the answer is `already_subscribed`. If its end cannot be confirmed, the answer is `payments_unavailable`, no new checkout starts and the attempt stays repeatable. `already_subscribed` is never answered for a checkout that is merely open.
  - **Stuck holds.** A usage reservation left open by a crashed worker is closed by itself and without a charge: a text call after one hour, a speech call after 24 hours. That frees own tokens, team pool and monthly cap. No app has to schedule a new job for it. Reservations of chat turns keep their existing settlement by estimate.
- Existing capabilities: the repeat sync (`purchase_sync.sync_for_repeat`), BCO's expiry endpoint (`docs/api-contract.md` in bigler-consult, live on staging), the settlement of interrupted chat turns.

## Scope + non-goals
- In scope: the outcomes above, their tests, `docs/design/billing.md`, a patch release after the version then on `main` (5.3.0 at authoring), afterwards the pin in Maana up to staging.
- Decided (operator 2026-12-22): two days of grace, for access and tokens; cancelled subscriptions end on time.
- Explicit non-goals / do-not-touch: a setting for the length of the grace; the token packages; the payment client's mapping of refusals; the legacy metering modules (`billing/metering*.py`, `effective_usage.py`, `exact_conversion.py`, `fx.py`); a migration; ui-core-micha; bigler-consult (BCO-BILL-10 clears an unresolved checkout there); jg-ferien, which sells nothing.
- Left out on purpose: carried rows 0a8ceeca, 3aaa7624, ad198412.
- Carried: 07e8763f (DCM-BILL-27)
- Corrects: DCM-BILL-28

## Tier · precondition / gate
- Tier: 3 (money: access, token expiry, checkout).
- Effort: 5/10.
- Precondition: none. The promotion of Maana to production has its own operator approval.
- Rollback: free, no migration. Tokens granted meanwhile keep their later expiry.

## Risks
- **The rule lives in several places.** Access state, plan, team purchase and the operator's overview each compare `period_end` themselves. A place left out shows a person as active and refuses the work, or the reverse.
- **A paid checkout ended by mistake.** The restart must decide from the answer of the central service and the state after a fresh sync, never from the local attempt alone. Two checkouts of one kind must never both be payable.
- **A running call treated as crashed.** Text calls end within minutes; speech jobs can run for hours, hence the longer limit. A late settlement of a hold already closed must not fail the finished work or charge twice.

## Required evidence
- DCM-BILL-40-T1 (billing tests), for the personal and the team subscription:
  - one hour after `period_end`, status `active`: access, plan, features, team member access, usable tokens and the operator's overview all say active; two days later all say ended;
  - `cancel_scheduled`, `ended` and `refunded` get no grace;
  - the new period's grant next to leftover tokens; `period_end` in the responses is unchanged.
- DCM-BILL-40-T1 (checkout): another currency, another language and another product of the same kind each end the open checkout and start the new one; paid meanwhile, unconfirmed end and central outage answer as described; a team checkout behaves the same.
- DCM-BILL-40-T2 (guard and chat turn tests): an old text hold and an old speech hold are closed without a charge for own tokens, team pool and free cap; a young hold and a chat turn's hold are left alone; a late settlement after closing neither charges nor breaks the caller.
- Maana after the pin: its own billing and access tests; on staging health 200 and the installed version.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Period end compared in: `src/django_core_micha/billing/services.py:20` (`subscription_access`), `:57` (`access_state`); `billing/effective.py:49` (`_purchased_products`); `billing/team_service.py:78` (`entitling_team_purchase`); `billing/operator.py:52` (`_access`)
- Grant and its expiry: `billing/purchase_sync.py` (`_grant_period`, `_end_team`); spending order: `billing/services.py:112` (`debit_tokens`)
- `period_end` on the wire: `billing/views.py:38`, `billing/team_views.py:40`
- Checkout: `billing/purchase_checkout.py` (`_open_attempt`, `start_checkout`); client: `billing/central_payments.py:64` (`CentralPaymentClient`, no expiry call yet)
- BCO's answer to `POST /v1/checkouts/expire` with `{"purchase_ref"}`: 200 `{"status": "expired" | "complete" | "open"}`; 404 unknown reference; 409 refused; 503 outcome unknown
- Reservations: `src/django_core_micha/ai_policy/ai_guard.py` (`reserve`, `_open_tokens`, `settle`, `release`), `ai_policy/models_guard.py:52` (`created_at`, `mode`, `price`), `ai_policy/cap_ledger.py`, speech price cards: `ai_policy/guard_pricing.py` (`is_audio`)
- Existing settlement of chat turns: `src/django_core_micha/assistant/turns.py` (`reconcile_interrupted`, `_settle_abandoned_requests`), reference prefix `chat-turn:`
- Other references: `assistant/completion.py` (`completion:` or the app's own), `assistant/title.py`
- Tests: `billing/tests/test_access_and_retention.py`, `test_team_membership.py`, `test_team_pool.py`, `test_purchase_checkout.py`, `test_team_checkout.py`, `test_purchase_sync.py`, `test_operator_endpoints.py`; fakes in `billing/tests/central_fakes.py`, `purchase_support.py`, `team_support.py`; `tests/test_ai_guard.py`
- Docs: `docs/design/billing.md:31`, `:42`, section "Access and tokens"; release: `CHANGELOG.md`, `pyproject.toml`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-40 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-BILL-40 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`. A push of `pyproject.toml` or `src/**` to `main` publishes at once: push fix, version and changelog together, only own files (`work-orders/flakes.jsonl` is foreign), and confirm the release on PyPI. Patch release, normal flow.
- Maana afterwards, on `develop`: raise the dcm pin and its lock, read the changelog from 5.1.4 to the new version (5.2.0: message levels and a new mail look; 5.3.0: account language at registration) and name in the report what changes for Maana's users. `work-orders/MAANA-TRN-7.md` is foreign. Check first that no other session writes in `maana`; MAANA-AI-23 (local_7774886d-846e-4930-b990-c29b4b71f1fe) is open but idle: tell it about the new pin. Then read staging: health 200, `pip show`, a clean scheduler run of `billing_sync_purchases`.
- No promotion in this session.

## Gate record

Gate #1 approved by the operator 2026-12-22 (BCO Expertenchat: "Freigeben, starten", answer to: write both orders for BCO and dcm and have them implemented up to staging, including the new dcm version in Maana and two days of grace)

## Completion

- Carried 07e8763f resolved: a reservation left `reserved` past its limit (text 1 h, speech 24 h) is closed without a charge at the next `reserve` or `usage_state` of the same user or project.
- Launch: implementer claude/sonnet (implementation, step-down from the configured codex level: quota hold); fix pass claude/sonnet (fix_defect). Neither could run tests; all runs are the Orchestrator's.
- Acceptance protocol: the T2 select named `tests/test_ai_guard_without_billing.py`, which is skipped under the default settings; replaced by its wrapper `tests/test_ai_policy_only_install.py` and extended by `tests/test_ai_guard_abandoned_holds.py`. Criterion ids and meaning unchanged.
- Review: round 1 native last resort (no configured route usable); round 2 closed on the configured Claude routes. The only reported blocker (missing test file) is wrong: both files are tracked and unchanged.
- Before a Maana promotion: confirm that `POST /v1/checkouts/expire` is live on BCO production. A 404 there counts as "nothing held" and would let a payable checkout read as ended.
- Behaviour to know: `access.ends_at` lies in the past during the two days of grace; a second checkout restart within a few seconds answers `payments_unavailable` and can be repeated.
- Release: 5.3.1 published on PyPI (publish run 51158097659).
- Maana (`develop` 5aee367, pin 5.1.4 -> 5.3.1; no lock file): the replaced pending-registration sender accepts `language`; one test updated to the 5.3.0 account language. Tier 1 on the Maana diff (no major, test support only), self-checked. CI run 51159781319 on the snapshot: 2549 passed, 1 failed (that language test, then fixed and green locally with its file); frontend, image build and security green. Test-management suite 77 passed.
- Staging 2026-12-22: `pip show` 5.3.1 in `maana_staging-backend-1`, site answers 200, two `billing_sync_purchases` runs with 0 failed, 0 refused, central reachable. No promotion.
- For Maana's users (5.2.0, 5.3.0, 5.3.1): new look, address form and subjects of the account mails; a new account gets the language of the page, else German instead of English; invitations are German; accepting an invitation sends "password set"; plus the billing changes above. Maana sets neither `NOTIFICATION_EMAIL_ACCENT` nor `NOTIFICATION_EMAIL_LOGO_URL`, so the mails carry the core's default look.

<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-40-T1 | T | pass | 2026-12-22 21:03 | .claude/scratch/acceptance-DCM-BILL-40 @3721cb0+e7cce271; scope backend, 562 tests, batched x2; shared batch wall 196.20s; reported test time 179.79s; files/classes: src.django_core_micha.assistant.tests.test_aborted_turn_cost 1.15s, src.django_core_micha.assistant.tests.test_turn_guard_bracketing 4.71s, src.django_core_micha.billing.tests.test_access_and_retention 16.00s, src.django_core_micha.billing.tests.test_ai_metering_account_deletion 0.71s, src.django_core_micha.billing.tests.test_ai_metering_compatibility 0.37s, src.django_core_micha.billing.tests.test_ai_metering_duration 5.31s, src.django_core_micha.billing.tests.test_ai_metering_flow 2.48s, src.django_core_micha.billing.tests.test_ai_metering_fx_and_tariffs 0.54s, src.django_core_micha.billing.tests.test_ai_metering_response_examples 0.63s, src.django_core_micha.billing.tests.test_billing_migrations 27.91s, src.django_core_micha.billing.tests.test_billing_migrations_legacy_removal 2.37s, src.django_core_micha.billing.tests.test_billing_privacy_isolation 1.04s, src.django_core_micha.billing.tests.test_central_transport 9.77s, src.django_core_micha.billing.tests.test_checkout_restart 9.14s, src.django_core_micha.billing.tests.test_domain 3.42s, src.django_core_micha.billing.tests.test_effective_corrections 0.04s, src.django_core_micha.billing.tests.test_effective_derivation 0.16s, src.django_core_micha.billing.tests.test_effective_usage 1.84s, src.django_core_micha.billing.tests.test_exact_conversion 0.01s, src.django_core_micha.billing.tests.test_free_groups_access 1.27s, src.django_core_micha.billing.tests.test_fx_snapshots 0.10s, src.django_core_micha.billing.tests.test_integrations 0.25s, src.django_core_micha.billing.tests.test_legacy_debit_respects_holds 0.81s, src.django_core_micha.billing.tests.test_legacy_payment_path_removed 0.69s, src.django_core_micha.billing.tests.test_me_details 1.20s, src.django_core_micha.billing.tests.test_metering_prices 0.75s, src.django_core_micha.billing.tests.test_operator_endpoints 1.81s, src.django_core_micha.billing.tests.test_postgres_billing_locks 1.00s, src.django_core_micha.billing.tests.test_purchase_actions 1.02s, src.django_core_micha.billing.tests.test_purchase_api 2.13s, src.django_core_micha.billing.tests.test_purchase_catalogue 0.17s, src.django_core_micha.billing.tests.test_purchase_checkout 9.78s, src.django_core_micha.billing.tests.test_purchase_credential 0.25s, src.django_core_micha.billing.tests.test_purchase_details 2.14s, src.django_core_micha.billing.tests.test_purchase_expiry 0.72s, src.django_core_micha.billing.tests.test_purchase_features 1.12s, src.django_core_micha.billing.tests.test_purchase_sync 2.30s, src.django_core_micha.billing.tests.test_purchase_sync_cost 4.72s, src.django_core_micha.billing.tests.test_purchased_token_limits 0.22s, src.django_core_micha.billing.tests.test_refunded_credits 4.58s, src.django_core_micha.billing.tests.test_removed_central_modules 0.08s, src.django_core_micha.billing.tests.test_renewal_grace 5.98s, src.django_core_micha.billing.tests.test_request_sync 7.93s, src.django_core_micha.billing.tests.test_review_fixes 0.71s, src.django_core_micha.billing.tests.test_sec12_hardening 1.63s, src.django_core_micha.billing.tests.test_team_access_end 1.78s, src.django_core_micha.billing.tests.test_team_api 10.49s, src.django_core_micha.billing.tests.test_team_checkout 1.19s, src.django_core_micha.billing.tests.test_team_membership 4.17s, src.django_core_micha.billing.tests.test_team_name 3.07s, src.django_core_micha.billing.tests.test_team_pool 2.08s, src.django_core_micha.billing.tests.test_team_pool_guard 4.48s, src.django_core_micha.billing.tests.test_team_seat_invitations 2.23s, src.django_core_micha.billing.tests.test_trial_activation 0.28s, src.django_core_micha.billing.tests.test_turn_integration 0.10s, tests.test_ai_guard 2.77s, tests.test_ai_guard_abandoned_holds 1.63s, tests.test_ai_policy_only_install 4.55s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-40-T2 | T | pass | 2026-12-22 21:03 | .claude/scratch/acceptance-DCM-BILL-40 @3721cb0+e7cce271; scope backend, 86 tests, batched x2; shared batch wall 196.20s; reported test time 179.79s; files/classes: src.django_core_micha.assistant.tests.test_aborted_turn_cost 1.15s, src.django_core_micha.assistant.tests.test_turn_guard_bracketing 4.71s, src.django_core_micha.billing.tests.test_access_and_retention 16.00s, src.django_core_micha.billing.tests.test_ai_metering_account_deletion 0.71s, src.django_core_micha.billing.tests.test_ai_metering_compatibility 0.37s, src.django_core_micha.billing.tests.test_ai_metering_duration 5.31s, src.django_core_micha.billing.tests.test_ai_metering_flow 2.48s, src.django_core_micha.billing.tests.test_ai_metering_fx_and_tariffs 0.54s, src.django_core_micha.billing.tests.test_ai_metering_response_examples 0.63s, src.django_core_micha.billing.tests.test_billing_migrations 27.91s, src.django_core_micha.billing.tests.test_billing_migrations_legacy_removal 2.37s, src.django_core_micha.billing.tests.test_billing_privacy_isolation 1.04s, src.django_core_micha.billing.tests.test_central_transport 9.77s, src.django_core_micha.billing.tests.test_checkout_restart 9.14s, src.django_core_micha.billing.tests.test_domain 3.42s, src.django_core_micha.billing.tests.test_effective_corrections 0.04s, src.django_core_micha.billing.tests.test_effective_derivation 0.16s, src.django_core_micha.billing.tests.test_effective_usage 1.84s, src.django_core_micha.billing.tests.test_exact_conversion 0.01s, src.django_core_micha.billing.tests.test_free_groups_access 1.27s, src.django_core_micha.billing.tests.test_fx_snapshots 0.10s, src.django_core_micha.billing.tests.test_integrations 0.25s, src.django_core_micha.billing.tests.test_legacy_debit_respects_holds 0.81s, src.django_core_micha.billing.tests.test_legacy_payment_path_removed 0.69s, src.django_core_micha.billing.tests.test_me_details 1.20s, src.django_core_micha.billing.tests.test_metering_prices 0.75s, src.django_core_micha.billing.tests.test_operator_endpoints 1.81s, src.django_core_micha.billing.tests.test_postgres_billing_locks 1.00s, src.django_core_micha.billing.tests.test_purchase_actions 1.02s, src.django_core_micha.billing.tests.test_purchase_api 2.13s, src.django_core_micha.billing.tests.test_purchase_catalogue 0.17s, src.django_core_micha.billing.tests.test_purchase_checkout 9.78s, src.django_core_micha.billing.tests.test_purchase_credential 0.25s, src.django_core_micha.billing.tests.test_purchase_details 2.14s, src.django_core_micha.billing.tests.test_purchase_expiry 0.72s, src.django_core_micha.billing.tests.test_purchase_features 1.12s, src.django_core_micha.billing.tests.test_purchase_sync 2.30s, src.django_core_micha.billing.tests.test_purchase_sync_cost 4.72s, src.django_core_micha.billing.tests.test_purchased_token_limits 0.22s, src.django_core_micha.billing.tests.test_refunded_credits 4.58s, src.django_core_micha.billing.tests.test_removed_central_modules 0.08s, src.django_core_micha.billing.tests.test_renewal_grace 5.98s, src.django_core_micha.billing.tests.test_request_sync 7.93s, src.django_core_micha.billing.tests.test_review_fixes 0.71s, src.django_core_micha.billing.tests.test_sec12_hardening 1.63s, src.django_core_micha.billing.tests.test_team_access_end 1.78s, src.django_core_micha.billing.tests.test_team_api 10.49s, src.django_core_micha.billing.tests.test_team_checkout 1.19s, src.django_core_micha.billing.tests.test_team_membership 4.17s, src.django_core_micha.billing.tests.test_team_name 3.07s, src.django_core_micha.billing.tests.test_team_pool 2.08s, src.django_core_micha.billing.tests.test_team_pool_guard 4.48s, src.django_core_micha.billing.tests.test_team_seat_invitations 2.23s, src.django_core_micha.billing.tests.test_trial_activation 0.28s, src.django_core_micha.billing.tests.test_turn_integration 0.10s, tests.test_ai_guard 2.77s, tests.test_ai_guard_abandoned_holds 1.63s, tests.test_ai_policy_only_install 4.55s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 746 green 742 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-40/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-40.md, acceptance block)
- Review: native/sonnet, claude/haiku, claude/sonnet · lenses: requirements, engineering, tests, sec_review · 44 raised · 25 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-40-r1/collected.json, .claude/scratch/review-DCM-BILL-40-r2/collected.json)
- Findings not accepted: 3eda70d2 none-for-rejected incorrect; 298638c2 none-for-rejected other; 9750cee1 none-for-rejected by_design; 24051017 none-for-rejected out_of_scope; e10de3f8 none-for-rejected by_design; ada89905 none-for-rejected by_design; d9d9d4ed none-for-rejected incorrect; 9d425678 none-for-rejected incorrect; b03479da none-for-rejected by_design; 58341d02 none-for-rejected incorrect; 830ca000 none-for-rejected by_design; 4dda5686 none-for-rejected incorrect; 47ee447e none-for-rejected by_design; ba58c7eb none-for-rejected incorrect; 9150c0ef none-for-rejected by_design; 1a7c9e2b none-for-rejected by_design; fea4570c none-for-rejected incorrect; dd715713 none-for-rejected incorrect; 8e7fb12d none-for-rejected incorrect [by design = the Part A outcome or risk asks for the behaviour (unknown product ends the open checkout; a pending purchase is not called a subscription; `ends_at` stays the real date; a 404 means no such checkout, per the contract; a failed end stops the request and is repeatable); incorrect = contradicted by the code, the tracked files or the green run; round 1: see the ledger]
- Carried: opened 060e09ab, c330d1a4, 8c9aaf93, bf12cf58, 84489e86, 68ac6fa4, 473fc61c, ffb00af2, ec72bf54, b2657d87, 487252f0, 8a5085ec; resolved 07e8763f (source: django-core-micha/work-orders/carried.md)
- Runtime/model: native/sonnet, claude/haiku, claude/sonnet
- Part B: accurate
- Lessons learned: the dcm tests need `.venv-test/Scripts` first on `PATH` (the global Python holds an older installed package); an acceptance select naming a file that needs its own settings runs nothing and fails; a lens sees only the diff and can report an unchanged, tracked file as missing.
<!-- closeout:end -->