# Assistant chat contract

`django_core_micha.assistant` is opt-in. Add it to `INSTALLED_APPS`, mount `django_core_micha.assistant.urls` under an application-selected REST prefix, and include `django_core_micha.assistant.routing.websocket_urlpatterns` in the authenticated Channels router. The app owns prompts, read-only tools and scope authorization; the models come from the central configuration state (see Model choice and usage accounting). The core enforces scope access; every chat is private to its owner (shared chats do not exist).

## Centrally managed AI policy

See [Protected assistant disclosure](assistant-masking.md) for the opt-in masking profile, detector and protected response contracts.

Enrolled deployments also add `django_core_micha.ai_policy` and run its migrations. Set `DCM_AI_POLICY_ENABLED`, `DCM_AI_POLICY_APP_ID`, `DCM_AI_POLICY_ENVIRONMENT`, the trusted HTTPS `DCM_AI_POLICY_BASE_URL`, and a dedicated `DCM_AI_POLICY_ENROLLMENT_CREDENTIAL` through the app's deployment settings. `DCM_AI_POLICY_SOURCES` maps the provider account IDs named by the state's `providers` to a trusted driver, display label and `credential_setting` used locally to resolve a server-side model credential.

Run `manage.py sync_ai_policy --watch` as a deployment-managed worker to maintain contact even when no chat is open. It fetches the app's whole AI configuration state from `GET /api/app-config/` (ETag, `304` leaves the stored copy unchanged) and keeps the last good copy during a transport outage. It fetches once at its start and then every 60 seconds, also after a failed fetch. There are no revisions or acknowledgements. Without a received state, every model call is denied `not_served`.

With BCO configured the same `--watch` worker also reports the app's AI costs, at its start and then every 55 minutes (`PUT /api/app-config/ai-usage/`): for the current and the previous month, per paying account the sum in USD and the part that was free of charge, and nothing else. A team call counts for the account that pays the team; a call of a team whose row is gone is left out, and so is a call that finishes only after its reservation was closed as abandoned. Every report carries the full sums, so a failed one is made good by the next; a failure is logged with its status and code and disturbs neither AI calls nor the configuration. No setting and no billing app is needed. A single run without `--watch` does not report.

The shared receipt reader chooses among the released models of the stored configuration state; `DCM_RECEIPTS_AI_POLICY_CATALOGUE` was removed. `DCM_RECEIPTS_DISCLOSED_PROVIDERS` lists the providers covered by the receipt disclosure (`openai`, `anthropic`); when unset, only `DCM_RECEIPTS_PROVIDER` is eligible. The state's default model is used when its family is disclosed, otherwise the first released model of a disclosed family, with the account of the state's `providers` for that family. Invalid settings or an undeclared route are refused before dispatch. `DCM_RECEIPTS_EFFORT` must be released for the selected model. A missing or unreleased model makes recognition unavailable before any provider receives the document.

The revisioned policy path (`families`, `allowed`/`standard`, the group selection and its `policy: {revision}` catalogue field, `verified_execution`, Access v1/v2 and `DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT`) is removed. The assistant always runs on the central state: the model release, tiers, efforts, provider account per family and default model are read through `ai_policy.app_config`; a model is offered only when its provider account is configured here through `DCM_AI_POLICY_SOURCES`. Without a received state (or local state file) every call is denied `not_served`.

Direct workloads call `django_core_micha.ai_policy.resolver.resolve_workload(user, *, model=None, effort=None, eligible=None)` immediately before dispatch, supplying the workload's existing eligibility callback when needed. The returned route and credential are server-only. Continue to apply consent, access, data and cost checks around that boundary. For async work, run the resolver through `sync_to_async`.

`ai_policy.ai_guard` (`reserve`, `settle`, `release`) checks the release, the served flag, the monthly USD cap and the token payment. Every assistant provider request passes it (see Model choice and usage accounting); the extraction call sites are wired in DCM-CHAT-47. The settings `DCM_AI_USAGE_SETTLEMENT_HOOK`, `DCM_ASSISTANT_USAGE_HOOK` and `DCM_BILLING_OPERATOR_ATTESTATION` no longer exist; setting one fails the system check.

### Managed document extraction

The receipt reader takes a released model of a disclosed provider family whose released efforts include `DCM_RECEIPTS_EFFORT` (see above). If no model qualifies or the route becomes unavailable before dispatch, extraction fails without trying another source or subscription. Receipt consent, provider disclosure and cost limits still apply. This option requires neither Assistant nor Billing and grants no chat or completion access.

## App hooks and settings

- `DCM_ASSISTANT_SYSTEM_PROMPT_BUILDER(chat) -> str`
- `DCM_ASSISTANT_TOOL_REGISTRY -> iterable[ToolSpec]`; each tool has `name`, `label`, `description`, `input_schema`, a required `effect` (`"read"` or `"propose"`, see Private chat group grants), and `handler(user, chat, arguments, trust_class) -> (content, sources)`. A handler may be synchronous or asynchronous. Synchronous handlers run in a worker thread and may use the Django ORM; asynchronous handlers are awaited. `sources` is a list of `{label, reference}` records. v1 trust class is always `cloud`.
- `DCM_ASSISTANT_TOOLS_FOR_CHAT(chat) -> iterable[ToolSpec] | None`: optionally choose the exact tool set (each tool declares `effect` `read` or `propose`) registered for each chat; the chat's grant of effects then decides which of them are offered. The chat includes its `scope`. A returned iterable, including an empty one, is that chat's complete tool set. Returning `None` uses `DCM_ASSISTANT_TOOL_REGISTRY` for an unscoped chat and offers no tools for a scoped chat. If this hook is unset, the global registry applies to every chat, preserving existing behavior. Tool names and input schemas use the same validation as the global registry. Tool handlers receive the chat and can use `chat.scope` to bind reads to that scope. Build a scope-specific system prompt with the existing `DCM_ASSISTANT_SYSTEM_PROMPT_BUILDER(chat)` hook.
- `DCM_ASSISTANT_SCOPE_PERMISSION(user, scope) -> bool`; empty scope is allowed by default.
- `DCM_ASSISTANT_CLIENT_CONTEXT(chat, user, context) -> dict`; optional validation and normalization for client-supplied context. Rejection is returned as `invalid_frame`.
- `DCM_ASSISTANT_TURN_CONTEXT(chat, user, message, turn[, client_context]) -> str | None`; called before each provider turn. Its text is sent only with that turn and is not stored in history.
- `DCM_ASSISTANT_AFTER_TURN(chat, user, turn, text) -> None | str | AfterTurnResult`; may replace the saved answer and return app frames. `AfterTurnResult` has `text`, `frames`, and optional `repair` feedback. A repair asks the core to make a follow-up provider call; after `max_repair_rounds` the hook result is used as fallback (its text, or the last raw answer). each frame has `name` and JSON-serialisable `payload`.
- `DCM_ASSISTANT_TURN_VALIDITY(chat, user, turn) -> bool`; checked during a running provider turn.
- `DCM_ASSISTANT_BILLING_PROJECT(user, chat) -> str | None`: optional. Returns the app's project reference of a chat, so that the team pool of a bound project, or with `DCM_BILLING_PROJECTS` of a project the team's payer owns, pays its model calls (see Model choice and usage accounting, and billing.md, Which tokens pay). When that setting is used and the app cannot name the owner, the call is refused `project_owner_unavailable` before any provider call. The reference comes from the app's server side only; never take it unchecked from a client. A hook that raises or returns anything else than a string or `None` ends the request with `accounting_unavailable` before any provider call; a title or summary is then skipped.
- `DCM_ASSISTANT_SUBSCRIPTION_ALLOWED(user, chat) -> bool`: optional. Narrows the Claude subscription route per chat and never opens it: the route needs an active superuser, the `operator_subscription` switch and an own chat as without the hook, and then this `True` as well. Where the hook refuses, a `claude` model runs on the API route under the caller's cap, for the chat's turns, title and summary alike; the chat stays usable and the refusal is no error. The hook is asked wherever the route or its evidence is checked for a chat, also while a call is running: an answer that changes then ends the call as a lapsed grant does, and the next turn uses the API route. A hook that raises or returns anything else than a bool refuses. At chat creation the hook gets a chat that is not stored yet: `owner` and `scope` are set, and its `pk` is a fresh UUID without a row. The catalogue and the status have no chat and report the route of the user; completions an app starts itself have no chat either and are the app's own decision. The core knows no project: which chats to allow is the app's rule.
- In-app code execution does not exist (removed in DCM-CHAT-47): no driver offers a code execution tool, a turn has no `execution_results`, and `DCM_ASSISTANT_EXECUTION_POLICY` and `DCM_ASSISTANT_EXECUTION_PRICING` fail the system check when set.
- `DCM_ASSISTANT_PROMPT_VERSION`: optional integer or string. Changing it rebuilds the next Claude CLI session.
- The Claude subscription route (`claude_cli`) carries protected content only under Standard masking (a declared `WorkloadMasking` naming the route) with per-call evidence (the route is open to the user right now) and never resumes a CLI session there (see assistant-masking.md, Claude subscription route).
- `DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS` (default `50000`): the charge of a provider request whose usage was never reported (see Model choice and usage accounting).
- `DCM_ASSISTANT_LIMITS`: optional mapping overriding `frame_rate_window`, `frame_rate_count`, `max_concurrent_turns`, `max_turns_per_user`, `max_message_length`, `max_prompt_bytes`, `max_output_bytes`, `provider_timeout`, `idle_timeout`, `heartbeat_seconds`, `stale_turn_seconds`, `max_tool_calls`, `access_recheck_seconds` (default 1), `session_rebuild_tokens` (default 200000), `max_client_context_bytes` (default 65536), `max_repair_rounds` (default 2), `context_limit_tokens` (default 40000), and `summary_keep_turns` (default 6).
- Credentials: API keys come only from the resolved workload (the setting named by `DCM_AI_POLICY_SOURCES` for the provider account of the state's `providers`); the one credential setting the assistant reads itself is `CLAUDE_CODE_OAUTH_TOKEN`, the key of the Claude subscription route. Per-user credentials are deferred. Every provider request reserves and settles through `ai_policy.ai_guard`; a denial is the guard's code (`not_served`, `model_not_released`, `monthly_cap_reached`, `insufficient_tokens`, `unpriced_route`, and with `DCM_BILLING_PROJECTS` `project_owner_unavailable`).

**Allowed error codes of a protected call.** When a completion with protected content, or a protected chat turn, fails because the call could not be admitted or paid, the caller gets the reason: `not_served`, `model_not_released`, `monthly_cap_reached`, `insufficient_tokens`, `unpriced_route`, `accounting_unavailable`, `quota_exceeded` or `project_owner_unavailable`, in the raised error, the stored turn and the turn frame. The list is closed (`drivers.base.REFUSAL_CODES`); a new code is hidden until it is added there. Every other failure of a protected turn, and every other provider or driver error of a protected completion, is `protected_content_unavailable`, a lost access is reported as before, and no text, trace, provider detail or exception message goes with a code.

**No stored responses.** Every Responses request of the `openai_api` route (chat turns and their tool rounds, titles, summaries, completions) is sent with `store: false`; no setting, workload or caller option changes that. This does not cover OpenAI's abuse-monitoring logs, which OpenAI keeps for up to 30 days regardless.

`DCM_ASSISTANT_STRUCTURED_TURNS=True` suppresses `delta` frames and sends only the final answer.

`django_core_micha.assistant.completion.acomplete(user, *, prompt, system="", model=None, effort=None, purpose="completion", response_schema=None, reference="", resolved=None, team=None, route_chat=None)` (`route_chat` is set by the core for a chat's title and summary, so that the chat's subscription rule applies) and its synchronous `complete` wrapper make one bounded, non-persistent completion through the released models, the workload resolver, timeout, and `ai_guard`; every provider request reserves with the reference `<reference>:<n>`. An omitted model is the state's default model; an unreleased model is `DriverError("model_not_released")`, an unreleased effort `DriverError("invalid_selection")`. The result is `CompletionResult(text, usage, data, usage_reported, pool_fallback)`; without `response_schema`, `data` is `None`. `team` is the app's project reference (a string or `None`); every provider request of the call, repair rounds included, reserves with it, and `pool_fallback` is true when the own tokens paid at least one of them because the team pool could not cover it.

**Structured completion (DCM-CHAT-15).** With `response_schema`, `data` is a JSON object that has been parsed and validated against the schema. A schema must pass `extraction.schema_contract.validate_schema` and the completion subset, otherwise `DriverError("invalid_schema")` is raised before any provider call:
- the root is `type: "object"`;
- only the keywords `type`, `properties`, `required`, `additionalProperties`, `items`, `enum`, `const`, `anyOf`, `description` and `title` are used;
- every object has `additionalProperties: false`, and its `required` lists all of its properties (an optional value is an `anyOf` with `{"type": "null"}`).

How each driver produces the answer:
- `openai_api` sends the schema as Responses `text.format` (`json_schema`, strict).
- `anthropic_api` sends it as `output_config.format`.
- `claude_cli` passes `--json-schema` when the installed CLI offers it, and otherwise puts the schema in the prompt.

The core validates every answer itself. If an answer is not valid JSON or fails validation, the core makes up to `max_repair_rounds` repair calls (default 2), each carrying the validation error; after that it raises `DriverError("invalid_output")`. Every call keeps its own provider timeout and output cap and is its own `ai_guard` request (its own reference), so a denied reservation ends the completion with the guard's code. `usage` is summed over all calls.

## REST

All paths below are relative to the mount prefix. Every endpoint requires authentication. Chat reads, writes, turns and deletes are owner-only and scope-checked. Missing chats and chats of another user return 404.

| Method and path | Contract |
| --- | --- |
| `GET /assistant/catalogue/` | `{ "default": {"model": id, "effort": default_effort}|null, "entries": [entry] }`, `no-store`. Entries are the released models of the configuration state that the user can run (a credential is configured for the model's provider account). Entry: `{id, model, family, provider, tier, efforts, default_effort, default, route}` where `id` and `model` are the model id, `default` marks the state's default model and `route` is `api` or `subscription`. |
| `GET /assistant/status/` | `{ "status": "available"|"unavailable", "reason": "not_served"|"no_model_enabled"|null }`. `not_served` when the state is absent or not served; `no_model_enabled` when no released model can be run by the user. |
| `GET /assistant/status/?scope=<scope>` | The same answer; a scope the user may not access answers 404 `not_found`. |
| `GET /assistant/chats/?cursor=&limit=&archived=false&scope=` | `{ "results": [chat], "next": string|null, "has_more": bool }`; optional scope filters the list and must pass scope permission (otherwise 404). The cursor is bound to scope. |
| `POST /assistant/chats/` | JSON `{title?, scope?, model?, effort?}` (any other key is 400 `invalid_request`); returns chat, 201. An omitted model uses the state's default model, an omitted effort the model's `default_effort`. An unreleased model is 400 `model_not_released`, an effort the model does not release 400 `invalid_selection`. The chat stores the resulting route, provider account and provider from the resolved workload. |
| `GET/PATCH/DELETE /assistant/chats/{chat_id}/` | PATCH accepts title, archived boolean, and/or `model`/`effort` (the same selection rules and errors as the create); any other key is 400 `invalid_request`. Restore an archived chat with `{"archived":false}`. Other archived writes return 409 `archived`. DELETE returns 204 and removes the CLI session directory. |
| `GET /assistant/chats/{chat_id}/turns/?cursor=&limit=` | `{ "results": [turn], "next": string|null, "has_more": bool }`, oldest-to-newest within each page; the first page also has `summary` (`{up_to_seq,text,created_at}` or null). |

Only the owner may list, read, send, rename, re-select, archive, restore and delete a chat, and the scope permission is required in every case. Usage contains normalized non-cached `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens` and `context_tokens` (prompt tokens from the last provider call). WebSocket group frames carry only the owner's own title updates and each socket rechecks its scope access before delivery. A `stop` frame cancels only the turn started on that same connection.

Chat JSON fields: `id`, `scope`, `title`, `title_source`, `archived_at`, `driver` (the route the selection resolved to), `model`, `effort`, `created_at`, `updated_at`. Turn JSON fields: `id`, `seq`, `user_text`, `assistant_text`, `state`, `error_code`, `sources`, `tool_steps`, `effort`, `usage` (`null` while no usage was reported), `pool_fallback` (boolean), `provider`. Timestamps are ISO-8601 UTC strings. A reported usage carries `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens` and `context_tokens`, with zero values when the provider omits details.

Cursors are opaque Django-signed values with a one-hour lifetime. Their signed body binds the cursor to the endpoint kind, owner, chat (for turn pages), archive filter and page size. Clients must pass the returned cursor unchanged; malformed, expired, tampered or cross-query cursors return HTTP 400 `{ "code":"invalid_cursor", "error":"invalid_cursor" }`.

REST errors use `{ "code": code, "error": code }`. Selection errors return 400 `model_not_released` or `invalid_selection`; archived writes return 409 `archived`; foreign or missing resources return 404.

## Model choice and usage accounting

**Models.** The assistant chooses only among the released models of the central configuration state (`ai_policy.app_config`: `models()`, `default_model()`, `providers()`, `operator_subscription()`, `served()`). The stored state is the same for every group. There is no app catalogue, no model level, no admin model or limit endpoint and no per-user period limit; the settings `DCM_ASSISTANT_CATALOGUE`, `DCM_ASSISTANT_ENTRY_ALLOWED`, `DCM_ASSISTANT_AVAILABILITY`, `DCM_ASSISTANT_DEFAULT_LEVEL`, `DCM_ASSISTANT_MODEL_LEVELS`, `DCM_ASSISTANT_COST_TO_TOKENS`, `DCM_ASSISTANT_COST_LIMIT` and `DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE` were removed and fail the system check when still set. A model is offered to a user only when its provider account has a credential configured here. The user chooses the model and its effort among the model's released `efforts`; the effort is preselected with the model's `default_effort`. An unreleased model is refused with `model_not_released`, an unreleased effort with `invalid_selection`, in both cases before any provider call. A chat whose stored model is no longer released is switched to the state's default model when its next turn starts.

**Routes and credentials.** A model of the `claude` family runs on the Claude subscription route (`claude_cli`, key `CLAUDE_CODE_OAUTH_TOKEN`, billing source `subscription`) while the route is open: the user is a superuser (billing group `operator`), the state's `operator_subscription` switch is on and, for a chat, `DCM_ASSISTANT_SUBSCRIPTION_ALLOWED` (when set) returns `True`. Otherwise it runs on `anthropic_api`, and a model of the `openai` family on `openai_api`, with the credential `ai_policy.resolver.resolve_workload` takes from the provider account of the state's `providers`. The route is decided at every turn start and every call and is never cached on a chat; a closed route is simply not used. A changed provider account in the state changes the credential used on the next call.

**Usage accounting.** Every provider request (each round of a tool-use loop, each one-shot completion and each repair round) passes `ai_policy.ai_guard`: `reserve` before the request is sent, then exactly one of `settle` or `release`. A chat turn uses the reference `chat-turn:<turn_id>:<n>` with `n` counting the requests of the turn; completions, summaries and titles use `<their reference>:<n>`. `release` happens only when nothing reached the provider (an error before the request was sent, a cancellation before sending, a 4xx answer the provider does not bill). Any other end settles the reported usage or, when none was reported (interrupted stream, error after the request left, no usage frame), an estimate: the prompt's estimated input tokens and as many output tokens as make the charge equal `DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS` (default `50000`, an integer micro-USD amount) at the model's price card, never more than the reserved maximum. A refusal reaches the user as the error code `not_served`, `model_not_released`, `monthly_cap_reached`, `insufficient_tokens`, `unpriced_route` or, with `DCM_BILLING_PROJECTS`, `project_owner_unavailable`, and an accounting failure as `accounting_unavailable`; no provider call is made in either case. The turn's `cost_usd_micros` is computed from the price table for display only.

**Team pool.** The project reference of `DCM_ASSISTANT_BILLING_PROJECT` is asked once per turn and passed as `team` to every reservation of the turn (tool rounds and repairs) and of its summary, on all three drivers; the title asks the hook again for its own request. Without the hook no `team` is passed. The turn's `pool_fallback` is true when the own tokens paid at least one of its own requests (`chat-turn:<turn_id>:<n>`) because the pool could not cover it; a request that was released paid nothing. The title and the summary are separate requests and do not set it. The guard decides who pays (billing.md, Which tokens pay).

**Tool steps.** Turn JSON carries `tool_steps: [{"name", "label"}]`, the tools used by the turn in order, from the stored tool trace. Live `tool` frames are unchanged. Sources stay in `sources`.

## WebSocket

Route: `ws/assistant/chats/<chat_id>/`. The consumer inherits `BaseSecureConsumer`; unauthenticated sessions close with 4401 and owner/scope failures close with 4403. A live session is rechecked for every frame. More than `frame_rate_count` frames during `frame_rate_window` seconds closes with 4429. Archived chats accept the connection for history but reject `send` with an `archived` error.

Client frames:

```json
{"type":"send","message":"Question text","context":{"draft":"unsaved data"}}
{"type":"stop"}
```

Server frames:

```json
{"type":"history","chat_id":"uuid","turns":[turn],"summary":{"up_to_seq":3,"text":"...","created_at":"..."}}
{"type":"delta","text":"partial answer"}
{"type":"tool","phase":"start","name":"tool_name","label":"Searching"}
{"type":"tool","phase":"end","name":"tool_name","label":"Searching","sources":[{"label":"Document","reference":"ref"}]}
{"type":"turn","turn":{"id":"uuid","seq":1,"user_text":"...","assistant_text":"...","state":"completed","error_code":null,"sources":[],"effort":"medium","usage":{"input_tokens":1,"output_tokens":1,"cache_read_tokens":0,"cache_write_tokens":0,"context_tokens":1},"pool_fallback":false,"provider":"openai"}}
{"type":"notice","code":"history_rebuilt"}
{"type":"notice","code":"history_trimmed","left_out":2}
{"type":"notice","code":"summarised","up_to_seq":3}
{"type":"app","name":"change_proposals","payload":{}}
{"type":"error","code":"monthly_cap_reached"}
```

Allowed error codes: the `ai_guard` denials `not_served`, `model_not_released`, `monthly_cap_reached`, `insufficient_tokens`, `unpriced_route` and `project_owner_unavailable` (only with `DCM_BILLING_PROJECTS`), `accounting_unavailable`, `quota_exceeded` (the provider rejected the request for its own rate limit), `provider_error`, `timeout`, `prompt_too_long`, `invalid_output`, `invalid_frame` (malformed or oversized client frame or context), `security_violation`, `not_configured`, `rate_limited`, `invalid_selection`, `archived`, `turn_active`, `cancelled`, `protected_content_unavailable` (protected processing or authorisation failed), and `unavailable`. Provider details and stderr are never sent to clients. Tool activity uses only registered labels; tool sources are persisted in the final turn trace and flattened into final `turn.sources`. App frames are delivered to the chat owner before the final `turn` frame.

## Lifecycle and provider security

One generating turn per chat is enforced by a partial unique constraint. Heartbeats refresh at the configured interval; stale rows reconcile on chat access and with `assistant_reconcile_turns`. A user title is never overwritten by automatic first-turn naming. The first successful turn uses a shortened question as its fallback; after its final turn frame, a socket may request a plain title from a completion on a released `schnell`-tier model of the chat's provider family at its lowest released effort (no such model: no title). Protected input, a denied reservation, unavailable routes or failed completion retain the fallback. The title work runs independently of the active turn and emits one `chat` notification with the chat-list payload when the automatic title changes, including the fallback. Private chat turn frames stay local, while the chat notification reaches authorized connections. Non-socket turn callers retain the final turn as their last frame. Provider switching and missing CLI sessions rebuild history from stored completed turns; history rebuilds trim oldest turns to `max_prompt_bytes` and emit `history_trimmed`. Claude CLI sessions rebuild when accumulated input tokens exceed `session_rebuild_tokens` or the configured prompt version changes. While a provider stream runs, scope permission, session validity, and the optional turn-validity hook are rechecked at `access_recheck_seconds`; lost access cancels the turn and closes the socket with 4403. CLI sessions live in per-chat 0700 directories; CLI stdin receives the prompt, built-in tools are disabled with `--tools ""`, and an init event must exactly match the MCP tool allow list or fail closed. Before init, system events other than init are ignored; any other event before init and any incorrect init fail closed. If a resumed CLI session fails before init, the session reference is discarded so the next turn starts fresh and rebuilds history from stored turns. Its child environment is allow-listed and excludes `ANTHROPIC_API_KEY`; stderr stays server-side. A cancelled or failed process tree is killed through the injectable kill function.
## Tool authorization

Apps must check current access and release eligibility on every tool lookup. Results already returned to the provider remain available during the current answer, including continuations. Chat access continues to be rechecked during the turn. Claude CLI uses the existing tool allow list and session rules.

# Private chat group grants (integration contract)

**Tool effect (required).** Every `ToolSpec` declares `effect`: `"read"` (returns data) or `"propose"` (only creates a proposal that the user adopts or discards in the app; no tool changes data directly). A tool without `effect`, or with any other value, makes the registry invalid (`invalid_tool_registry`, the turn fails before the provider is called). The effect is part of the tool's MCP schema hash and of `catalogue_revision`, so changing it invalidates consent snapshots and the revision a client holds. The proposal model, its before/after view, adopt and discard, and the limit of open proposals are owned by each app.

An app may register `DCM_ASSISTANT_GROUP_CATALOGUE(chat, user)` returning groups with unique IDs, labels and members. A group is a functional area only and may list both `read` and `propose` tools; the retired group field `kind` and member field `confirmation` are refused (`invalid_group_catalogue`), not ignored. Members have unique IDs, labels, a boolean `available`, optional `tools` and `selectors` lists, and an `unavailable_reason` when unavailable. A group may carry `object_scope`; it applies to any group.

A private chat stores enabled group IDs, or null for all groups, and a set of **effects**, a non-empty subset of `{"read", "propose"}` (`effect_grants`; chats that existed before default to `["read"]`). A granted group grants its current available members, so a member added later is effective without a new save. Each tool offer, invocation and selector access intersects the enabled groups with the current catalogue's available members; a tool is offered and allowed only when its group is granted **and** its effect is in the chat's effects. The same check runs in the authorization re-check before every tool call (`group_grants.tool_authorization`). Where no private grant exists (an app without a catalogue) only `read` tools are offered and run. Availability remains an app authorization upper bound. Changes apply to the next offer or invocation; running answers and existing history are unchanged.

`GET assistant/chats/<uuid>/group-grants/` returns `supported`, `grant_revision`, `catalogue_revision`, `effects` (sorted `read` before `propose`), `offers_proposals` and `groups`, including group `enabled` and `editable` and member `effective`. Groups carry no `kind` and members no `confirmation`. `offers_proposals` is `true` when an available catalogue member lists a registered `propose` tool; a client shows the effect choice only then. An unconfigured app returns `{"supported": false}`. Only the owner of a private, non-archived chat may access this endpoint.

`PUT` accepts `group_ids`, `grant_revision`, `catalogue_revision` (accepted for client compatibility and ignored), optional `effects` and optional `object_selection`; any other field, including the removed `reauthorize_group_ids`, returns HTTP 400 `{"code": "invalid_request", "error": "invalid_request"}`. A save replaces the enabled set and the effects. `effects` must be a non-empty, duplicate-free list drawn from `read` and `propose`, otherwise HTTP 400 `invalid_request`; a missing `effects` stores `["read"]`, so a save never widens the grant by omission. A stale grant revision returns HTTP 409 with `{"code": "stale_grants", "error": "stale_grants"}`. Archived chats return the existing archived conflict and non-owner chats return 404. `TURN_CONTEXT` hooks receiving private chat data should accept `allowed_selectors` and restrict access accordingly.

**Placeholder refusal.** Arguments of a `propose` tool are scanned before the handler runs: any string value or dict key, at any depth, that contains a masking placeholder (`[NAME_<hex>]` or `[MASKED]`) is refused and the handler is not called. In the app the turn fails with the stable error code `proposal_placeholder_refused` (the same `DriverError` code mechanism as `access_lost`; a turn with active masking reports `protected_content_unavailable` instead, as for every failure in such a turn); over MCP the tool result is `isError: true` with `structuredContent {"error": "proposal_placeholder_refused"}`. Masked data must never reach stored proposals, so an assistant has to ask for the real value instead. `read` tools are not scanned.
# Protected submitted input

Apps can require masking with `DCM_ASSISTANT_PROTECTED_INPUT` and `ProtectedInputSpec`; see [assistant masking](assistant-masking.md#server-integration). OpenAI API and Anthropic API requests, replay and repairs use the masked representation. Unverified legacy turns and existing summaries refuse reuse with a `protected_history_unverified` notice; the app can start a fresh chat. The app keeps the stored submitted input, and the chat display follows [Chat display](assistant-masking.md#chat-display-ucm-chat-24).


### Revalidating plain tool results

A tool handler may return `ToolResult(content, sources, validity_reference)` from
`django_core_micha.assistant.hooks` instead of its usual `(content, sources)` pair.
The reference is a non-empty opaque string chosen by the app; it must contain no
result text or secrets and must identify the authorization to recheck. Configure
`DCM_ASSISTANT_TOOL_RESULT_VALIDITY` as a server-side callable `(chat, user,
references) -> list[bool]`, with one boolean per reference in the same order.
Missing hooks, exceptions, and malformed answers invalidate every reference.

Before each Anthropic or OpenAI continuation, referenced results are checked.
Invalid content is replaced with `This material is no longer released.`; the
model may request the material again, subject to the tool's own authorization.
Unreferenced results retain their existing behaviour. CLI sessions record only
references with the completed turn. Before resuming, all references carried by
the session are checked; any invalid reference rebuilds the session from stored
text history, which does not replay tool results. During a CLI turn, the regular
access watcher checks gathered references and cancels on invalidity. Previously
generated assistant answers are not retroactively redacted, and text the model
itself wrote earlier in the turn, including tool-call arguments that restate
released material, is not replaced either. A referenced result on the CLI route
is checked once more when the bridge returns it, so a reference that is already
invalid never reaches the CLI. Structured repair
and summaries retain their existing behaviour; neither replays tool results on
the API routes.


### Object scopes

A group catalogue may return `{"groups": [...], "object_scopes": [...]}`. Each scope has an `id`, `label`, and current `objects` with `id` and `label`; read groups may reference one scope by `object_scope`. Catalogues allow at most 10 scopes and 500 objects per scope. Object changes do not alter the catalogue revision.

When scopes exist, group-grants GET includes `object_scopes` with each scope, its objects, and its stored `selection`. PUT accepts `object_selection`, mapping scope IDs to `"all"` or lists of current object IDs, alongside the group IDs and revision. Unknown IDs are rejected. Omitted scopes select no objects after a save. An unset selection grants no objects until a selection is saved. `all` includes objects added later; explicit selections are intersected with current objects. Missing or malformed stored selections resolve to no objects.

For scoped catalogues, the turn-context hook receives `allowed_objects` and tool handlers receive `chat.allowed_objects`, mapping scope IDs to frozensets of effective object IDs. A scope has no effective objects when no referencing group has an enabled, available member. Hooks that cannot accept `allowed_objects` are suppressed. Apps must enforce these selections when reading their objects.
