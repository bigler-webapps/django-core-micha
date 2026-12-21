# Protected assistant disclosure, version 1

DCM-PRIV-4 owns the DCM consumer. BCO-UI-25 publishes the profiles, UCM-CHAT-24 renders protected responses, and WM-INF-189 supplies the private detector. MAANA-AI-2 is the first adopter. The wire examples below use synthetic data.

## Profile publication and confirmation (BCO enrollment)

The [BCO enrollment contract](../../../bigler-consult/docs/api-contract.md#masking-profiles-bco-ui-25-agreed-with-dcm-priv-4) defines the publisher and Owner shapes. The existing authenticated enrollment GET may carry `masking: {schema, revision, environment, profiles}` beside the model policy. `schema` is `1`. `revision` is a positive integer independent of the model-policy revision. `environment` matches the enrolled environment. The only keys in `profiles` are `baseline` and `context`. Each profile has `id`, positive integer `version`, `includes`, `detectors`, `types` and `name_restoration`.

| Profile | Includes | Detectors | Own semantic types |
| --- | --- | --- | --- |
| `baseline` | `[]` | `["deterministic"]` | `birth_date`, `iban`, `bank_account_number`, `card_number` |
| `context` | `["baseline"]` | `["deterministic", "local_context"]` | `person_name`, `address`, `phone`, `email` |

Each type uses `{ "action": "mask", "restorable": false }`. `person_name` in Context can use `restorable: true` when `name_restoration` is `authorised_names`. All other definitions use `name_restoration: "none"` at the profile level. Context inherits the Baseline rules. Typed booking and value dates, amounts and currency remain available. A trusted app schema gives ambiguous fields their meaning. Browser input and provider output carry no policy authority.

DCM validates and durably applies the set for the current enrollment before sending `POST /api/ai-policy/enrollment/applied/` with `{ "revision": 34, "masking_revision": 7 }`. The response echoes the submitted revisions. A legacy request sends only `revision` and leaves masking confirmation unchanged. Malformed, conflicting same-revision and older publications leave the last valid set in place. When the transport is interrupted or a response lacks a valid new set, DCM uses the last locally validated set in the same enrollment scope. Without one, protected dispatch stops. The model policy can still be applied and acknowledged independently of a malformed or absent masking publication.

## Server integration

For protected chat input, set `DCM_ASSISTANT_PROTECTED_INPUT` to a server callable `(chat, user, turn)` returning `None` for ordinary chats or `ProtectedInputSpec(category, release_id, source_version)` from `assistant.disclosure`. The category and release use the existing profile and authorization rules. The hook runs each turn; exceptions, invalid values and unsupported routes fail closed. Apply assistant migration 0016 before enabling it.

For OpenAI API and Anthropic API, the submitted text is masked before prompt and message construction, including structured repair and tool continuation. Stored user text remains available to the application; a separate authenticated masked representation is used for provider replay and its release and profile are rechecked. Existing summaries or completed turns without valid input provenance refuse reuse with `protected_history_unverified`; start a fresh protected chat. Protected-input conversations never create summaries. Authorization is checked again at each provider dispatch.

Configure the existing managed policy enrollment and apply the `dcm_ai_policy` and `dcm_assistant` migrations before enabling protected workloads. Run the existing `sync_ai_policy --watch` process to receive profile publications alongside model policy. Configure Context deployments with `DCM_ASSISTANT_MASKING_DETECTOR_URL` (private base URL), `DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL` (dedicated service token) and, if needed, `DCM_ASSISTANT_MASKING_DETECTOR_TIMEOUT` (seconds, default 5).

During detector credential rotation, the infrastructure's `start` operation publishes the optional `DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE` in the protected runtime file with the pending credential. DCM reads it from Django settings, falling back to the process environment, so an app needs no settings change. The value must match `[A-Za-z0-9_-]{16,128}` (the detector issues a 43-character URL-safe token); anything else is never sent. Only gunicorn, uvicorn, daphne and Celery worker processes confirm; management commands, migrations and the test runner never do. After the sanctioned reload, each serving process sends a synthetic confirmation independently of user traffic, with up to three attempts and no further requests after success. Ordinary detection requests never carry the challenge. `finish` or `recover` removes the setting. Confirmation failure does not block startup or ordinary masking; malformed challenges are rejected as `masking_unavailable` and never transmitted.

Register trusted categories in `DCM_ASSISTANT_PROTECTED_CATEGORIES`, a dictionary of names to `django_core_micha.assistant.disclosure.ProtectedCategory(profile, fields=None)`. `fields` maps tuples of exact JSON path components to semantic types. Use `"*"` for an array position. Assign `birth_date` to `("records", "*", "date")` when that field is a birth date. Assign `booking_date`, `value_date`, `amount` or `currency` explicitly when an ambiguous field carries an operational value.

Declare `static_text` only for text authored by the application itself and known to contain no personal data. An exact declared path must contain a string; it passes through unchanged without pattern matching, detector calls or name placeholders. Browser input and provider output cannot make this declaration. For MCP results, `ToolSpec(..., static_text=(("results", "*", "text"),))` declares exact result paths for that tool alone; use it only for app-authored text free of personal data. JSON objects and arrays returned as strings are parsed and masked as structure, then serialized as JSON. Other strings remain strings, including a JSON text with duplicate object keys, which is masked as a string so that no entry is lost. A path that the category's `fields` already declare keeps its configured type; a tool declaration only adds paths the category does not declare.

Return `ProtectedPayload(category, release_id, source_version, value)` from trusted turn-context code or as the content of a tool result. A JSON value can contain protected payloads at individual properties or array positions. Set `ToolSpec(..., protected=True)` for tools that can return released data to refuse unsupported routes before starting a turn. One-shot assistant completion also accepts a protected prompt. Pass opaque, non-empty string or integer release and version identifiers. `DCM_ASSISTANT_PROTECTED_RELEASE_CHECK` is a server callable invoked as `(user, chat, category, release_id, source_version)` and must return literal `True` only while that user has the current release for that exact source revision and workload. `chat` is `None` for one-shot completions. The application owns release expiry, revocation, scoping, version comparison and lookup-time authorization. DCM rechecks the release before dispatching a provider request that includes protected data.

DCM stores masked assistant text and replay provenance. Protected history must pass current release and profile checks when included in any provider request. Automatic compaction declines to summarise ranges containing protected history. Protected repair rounds use a fixed retry instruction. A protected chat accepts after-turn replacement text drawn from the provider answer and withholds arbitrary app frames. Authorised name restoration is limited to chat display. One-shot assistant results stay masked.

## Detector API (WM-INF-189)

Send `POST /v1/detect` over the configured private endpoint using the per-app service credential in `Authorization: Bearer …` and `Content-Type: application/json`. DCM sends only the selected text and requested semantic types. The detector receives no release ID, user ID, chat history, structured record, or substitution map. The health route and its deployment access policy are owned by WM-INF-189.

```json
{"schema":1,"text":"Éva 🙂","types":["person_name"]}
```

```json
{"schema":1,"spans":[{"start":0,"end":3,"type":"person_name"}]}
```

Offsets are zero-based Unicode code points, inclusive at `start` and exclusive at `end`, relative to the exact submitted text. The service preserves that reference through any internal chunking. Supported types are the eight profile types above. A request specifies a non-empty list of distinct types and a non-empty string of up to 16,384 code points and 65,536 UTF-8 bytes. Maximum request and response bodies are 128 KiB each. A successful response has HTTP 200, schema `1` and up to 1,024 spans, with `spans: []` for a successful detection without matches. Each span has integer offsets with `0 <= start < end <= len(text)` and a type from the request. Spans may overlap. DCM protects the union of overlapping matches and permits name restoration only for a complete, unambiguous name match.

For each structured value, DCM batches detector-bound string values and untrusted keys, separated by newlines, into one detector pass. Spans are clipped to each original string; no span crosses into another. A single string is sent unchanged. Canonical UUID strings bypass the detector but still undergo pattern masking. Both individual strings and the batch obey the request length and byte bounds. DCM sends sequential chunks when it exceeds `DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS` (default 1200, integer 200–4000). Chunks end at whitespace where possible, otherwise at the limit, and overlap by 100 characters. Assuming the detector recognises an entity in a complete chunk, entities of at most 100 characters fit entirely in at least one chunk; longer entities spanning a cut may be only partly detected. DCM validates and shifts each response before merging all spans. `DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT` bounds the complete batched operation (seconds, default 30, range 1–120); each long-string request is also bounded by the existing per-request timeout. Invalid settings, any failed chunk or an exhausted budget fail the entire string closed. Strings at or below the chunk size retain the existing single request and timeout. The existing per-string length and byte limits remain in force.

Use bounded error responses `{ "code": "invalid_request" }` (400), `unauthorised` (401 or 403), `too_large` (413), `busy` (429), `unavailable` (503) or `timeout` (504). DCM treats other statuses, malformed responses, expiration of the client timeout and required inputs outside the bound as unavailable. Errors use stable codes and omit text, spans, exception detail and identifiers. The service and client omit request bodies and detected values from logs, metrics and other diagnostics. A required detector failure stops external provider dispatch. Baseline never calls this service.

## Field selection contract (DCM-PRIV-12, DCM 3.69.0 and later)

The sections above describe the **legacy contract**: every registered category profile is applied to everything an action or protected payload carries (aliases, patterns, detector over all strings and keys, wholesale protected-input context pass). It stays the default. Upgrading the DCM pin alone changes nothing.

The **field selection contract** inverts the default: nothing is masked and the detector is never called unless trusted app code selects a field. Select it per deployment with the server setting `DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"`. The accepted values are `"legacy"` (also when the setting is absent), `"field_selection"`, and `"modes"` (described below); any other value fails closed (`protected_content_unavailable`, also for otherwise ordinary chats). Absent categories, a failed profile lookup or an empty configuration never select the new contract. Browser input and provider output cannot choose it or any rule.

### Rules

A rule set maps a path (tuple of exact JSON path components, `"*"` for a list position) to a kind:

- a semantic type of the category's profile (`person_name`, `email`, `iban`, ...): **direct masking**. The whole value at that path is replaced under the profile (`[MASKED]`, or a restorable name token where the profile allows it). The detector is not contacted, even under the Context profile. A typed field never selects its siblings or its enclosing object.
- `"free_text"`: **detection**. The string at that path is the only text that may reach the detector, together with the deterministic checks (patterns, card numbers) limited to the profile's types. Only selected strings enter the request, separated by newlines and in one batched pass; keys, paths, surrounding JSON, directly masked values, other strings and UUIDs never do. Existing span validation, length and byte bounds, chunking and timeouts apply. Every selected occurrence is masked on its own; equal text at unselected paths stays unchanged.

Legacy markers inside a rule set (`static_text`, `booking_date`, `value_date`, `amount`, `currency`) have no effect under this contract. An unknown kind, a type missing from the profile, a malformed or empty path, a rule that is a prefix of another, a selected path that meets the wrong structure (a list where an object is required, a non-container before the path ends) and a non-string at a `free_text` path are refused. A missing key or a `null` is simply absent. An empty rule set is valid: the value passes unchanged, no profile is read and no detector call happens. A required release, profile or detection failure stops the affected disclosure; flows without detection stay usable while the detector is down.

### Where rules are declared

- **Chat payloads.** `ProtectedCategory(profile, fields)`: `fields` is the rule set for every `ProtectedPayload` of that category. `ProtectedPayload(..., rules=...)` replaces it for one payload (new contract only; refused under legacy).
- **Chat input.** `ProtectedInputSpec(category, release_id, source_version, message_kind=None)`. `message_kind` is `None` (the message is not masked, the release is still recorded), a profile type, or `"free_text"` for the whole message. Selecting the message does not select the context: the wholesale context pass of the legacy contract is skipped, and only `ProtectedPayload` parts of the context are prepared under their category's rules. Ordinary chats (hook returns `None`) are unchanged and never detect.
- **MCP.** `ToolSpec(..., masking=(FieldSelection(category, content={...}, sources={...}),))`. `content` rules apply to the result content of that tool and `sources` rules to its citations. A selection never affects another tool, category or surface; an action without any rules makes no detector call and needs neither a category nor a profile. See `assistant-mcp.md`. `ToolSpec.static_text` has no effect under the new contract.

Synthetic examples:

```python
# 1. Explicit empty selection: nothing is masked, no detector call, no profile needed (MCP).
ToolSpec("search", "Search", "Search the catalogue.", schema, handler, effect="read")

# 2. Direct masking only (no detector call): the typed value is replaced as a whole.
FieldSelection("people", content={("records", "*", "email"): "email"})

# 3. Selected free text: only the "note" strings of the records are sent to the detector.
ProtectedCategory("context", {("records", "*", "note"): "free_text"})

# Chat input: mask the entire submitted message as free text.
ProtectedInputSpec("people", release_id, source_version, message_kind="free_text")
```

### Replay and cache isolation

Protected-input provenance records a digest of the contract, category, message kind and category rules, bound into the record's MAC. Stored text produced under another contract, mode or rule set is refused (`protected_history_unverified`); start a fresh protected chat after changing the declaration. Payload cache entries are keyed by contract and effective rules, so a rule change never reuses an earlier result. Authorization, consent, revocation, release rechecks and the ban on restoring names at MCP egress are unchanged. Logs and diagnostics never carry raw content.

### Adoption, risk and rollback

An undeclared sensitive field is **not** masked under this contract. Before adopting, inventory every path through which personal data can reach a provider, an MCP client or stored history: message text, turn context, tool arguments, tool results, citations and source labels, repair and continuation prompts, and copies of one value in several places (a context hook that embeds the submitted message, a tool that echoes another tool's output). Declare each of them; an empty selection is a deliberate statement that the app carries no such data on that surface. Keep technical secret filtering and permission checks as they are; they are independent of this feature.

- *Direct adoption (no earlier masking configuration):* require DCM 3.69.0 or later, set `DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"`, declare the selections (possibly none), keep the release callback and profile publication for protected payloads, verify on staging with production-equivalent configuration.
- *Migration of a legacy app:* review the data paths first, translate the legacy `fields` (aliases and patterns no longer apply: every typed or free-text field must be declared), set the switch together with the new declarations in one change, and verify on staging with the same synthetic payloads as before. Earlier protected chats become unverifiable and a new protected chat is needed.
- *Rollback:* restore the previous app configuration (switch back to `"legacy"` or remove it, previous declarations) together with the matching pin. Protected-input records written under the new contract are not accepted by the legacy contract or by earlier DCM versions (`protected_history_unverified`); start a fresh protected chat.

## Standard and Context modes (DCM 3.70.0 and later)

Set `DCM_ASSISTANT_MASKING_CONTRACT = "modes"` explicitly to adopt these semantics. Existing `legacy` and `field_selection` clients are unchanged on upgrade. Trusted server code declares a versioned `MaskingCapability` with readiness for each workload and, through the optional `WorkloadMasking.routes` tuple, for each supported route (without it, every supported route of the workload). Use `masking_capability_report` to inspect readiness locally; it is never inferred from the package version, detector provisioning or a received profile. Revocation is checked on every dispatch and continuation.

Standard is the default opt-in mode: typed rules replace values directly and only mandatory `free_text` reaches the detector. An empty selection needs no profile and makes zero detector calls. Context is opt-out: the same mandatory rules apply, and all other eligible text is detected unless trusted app code excludes it. Exclusions are path tuples, with `"*"` for list positions and `()` for the root. An exclusion overlapping a mandatory rule is invalid, even when the field is absent; Standard validates exclusions too. Never accept rules, mode or exclusions from a client, model or tool result.

Context examines chat messages, plain context and tool output, and MCP content and sources. It does not examine system prompts, keys or assistant history text; chat citations are shown in the interface only and are never sent to the provider, so they are outside the outgoing payload (MCP sources, which leave the server, are examined). One-shot completion supports Standard on the paid API routes; Context completion exists only on the Claude subscription route (see below). Both modes preserve release and profile checks, authorization and sensitivity limits; names are never restored at MCP egress. Invalid declarations or structures, incompatible profiles, unavailable or revoked capabilities or releases, detector failures, timeouts, oversized inputs and invalid spans fail closed.

A tool's declared mandatory rules (`ToolSpec.masking`) give the same minimum protection in both modes, for native and serialized JSON results alike; a serialized result is parsed before masking, so keys never reach the detector. In Context a chat turn is bound to the category of its protected input: a tool selection for another category, or an outer rule that reaches a nested `ProtectedPayload`, is refused instead of being weakened to detection.

Protected history binds the contract, mode, schema and exclusions. A changed declaration or rollback refuses incompatible history; start a fresh protected chat. Before adoption, inventory surfaces and mandatory rules, configure and verify each workload and route, review exclusions before enabling Context, and verify synthetic egress and detector inputs with production-equivalent configuration. An upgrade alone does not adopt modes.

```python
# doc-example
from django.conf import settings
from django_core_micha.assistant.disclosure import FieldSelection, ProtectedCategory
from django_core_micha.assistant.hooks import ToolSpec, _validate_tool_registry
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking, masking_capability_report

# Existing client: retain its legacy or field_selection setting unchanged.
old_client_contract = "field_selection"
# Empty Standard: no profile or detector is needed.
empty = FieldSelection("people")
# Direct typed replacement and mandatory detection.
direct = ProtectedCategory("context", {("email",): "email"})
mandatory = FieldSelection("people", content={("note",): "free_text"})
# Context scans other text but leaves this reviewed field alone.
context = FieldSelection("people", content={("note",): "free_text"}, exclude_content=(("public",),))
tool = ToolSpec("read", "Read", "Read records", {"type": "object"}, lambda *_: None, masking=(context,), effect="read")
_validate_tool_registry([tool])
settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
settings.DCM_AI_POLICY_APP_ID = "example-app"
settings.DCM_AI_POLICY_ENVIRONMENT = "test"
settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "example-app", "test", {
    "mcp": WorkloadMasking(ready=True, mode="context", exclusions_reviewed=True),
})
report = masking_capability_report("mcp", "mcp")
assert report["ready"] and report["mode"] == "context"
```

### Claude subscription route (DCM-PRIV-14, DCM 3.71.0 and later)

The Claude subscription (`claude_cli`) can carry protected chat and one-shot completion under the `modes` contract. It is off by default and never implied: the older contracts still refuse protected content on it, and a capability declared before 3.71.0 keeps exactly its earlier routes (`openai_api` and `anthropic_api` for chat and completion, `mcp` for MCP). Upgrading the pin adopts nothing.

**Opt in, per workload.** Name `claude_cli` in `WorkloadMasking.routes` and set `subscription_support=1`. Chat and completion are declared independently, so enabling one never enables the other. The optional `route_modes` tuple of `(route, mode)` pairs lets the subscription route differ from the workload default (for example paid API routes stay Standard while `claude_cli` runs Context); a route without an entry uses the workload mode. Context completion is available only on `claude_cli`. An unknown `subscription_support` version, a missing route or an unreviewed Context exclusion set makes the route unavailable, and `masking_capability_report(workload, "claude_cli")` reports `ready: False`; the report for `claude_cli` always carries `grant_required: True` (the report of every other route is unchanged).

**Per-call evidence.** Technical capability is not a grant. Every chat turn and every completion needs current evidence from trusted app code, returned by `DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE(user, workload, chat)` (a callable or dotted path) as a `SubscriptionEvidence`: the authenticated Operator (`operator=True`), a personal workspace owned by that same user, a non-empty `revision` string, and for chat the chat id (completion has no chat). A chat that is not owned by the user, uses a shared or team scope, or is delegated is refused. A role, superuser flag, request parameter, model output or the presence of the CLI proves nothing. The evidence is read again before each disclosure, around every bridge tool call, before a structured repair, and before an answer is returned; revoked evidence, a hook error or a changed revision refuses the call with `protected_content_unavailable` and no CLI call. The chat's owner and scope are read from the database at each check, so a transfer or a shared scope ends the grant mid-call. The `revision` must change whenever the Operator, the workspace or the grant scope changes, and stay stable otherwise (never a timestamp or counter): protected chat history is bound to it, so after a change the earlier protected history is refused (`protected_history_unverified`) and a fresh protected chat is needed.

**What reaches the CLI.** Standard and Context apply to the same prepared prompt as on the paid routes: message, context, history, system text and bridge tool results (`ToolSpec.masking`, native or serialized, and `ProtectedPayload` results). Context completion requires the whole prompt to be one `ProtectedPayload`: a plain-text prompt, or a container that mixes a payload with other strings, is refused before anything is sent, while trusted system text stays exempt. The release and profile are checked again before an answer is returned. The grant and every release are checked again immediately before the prompt is written to the CLI, so a lapse during start-up sends nothing. Protected history that was written under another mode, route set or declaration, or that is covered by a summary, is refused instead of replayed. Protected inputs are bound to the evidence revision; a turn made protected only by a tool result or context carries no such binding and is therefore not replayed to the subscription route (the follow-up is refused with `protected_history_unverified`; start a fresh chat). The CLI is never resumed (`--resume`) under `modes`: every call starts a fresh ephemeral directory that is removed afterwards, and a stored session reference is cleared. A structured repair rebuilds the prepared prompt with generic feedback and never repeats the failed answer. The CLI's stderr is logged by size only, and no diagnostic carries a protected value.

**No paid fallback.** A quota or rate-limit result ends the call: there is no retry on another route, no reroute to a paid provider, no extra usage and no credit debit from DCM on this route. Usage is recorded as before; DCM's metering and your settlement hook are unchanged, and a managed subscription source records no charge.

**Rollback.** Remove `claude_cli` from `routes` (or set `subscription_support=0`, or remove the evidence hook) to switch the route off immediately; every new call is refused. Protected history written on the subscription route is not accepted by another configuration or an earlier DCM version (`protected_history_unverified`); start a fresh protected chat.

Synthetic adoption examples (both are checked by the test suite):

```python
# doc-example
from django.conf import settings
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking, masking_capability_report
from django_core_micha.assistant.subscription_route import SubscriptionEvidence

OPERATORS = {1}  # stand-in for the app's own trusted Operator and personal-workspace records


def subscription_evidence(user, workload, chat):
    if user.pk not in OPERATORS:
        return None
    return SubscriptionEvidence(user.pk, workload, "workspace-revision-1", True, user.pk,
                                chat.pk if workload == "chat" else None)


settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
settings.DCM_AI_POLICY_APP_ID = "example-app"
settings.DCM_AI_POLICY_ENVIRONMENT = "test"
settings.DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE = subscription_evidence
# Chat: paid API routes stay Standard; the subscription route runs Context.
settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "example-app", "test", {
    "chat": WorkloadMasking(ready=True, mode="standard", exclusions_reviewed=True,
                            routes=("openai_api", "anthropic_api", "claude_cli"),
                            route_modes=(("claude_cli", "context"),), subscription_support=1),
})
report = masking_capability_report("chat", "claude_cli")
assert report["ready"] and report["mode"] == "context" and report["grant_required"]
assert masking_capability_report("chat", "openai_api")["mode"] == "standard"
assert not masking_capability_report("completion", "claude_cli")["ready"]  # completion stays off
```

```python
# doc-example
from django.conf import settings
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking, masking_capability_report

settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
settings.DCM_AI_POLICY_APP_ID = "example-app"
settings.DCM_AI_POLICY_ENVIRONMENT = "test"
# Completion only, Standard mode, subscription route only; the evidence hook is configured as above.
settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "example-app", "test", {
    "completion": WorkloadMasking(ready=True, mode="standard", exclusions_reviewed=True,
                                  routes=("claude_cli",), subscription_support=1),
})
report = masking_capability_report("completion", "claude_cli")
assert report["ready"] and report["mode"] == "standard" and report["grant_required"]
assert not masking_capability_report("chat", "claude_cli")["ready"]  # chat stays off
```

## Chat display (UCM-CHAT-24)

The existing `assistant_text` field of a turn is the server-authorised display string for the current recipient. Protected turns add `protected_response: true`. The flag is absent on ordinary turns. This applies to paginated REST `results`, the socket `history.turns` list and the socket `{"type":"turn","turn":{...}}` frame. REST responses containing protected display text are private and use `Cache-Control: no-store`.

Protected turns can stream masked `{"type":"delta","text":"..."}` frames. A terminal turn carries the complete display string, replacing any accumulated delta text. Restoration of eligible names happens at delivery and is evaluated separately for every recipient against the original release, its source version and current permission. Channel group frames and stored assistant history carry the masked form. DCM keeps the restoration map private to the release. A stopped protected request uses the existing failed-turn `error_code` and socket `{"type":"error","code":"protected_content_unavailable"}` treatment. Whole-chat access loss retains the existing socket close behavior.

On reconnect, reload or an application authorization-change signal, refresh the affected turns from the server. A fresh protected turn replaces an earlier display of the same ID even when the new string is masked or empty. While refreshing after an authorization change, omit the earlier protected display. If chat access itself is lost, discard its protected display. No restoration map or raw value payload is delivered to the browser for reconstruction.


### Plain tool result validity

`ToolResult` references provide an app-owned recheck for plain tool results;
they do not mask content or replace `ProtectedPayload`. Protected payloads
continue to use their own disclosure receipts and rechecks, and protected
content remains unavailable on the CLI route. See assistant-chat.md for the
reference hook and route-specific behaviour.
