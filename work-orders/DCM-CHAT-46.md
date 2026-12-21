# DCM-CHAT-46 · Proposals as the only write path for AI clients

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome

- Ziel: AI clients, over MCP and in the in-app assistant, write only by creating proposals in the areas the user granted; no tool changes data directly.
- Expected outcome:
  - Every registered tool declares `ToolSpec.effect`, either `read` or `propose`. A tool without an effect or with another value is refused when the registry loads.
  - Groups in the group catalogue are functional areas only. The group field `kind` and the member field `confirmation` are gone; a catalogue that still carries either is refused. A group may contain read and propose tools. `object_scope` applies to any group.
  - A grant holds a set of effects, a non-empty subset of `{read, propose}`: per MCP connection and per chat. A tool is offered and allowed when its group is granted and its effect is in the set. This holds for MCP `tools/list` and `tools/call` and for the in-app tool offer and the authorization re-check before each tool call. Existing connections and chats behave as `{read}`.
  - The MCP consent page states whether the project offers proposal tools and accepts the chosen effects with the consent; an approval without any effect is refused. The connections API returns the effects of each connection.
  - The chat grants API returns the effects and whether proposals are offered, and stores the effects on save. The unused `reauthorize_group_ids` field is removed: a granted group grants its current available members.
  - Arguments of a propose tool that contain a masking placeholder (`[NAME_<hex>]` or `[MASKED]`) are refused with a stable error code before the handler runs, on both surfaces.
  - The effect is part of the tool's schema hash and the catalogue revision, so changing a tool's effect invalidates existing consent and chat grant snapshots.
  - MCP tool annotations follow the effect: read tools `readOnlyHint: true`, propose tools `readOnlyHint: false`, both `destructiveHint: false`.
  - `docs/design/assistant-mcp.md` and `docs/design/assistant-chat.md` describe the contract (effect, effects on consent and chat grants, offer flag, placeholder refusal code) for UCM-CHAT-36 and the consuming apps.
- Existing capabilities: the group catalogue with object scopes (DCM-CHAT-33), MCP consent snapshots with schema hash and object grants, `group_grants.tool_authorization` as the single authorization point for in-app tool calls, `mcp_service._validate_arguments`. `SHARED_CAPABILITIES.md` lists no proposal mechanism; maana keeps its own proposal model.

## Scope + non-goals

- In scope: `ToolSpec`, registry validation, group catalogue validation and revision, chat and MCP grants with effects (additive model fields and migration), MCP action catalogue, consent GET/POST, connections list, tool annotations, in-app tool offer and authorization, placeholder refusal, contract docs, tests.
- Explicit non-goals / do-not-touch:
  - the proposal model, before/after view, adopt and discard with re-check, and the limit of 50 open proposals per user and app: each app owns them;
  - the removals of DCM-CHAT-47 (shared chats, masking contracts and Context mode, code execution, operator route, unused settings, detector rotation check);
  - anything owned by Billing (DCM-BILL-27 to -31), including model choice, provider accounts and credentials;
  - the ucm user interface (UCM-CHAT-36) and app adoption (maana, hram, cockpit, Cinevia declare `effect` in their own WOs);
  - the KI-Vorprüfung; any version bump (the last WO of the series sets the major the operator approves).
  - carried row e201754c (DCM-PRIV-10, `_mask_egress` static_text precedence) stays open: masking egress is not changed here.
- Carried: none

## Tier · precondition / gate

- Tier 3: changes the authorization decision for MCP and in-app tool calls and a public contract (`ToolSpec`, group catalogue format). Effort: 7/10.
- Precondition: none. Lands first on dcm `main`, before DCM-BILL-27 and the rest of the joint major (UCM-CHAT-36 depends on it). DCM-BILL-31 and DCM-CHAT-47, which share `turns.py`, `drivers/base.py` and `views.py`, land after it and merge its changes. No version bump.

## Risks

- A propose tool offered under a read-only grant gives a client a write path the user did not grant; every offer and call path must check the effect, the in-app re-check included.
- Placeholder refusal that misses a nested string lets masked tokens reach stored data.
- A consent POST that defaults to `propose` when the field is missing widens access; the default is `{read}`.
- Consumers are pinned; the breaking `ToolSpec` and catalogue changes reach them only with the major and their own app WOs.

## Mandatory prototype acceptance criteria

Prototype: `ui-core-micha/work-orders/assets/app-prototype.html@eb8f61d`, scene `?scene=consent-propose`, checklist section `#cp-acceptance`.
Covered screens: the screens belong to UCM-CHAT-36. This WO supplies the backend behaviour behind them.
Adopted criteria: PROP-T1 (the submitted access matches the selected effects; approval without effect refused) and PROP-T6 (a granted area grants its current available members) as backend behaviour. PROP-V1 to PROP-V4, PROP-T4 and PROP-T5 are adopted by UCM-CHAT-36.

## Required evidence

- Effect contract: a tool without or with an unknown `effect` is refused; a catalogue with `kind` or `confirmation` is refused (extend `test_group_catalogue_validation.py`, `test_tools_for_chat.py`).
- Effects gate both surfaces: with `{read}` no propose tool appears in MCP `tools/list` and a `tools/call` to one is refused; with `{read, propose}` both kinds appear; with `{propose}` only propose tools appear. The same three cases for the in-app offer and `tool_authorization` (extend `test_mcp_actions.py`, `test_mcp_permissions.py`, `test_group_authority.py`).
- Consent POST: missing effects field stores `{read}`; each chip combination is stored; approval without effect refused (PROP-T1; extend `test_mcp_oauth.py`).
- Chat grants: effects round-trip through GET/PUT; `reauthorize_group_ids` refused as an unknown field; a member added to a granted group is effective without re-saving (PROP-T6; extend `test_group_authority.py`).
- Placeholder refusal: a propose call whose arguments contain `[MASKED]` or a `[NAME_…]` token at any depth is refused with the documented code and the handler is not called, over MCP and in-app (new `test_propose_placeholders.py`).
- Changing a tool's effect changes its schema hash and the catalogue revision (extend `test_mcp_actions.py`).
- The affected backend set stays green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Tool contract: `src/django_core_micha/assistant/hooks.py:8` (`ToolSpec`), `:39-43` (registry validation), `:90` (`tools_for_chat`).
- Group catalogue and chat grants: `assistant/group_grants.py:9`, `:55-99` (validation, kind, confirmation), `:100` (revision), `:105-113` (default and effective ids), `:159-184` (projection, save), `:207-238` (authorization).
- Chat grants API: `assistant/group_grant_views.py:14-31` (serializer), `:44-60` (GET/PUT).
- Models: `assistant/models.py:5` (`AssistantChat`), `:89` (`MCPConnection`); next migration after `assistant/migrations/0022_group_selection_binding.py`.
- MCP catalogue: `assistant/mcp_actions.py:92-118`, `:141-165` (display groups), `:189` (schema hash), `:199-230` (write exclusion today).
- MCP consent and connections: `assistant/mcp_views.py:148-215`, `:278-300`.
- MCP calls and annotations: `assistant/mcp_service.py:15` (argument validation), `:137` (`invoke_mcp_action`); `assistant/mcp_protocol.py:66`, `:145`.
- In-app tool calls: `assistant/drivers/base.py:141-167` (`invoke_tool`, authorization re-check).
- Placeholder formats: `assistant/masking.py:89-94`, `assistant/masking_selected.py:168`.
- Contract docs: `docs/design/assistant-mcp.md`, `docs/design/assistant-chat.md`.
- Tests: `assistant/tests/test_group_catalogue_validation.py`, `test_group_authority.py`, `test_mcp_actions.py`, `test_mcp_permissions.py`, `test_mcp_oauth.py`, `test_tools_for_chat.py`, `test_tool_handlers.py`, `test_mcp_object_grants.py`, `test_object_grants.py`; fixtures in `assistant/tests/mcp_test_support.py`.
- Contract consumer, not edited here: ui-core-micha UCM-CHAT-36.
- Environment: Django with PostgreSQL; backend test scope.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-CHAT-46 --repo django-core-micha` with `--area backend`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: requirements, engineering and tests lenses plus `sec_review`, concurrently on the same diff. No `ui_review` (no frontend in this repo's diff).

## Verification

Run `work-orders/DCM-CHAT-46.acceptance.json` (T rows through `tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-46`). PROP-T1 and PROP-T6 are covered by the T rows; the PROP-V rows belong to UCM-CHAT-36.

## Register + commit

Register through `wo.py`; land on dcm `main` without a version bump. Tell the Billing Expertenchat when it lands (shared files `turns.py`, `drivers/base.py`, `views.py`).

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

## Completion
