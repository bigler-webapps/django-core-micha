# DCM-BILL-31 — Assistant on the central model release and `ai_guard`: app catalogue, levels, cost hooks and subscription evidence removed

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: the assistant chooses models only from the central release of the configuration state, pays every model call through `ai_policy.ai_guard`, and decides the Claude subscription route from superuser status and the global `operator_subscription` switch. No app-owned model catalogue or billing hook remains.
- Expected outcome:
  - This is on dcm `main` as part of the joint major (no version bump of its own).
  - **Models the user can choose:** the released models of the stored configuration state (DCM-BILL-27), with its default model, the same for every group. The user also chooses the effort among the model's released `efforts`, preselected with its `default_effort`. An unreleased model or effort is refused before any provider call.
  - **Every model call of a turn:** `ai_guard.reserve` before the provider call, then `settle` or `release`.
    - One reference per call (`chat-turn:<turn_id>:<n>`).
    - `release` only when nothing reached the provider. Otherwise `settle` with known or estimated usage (`usage_estimated=True`). There is no "uncertain" state.
    - A denial reaches the user as its code's message, without a provider call.
  - **Provider credentials:** the drivers find their key through the provider account of the model's family in the state's `providers`, using `ai_policy.resolver.source_config` and `credential_setting` for the account id. No per-route or per-model source id is read any more (assistant expert chat's request, forwarded on 2026-12-21).
  - **Claude subscription route:** open exactly to superusers while `operator_subscription` is on. Superusers are the `operator` group.
  - **Removed, with a system-check error naming each one still set:**
    - `DCM_ASSISTANT_CATALOGUE`, `DCM_ASSISTANT_ENTRY_ALLOWED`, `DCM_ASSISTANT_AVAILABILITY` and `DCM_ASSISTANT_DEFAULT_LEVEL`;
    - the model levels (`MODEL_LEVELS`) and `DCM_ASSISTANT_COST_TO_TOKENS` (the catalogue cost hook read in `views.py`);
    - `DCM_ASSISTANT_COST_LIMIT` and `DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE`.
- Existing capabilities: `ai_policy.ai_guard`, `ai_policy.groups.group_for` and the stored configuration state from DCM-BILL-27; the local state file for stacks without BCO (DCM-BILL-27).

## Scope + non-goals
- In scope, the assistant's model choice and billing (file boundary agreed with the assistant expert chat on 2026-12-21):
  - files owned here: `limit.py`, `catalogue.py`, `group_chat_selection.py`, `credentials.py`, `completion.py`, and the catalogue cost path in `views.py`;
  - files shared with DCM-CHAT-47, billing parts only: `turns.py`, `drivers/base.py`, `views.py`, `subscription_route.py`, `group_chat_completion.py`.
    - DCM-CHAT-47 removes code execution in those files, and in the last two only the branches for shared chats, masking context and the reading of `PROTECTED_DERIVED_TEXT`. Both files stay owned here.
    - DCM-CHAT-47 lands after this WO and adapts to it.
  - the removed settings are added to the central removed-settings check that DCM-BILL-27 creates in `ai_policy`; nothing of it lives in `catalogue.py`, which this WO deletes.
- Decided: `DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS` stays as the estimate for a call whose usage is unknown.
- Explicit non-goals / do-not-touch:
  - `execution.py`, `operator_route.py` and `DCM_ASSISTANT_OPERATOR_ROUTE`, masking (`masking_contract.py`, `masking_modes.py`), `disclosure.py`, `mcp_service.py`, `rotation_confirmation.py`, `group_grants.py`, `hooks.py`, `mcp_*.py`, `access.py`, `consumers.py`: all belong to DCM-CHAT-46 and DCM-CHAT-47;
  - `DCM_ASSISTANT_EXECUTION_PRICING` (that WO, together with code execution);
  - `billing/` and `ai_policy/` (DCM-BILL-27);
  - `record_ai_call`, `settle_ai_usage`, `billing/services.py`;
  - `DCM_ASSISTANT_LIMITS` (technical limits, unchanged);
  - every UI.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (AI billing of every app; who may use the subscription route is an authorization decision).
- Effort: 6/10.
- Rollback stance: forward-only (recover with compatible code); decided by the operator 2026-12-21.
- Precondition: DCM-BILL-27 and DCM-BILL-32 have landed on `main`. DCM-BILL-32 (cde0cd4) kept the `rows` keyword of `resolve_workload` and the `local_rows` path only as a transitional path for the assistant; this WO removes both and adapts every caller that still passes them: `turns.py`, `title.py`, `completion.py` and `catalogue.py` (deleted here).
- Sensitive surface approved with Gate #1: the subscription route opens only to superusers with `operator_subscription` on.

## Risks
- **A turn bypasses the guard.** A model call without `ai_guard` costs money outside every cap. Each provider call path in `turns.py` and `drivers/base.py` must go through it.
- **Shared files.** The assistant expert chat's WO changes the same three files; the second Orchestrator has to rebase its change onto the first.

## Required evidence
- Model choice:
  - only released models are offered and accepted;
  - an unreleased model is refused with `model_not_released`;
  - the chat API offers per released model its released efforts and preselects `default_effort`; an unreleased effort is refused before any provider call;
  - the default model comes from the state.
- Turns:
  - each model call reserves and settles once with its reference;
  - a provider error before any request releases;
  - an interrupted stream settles with `usage_estimated=True`;
  - a denial makes no provider call.
- Subscription route:
  - open to a superuser with the switch on;
  - closed with the switch off;
  - closed to a non-superuser.
- Provider credentials: a call uses the credential of the account that `providers` names for its family; a changed account in the state changes the credential used.
- Each removed setting still set yields its system-check error; no import of the removed code remains.
- The existing assistant suite stays green, apart from tests of removed behaviour, which go with it.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Model choice and catalogue: `src/django_core_micha/assistant/catalogue.py` (levels, `:200` cost limit validation), `src/django_core_micha/assistant/group_chat_selection.py`, `src/django_core_micha/assistant/group_chat_completion.py`
- Cost limit and catalogue cost hook: `src/django_core_micha/assistant/limit.py:38`, `src/django_core_micha/assistant/views.py:95` (`_catalogue_hook("COST_TO_TOKENS")`)
- Subscription route: `src/django_core_micha/assistant/subscription_route.py`
- `resolve_workload` `rows` / `local_rows` callers: `src/django_core_micha/assistant/turns.py`, `src/django_core_micha/assistant/title.py`, `src/django_core_micha/assistant/completion.py`, `src/django_core_micha/assistant/catalogue.py`; the keyword in `src/django_core_micha/ai_policy/resolver.py`
- Provider credentials: `src/django_core_micha/assistant/credentials.py:2`, `src/django_core_micha/assistant/completion.py:25`, lookup `src/django_core_micha/ai_policy/resolver.py:46`, `:53` (used, not changed)
- Turn billing (shared files, billing parts only): `src/django_core_micha/assistant/turns.py`, `src/django_core_micha/assistant/drivers/base.py`
- Guard, groups and state: `src/django_core_micha/ai_policy/ai_guard` and `billing.groups` and the stored configuration state, all from DCM-BILL-27 (used, not changed)
- Environment: PostgreSQL in CI; provider calls only through the existing driver fakes in tests.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-31 --repo django-core-micha`. Check the precondition (DCM-BILL-27 on `main`) first. If the assistant expert chat's WO has already landed changes in `turns.py`, `drivers/base.py` or `views.py`, map Part B against the current tree before dispatch.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-BILL-31 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. No version bump, unless this is the last WO of the joint major on dcm `main`: then bump the major to the version the operator approved, as recorded under `## Gate record`.

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

## Completion
