# DCM-BILL-27 — App configuration as state, user groups with a USD cap, `ai_policy.ai_guard`

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: every app receives its AI configuration from BCO as one current state, without revisions or acknowledgements, and every model call goes through one guard that checks release, monthly USD cap and token payment.
- Expected outcome: on dcm `main`, part of the joint major release (no version bump of its own; the operator approves the major's version at the end), in which
  - the existing command `sync_ai_policy` (with `--watch`, so the sidecars of the apps need no change) fetches the app's whole configuration from the BCO endpoint `GET /api/app-config/` (contract below), keeps the last good copy, and answers an unchanged state (ETag, `304`) without writing;
  - every user has one billing group: `user`, `privileged` or `operator`. Every superuser is `operator`. Anyone else without an assignment is `user`. Superusers set `user` or `privileged` per user;
  - `ai_policy.ai_guard` reserves, settles and releases every model call. It enforces the central model release, the per-app served flag, and the monthly USD cap of the user's group for calls that pay no tokens. A `user` pays with tokens only in an app that sells; `privileged` and `operator` never pay tokens;
  - the guard, the groups, the cap ledger and the group API live in `django_core_micha.ai_policy`, which every app with AI installs. Only the token debit needs `django_core_micha.billing`; the guard never skips its checks because `billing` is not installed;
- Existing capabilities: `ai_policy/transport.py` (`EnrollmentTransport`, bearer credential and base URL), `ai_policy/policy.py` (`refresh_policy`, `apply_policy`), `ai_policy/access.py` (group keys), `billing/services.py` (`settle_ai_usage`, `record_ai_call`, pico-CHF metering), `billing/team_billing.py` (`reserve_team_cost`), `assistant/limit.py` (monthly USD limit).

## Scope + non-goals
- In scope:
  - **Config sync.** `sync_ai_policy` reads the new state instead of the revisioned policy. It stores the state and serves it to the AI policy, catalogue and price consumers in the core.
  - **Local state.** Without BCO (local stacks, tests, CI) the same state is read from a local JSON file named by one setting, in the endpoint's shape. With neither a received state nor a local file, every call is denied `not_served`.
  - **Group assignment.** The assignment table, and a superuser-only API in a new `django_core_micha.ai_policy.urls`, which each app includes at `api/ai-policy/` and the ucm group column (UCM-BILL-15) consumes:
    - `GET groups/` returns `{<user_id>: <group>}` for every user, so any app's own user list can join it by id;
    - `PUT groups/<user_id>/` with `{group}` sets `user` or `privileged`; `operator` and a superuser target are refused (400).
  - **Cap ledger.** A per user, app and calendar month ledger in USD micros. It uses the same month definition as today's `assistant/limit.py`.
  - **`ai_policy.ai_guard` with the agreed interface:**
    - `reserve(user, *, reference, purpose, model, max_input_tokens=None, max_output_tokens=None, max_audio_seconds=None, team=None)` returns a reservation or raises `AIUsageDenied(code)`. The codes are `not_served`, `model_not_released`, `monthly_cap_reached`, `insufficient_tokens` and `unpriced_route`.
    - `settle(reference, *, input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0, audio_seconds=None, usage_estimated=False)` is idempotent per reference.
    - `release(reference, *, reason)`.
    - `usage_state(user)` returns `{group, cap_usd, used_usd, remaining_usd, pays_with_tokens}`.
    - `price_card(model)` returns `{usd_per_million_input, usd_per_million_output, tokens_per_million_input, tokens_per_million_output}`.
    - `ai_policy.groups.group_for(user)`.
  - **Call semantics.**
    - One reference per model call, for example `chat-turn:<turn_id>:<n>`.
    - `release` only when nothing reached the provider. Otherwise `settle` with known or estimated usage (`usage_estimated=True`). There is no "uncertain" state.
    - `team=` routes the token payment to the existing `reserve_team_cost`.
    - `record_ai_call` stays.
  - **Removals, no deprecation phase** (operator decision 2026-12-21: everything moves to the joint major, intermediate states on `main` need not work for apps, which stay pinned):
    - settings `DCM_ASSISTANT_USAGE_HOOK`, `DCM_AI_USAGE_SETTLEMENT_HOOK` and `DCM_BILLING_OPERATOR_ATTESTATION`, with a system-check error naming each one still set;
    - **one removed-settings check for the whole major:** this WO creates it in `ai_policy` (registered by `ai_policy/apps.py`, so every app runs it) as one list of removed setting names, each with the WO that removed it. DCM-BILL-28, -30, -31, -32 and DCM-CHAT-47 only add their names to this list;
    - the revisioned policy path: `group_authority`, `group_selection`, `access_upgrade`, applied/acknowledgement calls of the transport;
    - `central_token_prices` / `sync_ai_prices`, `fx.accept_fx_snapshot`, `store_billing_snapshot` / `BillingRuleSnapshot` and `accept_validated_catalogue_snapshot`, with their tables (forward-only migration);
    - code execution in the policy: the `code_execution` capability in `FAMILY_CAPABILITIES`, the per-family `code_execution` block and its validation, and `verified_execution` in policy, access and model (column dropped, forward-only migration). In-app code execution is gone (operator decision 2026-12-21).
  - `ai_policy.resolver.source_config` and `credential_setting` stay as the lookup from a provider account id to the app's own credential setting. Moving the assistant's call sites to `providers` is DCM-BILL-31.
  - The assistant's switch to `ai_guard`, its model choice from the central release, the subscription route on `operator_subscription`, `DCM_ASSISTANT_COST_LIMIT`, the model levels, the `COST_TO_TOKENS` hook and the app-owned model catalogue settings are DCM-BILL-31. `DCM_ASSISTANT_EXECUTION_PRICING` and `DCM_ASSISTANT_OPERATOR_ROUTE` belong to the assistant expert chat's WO. In-app code execution is gone (operator decision 2026-12-21), so `ai_guard` has no execution cost path.
- Endpoint contract (identical in BCO-AI-20):
  - **Request.** `GET /api/app-config/` with the app's existing enrollment bearer credential. It is per app and environment, and returns JSON with an `ETag`. `If-None-Match` gives `304`.
  - **Body fields:**
    - `app_id`, `environment`
    - `served` (bool)
    - `models`: a list of `{id, family, tier, efforts, default_effort}`; the central release, the same for every app and group.
      - `tier` is one of `spitze`, `gross`, `standard`, `schnell`.
      - `efforts` is the non-empty list of released efforts out of `low`, `medium`, `high`, `max`. Among them the user chooses (operator decision 2026-12-21).
      - `default_effort` is one of `efforts`.
    - `providers`: per family one provider account id, for example `{openai: <account_id>, claude: <account_id>}`, chosen globally and the same for every app (operator decision 2026-12-21). It names the account only; the app holds the credentials for it. Stored and exposed to the assistant, which uses it for its provider route (assistant expert chat's WO)
    - `default_model`
    - `operator_subscription` (bool): one global switch, stored and exposed to the assistant, which decides the Claude subscription route from it and the superuser status (DCM-BILL-31, not this one)
    - `groups`: `{user, privileged, operator}`, each `{monthly_cap_usd}`, always a number of at least 0 (0 blocks the group; there is no unlimited value; operator decision 2026-12-21)
    - `prices`: per model id `{usd_per_million_input, usd_per_million_output, tokens_per_million_input, tokens_per_million_output}`, and for audio routes `{usd_per_audio_second, tokens_per_audio_second}`
    - `catalogue`: a list, empty here (filled by BCO-BILL-6, consumed by DCM-BILL-28)
  - **Unknown fields** are ignored.
- Decided rules:
  - Every app with AI is served through this state: model release, tiers, effort, provider account per family and default model come only from it. The state carries no provider credentials.
  - An app "sells" when its received `catalogue` is non-empty. In an app that does not sell, `user` is free up to the cap like the other groups.
  - **The cap limits free use only** (operator decision 2026-12-21). It applies to calls that debit no tokens: `privileged`, `operator`, and `user` in an app that does not sell. A call paid with tokens, own or from a team pool, is limited only by those tokens and does not count against the cap.
  - The cap counts settled plus open reservations of free calls. A free reservation is admitted when the cap still covers its maximum cost.
  - The token debit uses `django_core_micha.billing` when it is installed and the app sells. In a selling app without `billing` installed, the system check fails.
  - BCO keeps no personal accounts: the group lives only in the app.
- Explicit non-goals / do-not-touch:
  - the legacy payment path and removed product kinds (DCM-BILL-30);
  - the version bump: the joint major is released once at the end, after all WOs of both chats landed;
  - payments, purchases, products and trial (DCM-BILL-28);
  - team payer and pool (DCM-BILL-29);
  - every UI, including the group selector (UCM WO with prototype);
  - masking (assistant expert chat);
  - `assistant/` and `mcp/` (DCM-BILL-31 and the assistant expert chat's WO);
  - bring-your-own-key (DCM-BILL-2);
- Carried: c70daae5 (DCM-BILL-25), 38b7e750 (DCM-BILL-25), b39b4a36 (DCM-CHAT-45)

## Tier · precondition / gate
- Tier: 3. It changes billing, an authorization decision (superuser-only group write) and public core behaviour, released in the joint major.
- Effort: 7/10.
- Rollback stance: forward-only (recover with compatible code); decided by the operator 2026-12-21.
- Precondition: DCM-CHAT-46 has landed on `main`. Landing order on dcm `main`: DCM-CHAT-46, this WO, DCM-BILL-32, -31, DCM-CHAT-47, DCM-BILL-28, -29, -30. No version bump in between. The joint check after the major is the pilot app adoption (SPX-AI-5) against BCO-AI-20.
- Sensitive surface approved with Gate #1: the superuser-only write of a user's billing group.

## Risks
- **All AI calls are blocked.** A wrong guard or sync state blocks every AI call in all apps after the major. That is why the last good copy is kept and the local state file serves stacks without BCO.
- **Behaviour change of removed settings.** hram's `DCM_ASSISTANT_COST_LIMIT` (USD 10 per month) and jg-ferien's no-charge hook are replaced by the central `user` cap. The initial BCO value of USD 10 keeps hram's limit, and jg-ferien does not sell, so its users stay free. The system-check error makes each app remove the settings when it moves to the major.
- **Double charge or lost charge on retries.** The guard prevents both through idempotent references.

## Required evidence
- Sync: stores the state, `304` leaves it unchanged, a transport failure keeps the last good copy, and the first sync failing denies `not_served`. Tested with the existing fake transport.
- `sync_ai_policy` runs the new sync; the local state file is read when no BCO is configured. One test each.
- Groups:
  - a superuser resolves to `operator`, someone without an assignment to `user`, an assigned user to `privileged`;
  - the write API refuses a non-superuser (403) and refuses the value `operator`.
- Guard:
  - each denial code is raised in its situation;
  - the cap admits up to and refuses beyond the limit for free calls, with open reservations counted;
  - a `user` paying with tokens in a selling app is not limited by the cap, and those calls do not count against it;
  - `privileged` and `operator` debit no tokens;
  - `user` debits tokens only in a selling app;
  - with `django_core_micha.billing` not installed, release check, served check and cap are enforced exactly as with it (test settings without `billing`); a selling state without `billing` fails the system check;
  - the group API is reachable at `api/ai-policy/groups/` with only `ai_policy` installed;
  - `settle` is idempotent;
  - `release` frees the reservation;
  - `team=` reaches `reserve_team_cost`.
- Each removed setting still set yields its system-check error; no import of the removed modules remains.
- Carried rows c70daae5 and 38b7e750: a replay after a tariff refresh is covered by a test.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Sync and transport: `src/django_core_micha/ai_policy/transport.py:41`, `src/django_core_micha/ai_policy/policy.py:266`, `src/django_core_micha/ai_policy/policy.py:324`, `src/django_core_micha/ai_policy/management/commands/sync_ai_policy.py:9`
- Group keys and old resolution: `src/django_core_micha/ai_policy/access.py:17`, `src/django_core_micha/ai_policy/group_authority.py:11`, `src/django_core_micha/ai_policy/group_selection.py:76`, `src/django_core_micha/ai_policy/group_selection.py:199`
- Old policy path, price, FX and snapshot consumers to remove: `src/django_core_micha/ai_policy/access_upgrade.py`, `src/django_core_micha/billing/central_token_prices.py:76`, `src/django_core_micha/billing/management/commands/sync_ai_prices.py:8`, `src/django_core_micha/billing/fx.py:61`, `src/django_core_micha/billing/effective.py:62`, `src/django_core_micha/billing/models.py:492`, `src/django_core_micha/billing/offer_catalogue.py:79`
- Metering and settlement: `src/django_core_micha/billing/services.py:166`, `src/django_core_micha/billing/services.py:176`, `src/django_core_micha/billing/services.py:229`, `src/django_core_micha/billing/team_billing.py:202`
- System checks: `src/django_core_micha/ai_policy/apps.py` (new central removed-settings check), `src/django_core_micha/billing/apps.py`
- Pattern not to copy for the guard: `src/django_core_micha/extraction/service.py:28` (skips metering silently when `billing` is not installed)
- New tables are additive (new tables only). The group and cap tables live with `ai_policy`, so apps without the billing app also get them.
- Environment: PostgreSQL in CI, Django test settings of the core; the BCO endpoint is reached only through the transport (fake in tests).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-27 --repo django-core-micha`. Check the precondition (DCM-CHAT-46 on `main`) first.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses (requirements, engineering, tests) and `sec_review`, concurrently, on the corrected diff. No frontend.

## Verification

`tests.py --wo DCM-BILL-27 --select` once after the last fix; acceptance through `acceptance.py --repo django-core-micha --wo DCM-BILL-27`.

## Register + commit

Register through `wo.py`. No version bump, unless this is the last WO of the joint major on dcm `main`: then bump the major to the version the operator approved, as recorded under `## Gate record`.

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

## Completion
