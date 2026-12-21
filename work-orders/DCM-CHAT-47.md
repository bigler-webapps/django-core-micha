# DCM-CHAT-47 · Assistant removals for the major

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome

- Ziel: the assistant loses the features no app needs or the proposal approach makes redundant, as decided by the operator on 2026-12-21.
- Expected outcome:
  - **Shared chats are gone.** `DCM_ASSISTANT_SHARED_SCOPE` and `is_shared_scope` are removed, and every chat is private to its owner: access, the live socket group, chat lists, the turn `sender_id` field, group grants, the subscription route checks and the tool offer no longer have a shared branch. The column `AssistantTurn.sender` is dropped.
  - **Masking is Standard only.** `masking_contract.py`, `DCM_ASSISTANT_MASKING_CONTRACT` and the contracts `legacy` and `field_selection` are removed. The mode `context` (opt-out) is removed from `masking_modes.py`, `disclosure.py`, `mcp_service.py`, `completion.py`, `drivers/base.py` and `turns.py`. A workload that declares `context` is refused. `masking_selected.py` (Standard) and the detector stay.
  - **In-app code execution is gone.** `execution.py`, `DCM_ASSISTANT_EXECUTION_POLICY`, `DCM_ASSISTANT_EXECUTION_PRICING`, the execution tool in the drivers, the execution results in turns, views and MCP, and the column `AssistantTurn.execution_results` are removed.
  - **The operator route hook is gone.** `operator_route.py`, `DCM_ASSISTANT_OPERATOR_ROUTE`, its use in `turns.py` and `title.py`, and the column `AssistantTurn.operator_route_required` are removed. The subscription route itself belongs to DCM-BILL-31.
  - **Tuning knobs become constants.** `DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS` (1200), `DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT` (30 s) and the hook `DCM_ASSISTANT_PROTECTED_DERIVED_TEXT` (its default) are no longer read; behaviour stays the same.
  - **Dead setting and rotation check are gone.** `DCM_ASSISTANT_PROTECTED_TOOL_POLICY` and `rotation_confirmation.py` with `DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE` and its start hook are removed. Detector URL, credential and timeout settings stay.
  - **Removed settings fail loudly.** Each removed setting that is still set produces a Django system-check error naming the setting, so a consuming app cannot keep a silent leftover.
  - `docs/design/assistant-chat.md`, `assistant-masking.md` and `assistant-mcp.md` no longer describe the removed features.
- Existing capabilities: the existing system checks of the assistant (`dcm_assistant.E000` to `E003`), `masking_selected.py` and the detector client, the private-chat access path for non-shared scopes.

## Scope + non-goals

- In scope: the removals above in `src/django_core_micha/assistant/`, one migration dropping the three columns, the system check, the design docs, and removing or reducing the tests of removed features.
- Rollback stance: forward-only (recover with compatible code); operator decision 2026-12-21. The migration drops data; an older dcm version is not run against a migrated database.
- Explicit non-goals / do-not-touch:
  - everything DCM-BILL-31 removes or rebuilds: `limit.py`, `catalogue.py`, `subscription_route.py` as a whole, `group_chat_selection.py`, `group_chat_completion.py` as a whole, model choice, provider accounts and credentials, `COST_LIMIT`, `MODEL_LEVELS`, `COST_TO_TOKENS`, `UNKNOWN_TURN_COST_USD_MICROS`. In those files only the branches named above are removed;
  - `ai_policy/` (Billing), including its `code_execution` capability fields;
  - `DCM_ASSISTANT_TOOL_RESULT_VALIDITY` and `DCM_ASSISTANT_SETTINGS_ADMIN` stay;
  - the proposal work of DCM-CHAT-46, the ucm UI, the consuming apps (survey_app moves its shared chats to their creators in its own WO), any version bump;
  - carried row e61657f5 (DCM-PRIV-10, batched detector bounds in `masking.py`) stays open; only the two setting reads change there.
- Carried: none

## Tier · precondition / gate

- Tier 3: removes an authorization path (shared chats), drops columns with data, and removes public settings and behaviour. Effort: 7/10.
- Precondition: DCM-CHAT-46, DCM-BILL-27, DCM-BILL-32 and DCM-BILL-31 have landed on dcm `main`. Shared files with DCM-BILL-31 (`turns.py`, `drivers/base.py`, `views.py`, `subscription_route.py`, `group_chat_completion.py`): this WO merges DCM-BILL-31's changes. No version bump.

## Risks

- A shared branch left behind in one path (socket group, list, grant view) keeps a non-owner's access to another user's chat.
- Removing the Context mode in a path that falls back to sending unmasked content instead of Standard; the fallback must be refusal or Standard, never no masking.
- Dropping `execution_results` while a turn serializer still reads it breaks chat history for old turns.
- A removed setting check that only warns lets an app keep a leftover that no longer does anything.

## Required evidence

- Shared chats: a user who is not the owner cannot read, list, join the socket of, or change grants of another user's chat in a scope that used to be shared (rework `test_shared_scopes.py` into this privacy test; remove `test_shared_live_view.py` and the shared parts of `test_review_fixes_shared_structured.py`).
- Masking: a workload declaring `context` is refused; MCP and chat egress use Standard (rework `test_chat_masking_modes.py`, `test_mcp_masking_modes.py`; remove `test_mcp_field_selection.py`, `test_tool_result_validity_context.py`).
- Execution and operator route: no execution tool is offered by any driver; old turns with execution results still render (remove `test_provider_execution.py`; extend `test_completion.py`).
- System check: each removed setting, when set, produces an error naming it (new `test_removed_settings.py`).
- Migration applies on a database with data in the three columns.
- The affected backend set stays green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Shared chats: `src/django_core_micha/assistant/hooks.py:97-110`, `access.py:1-8`, `consumers.py:14`, `:45`, `turns.py:1116-1117`, `views.py:17`, `:298`, `group_grants.py:208-212`, `:242-246`, `group_grant_views.py:10`, `:39`, `subscription_route.py:57-61`, `:79-81`.
- Masking contract and Context mode: `assistant/masking_contract.py`, `masking_modes.py:10`, `:140-142`, `disclosure.py:113-116`, `:300-303`, `:371-372`, `mcp_service.py:67-71`, `:148-149`, `completion.py:47`, `:111-119`, `drivers/base.py:188-190`, `turns.py:533-560`, `:773`, `group_chat_completion.py:56`, `subscription_route.py:32-36`.
- Code execution: `assistant/execution.py`; references in `catalogue.py`, `drivers/anthropic_api.py`, `drivers/openai_api.py`, `drivers/base.py`, `mcp_service.py`, `turns.py`, `views.py`.
- Operator route: `assistant/operator_route.py`, `title.py:11`, `turns.py`.
- Knobs and dead setting: `assistant/masking.py:216-217`, `group_chat_completion.py:60`; `PROTECTED_TOOL_POLICY` appears only in tests.
- Rotation check: `assistant/rotation_confirmation.py`, `apps.py:11`.
- Models and migration: `assistant/models.py:35` (`sender`), `:51` (`operator_route_required`), `:56` (`execution_results`); next migration after DCM-CHAT-46's migration.
- System checks: add the removed settings to the central removed-settings check that DCM-BILL-27 creates in `ai_policy` (`src/django_core_micha/ai_policy/apps.py`); `assistant/catalogue.py:193-207` is gone with DCM-BILL-31.
- Unrelated `sender` fields in `messaging/` and `billing/` stay.
- Docs: `docs/design/assistant-chat.md`, `docs/design/assistant-masking.md`, `docs/design/assistant-mcp.md`.
- Tests: `assistant/tests/test_shared_scopes.py`, `test_shared_live_view.py`, `test_review_fixes_shared_structured.py`, `test_chat_masking_modes.py`, `test_mcp_masking_modes.py`, `test_mcp_field_selection.py`, `test_tool_result_validity_context.py`, `test_provider_execution.py`, `test_completion.py`, `test_actor_chat_authorization.py`.
- Environment: Django with PostgreSQL; backend test scope.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-CHAT-47 --repo django-core-micha` with `--area backend`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: requirements, engineering and tests lenses plus `sec_review`, concurrently. The diff is deletion-heavy: check the review payload size before dispatch (`reference_review_payload_size_limits`) and review in parts if it exceeds a route's limit.

## Verification

Run `work-orders/DCM-CHAT-47.acceptance.json` (T rows through `tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-47`).

## Register + commit

Register through `wo.py`; land on dcm `main` without a version bump. Tell the Billing Expertenchat when it lands (shared files).

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

## Completion
