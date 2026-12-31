# Protected assistant disclosure, version 1

DCM-PRIV-4 owns the DCM consumer. UCM-CHAT-24 renders protected responses, and WM-INF-189 supplies the private detector. MAANA-AI-2 is the first adopter. The wire examples below use synthetic data.

Masking has exactly one mode, **Standard**: nothing is masked and the detector is never called unless trusted app code selects a field. The older contracts (`legacy`, `field_selection`) and the Context mode were removed by DCM-CHAT-47; `DCM_ASSISTANT_MASKING_CONTRACT` no longer exists and fails the system check when set (`dcm_ai_policy.E001`). A workload that still declares the mode `context` is refused (`mode_unsupported`).

## Built-in profiles

The two masking profiles `baseline` and `context` are constants of the core (`ai_policy.masking`); BCO no longer publishes them and the enrollment transport carries no masking data. `get_masking_profile(profile_id)` returns the built-in profile whether or not a policy is configured, and `None` for any other id. Both carry `revision` 1 and `version` 1. The profile with the id `context` is only a profile name; it has nothing to do with a masking mode.

| Profile | Includes | Detectors | Own semantic types |
| --- | --- | --- | --- |
| `baseline` | `[]` | `["deterministic"]` | `birth_date`, `iban`, `bank_account_number`, `card_number` |
| `context` | `["baseline"]` | `["deterministic", "local_context"]` | `person_name`, `address`, `phone`, `email` |

Each type uses `{ "action": "mask", "restorable": false }`. `person_name` in the `context` profile can use `restorable: true` when `name_restoration` is `authorised_names`. All other definitions use `name_restoration: "none"` at the profile level. The `context` profile inherits the Baseline rules. Typed booking and value dates, amounts and currency remain available. A trusted app schema gives ambiguous fields their meaning. Browser input and provider output carry no policy authority.

Stored turns carry the `profile_revision` and `profile_version` of the publication they were made under. Name restoration in existing chats compares only the profile id and the profile's restorable `person_name` (plus category, release and source version), so names in older chats are still restored. Because the profiles are built in, BCO can no longer withdraw name restoration for existing chats by publishing `name_restoration: none`; this central switch is removed deliberately (Gate #1 of the billing package). Restoration stays bound to the release (`release_allowed`) and the category's profile id.

## Server integration

For protected chat input, set `DCM_ASSISTANT_PROTECTED_INPUT` to a server callable `(chat, user, turn)` returning `None` for ordinary chats or `ProtectedInputSpec(category, release_id, source_version, message_kind=None)` from `assistant.disclosure`. The category and release use the existing profile and authorization rules. The hook runs each turn; exceptions, invalid values and unsupported routes fail closed. Apply assistant migration 0016 before enabling it.

For OpenAI API and Anthropic API, the submitted text is masked before prompt and message construction when `message_kind` selects it (with `message_kind=None` the message is not masked and only the release is recorded), including structured repair and tool continuation. Stored user text remains available to the application; a separate authenticated masked representation is used for provider replay and its release and profile are rechecked. Existing summaries or completed turns without valid input provenance refuse reuse with `protected_history_unverified`; start a fresh protected chat. Protected-input conversations never create summaries. Authorization is checked again at each provider dispatch.

Configure the existing managed policy enrollment and apply the `dcm_ai_policy` and `dcm_assistant` migrations before enabling protected workloads. Configure deployments that mask free text with `DCM_ASSISTANT_MASKING_DETECTOR_URL` (private base URL), `DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL` (dedicated service token) and, if needed, `DCM_ASSISTANT_MASKING_DETECTOR_TIMEOUT` (seconds for one search, default 5; the up to 4 seconds a request may wait in the detector's queue come on top, so a detector that does not answer fails after 9 seconds). The detector itself ends wait and search together after 8 seconds, so a higher value gives it no more time. The optional credential-rotation confirmation (`DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE`) was removed; the detector request carries no challenge.

Register trusted categories in `DCM_ASSISTANT_PROTECTED_CATEGORIES`, a dictionary of names to `django_core_micha.assistant.disclosure.ProtectedCategory(profile, fields=None)`. `fields` maps tuples of exact JSON path components to a rule kind (see Rules). Use `"*"` for an array position. Assign `birth_date` to `("records", "*", "date")` when that field is a birth date.

`ToolSpec.static_text` and the `static_text`, `booking_date`, `value_date`, `amount` and `currency` markers have no effect: a field is masked only when a rule selects it. JSON objects and arrays returned as strings are parsed and masked as structure, then serialized as JSON. Other strings remain strings, including a JSON text with duplicate object keys, which is treated as a string so that no entry is lost.

Return `ProtectedPayload(category, release_id, source_version, value)` from trusted turn-context code or as the content of a tool result. A JSON value can contain protected payloads at individual properties or array positions. Set `ToolSpec(..., protected=True)` for tools that can return released data to refuse unsupported routes before starting a turn. One-shot assistant completion also accepts a protected prompt. Pass opaque, non-empty string or integer release and version identifiers. `DCM_ASSISTANT_PROTECTED_RELEASE_CHECK` is a server callable invoked as `(user, chat, category, release_id, source_version)` and must return literal `True` only while that user has the current release for that exact source revision and workload. `chat` is `None` for one-shot completions. The application owns release expiry, revocation, scoping, version comparison and lookup-time authorization. Before dispatching a provider request that includes protected data, DCM rechecks every release disclosed in the running turn. Releases of earlier completed turns that the app has refused are skipped: the history stays and their names stay masked. Releases of earlier protected user messages stay required.

DCM stores masked assistant text and replay provenance. On API and subscription routes, an explicit False from the release check for an earlier excerpt keeps the chat running silently, even during generation. All included questions and masked answers remain intact and can still describe the excerpt. The latest completed protected turn carries the cumulative release list. A refused release drops out of that list, and its names stay masked in new and old answers. Other releases still restore names. A fresh disclosure requires permission throughout the turn, even for a previously used excerpt. Missing, failing or non-boolean checks, invalid records, changed profiles, unresolved masking capabilities and unverifiable protected inputs still fail closed with `protected_content_unavailable`. Automatic compaction declines to summarise ranges containing protected history. Protected repair rounds use a fixed retry instruction. A protected chat accepts after-turn replacement text drawn from the provider answer and withholds arbitrary app frames. Authorised name restoration is limited to chat display. One-shot assistant results stay masked.

## Detector API (WM-INF-189)

Send `POST /v1/detect` over the configured private endpoint using the per-app service credential in `Authorization: Bearer …` and `Content-Type: application/json`. DCM sends only the selected text and requested semantic types. The detector receives no release ID, user ID, chat history, structured record, or substitution map. The health route and its deployment access policy are owned by WM-INF-189.

```json
{"schema":1,"text":"Éva 🙂","types":["person_name"]}
```

```json
{"schema":1,"spans":[{"start":0,"end":3,"type":"person_name"}]}
```

Offsets are zero-based Unicode code points, inclusive at `start` and exclusive at `end`, relative to the exact submitted text. The service preserves that reference through any internal chunking. Supported types are the eight profile types above. A request specifies a non-empty list of distinct types and a non-empty string of up to 16,384 code points and 65,536 UTF-8 bytes. Maximum request and response bodies are 128 KiB each. A successful response has HTTP 200, schema `1` and up to 1,024 spans, with `spans: []` for a successful detection without matches. Each span has integer offsets with `0 <= start < end <= len(text)` and a type from the request. Spans may overlap. DCM protects the union of overlapping matches and permits name restoration only for a complete, unambiguous name match.

For each structured value, DCM batches detector-bound string values, separated by newlines, into one detector pass. Spans are clipped to each original string; no span crosses into another. A single string is sent unchanged. Canonical UUID strings bypass the detector but still undergo pattern masking. Both individual strings and the batch obey the request length and byte bounds. DCM sends sequential chunks when the text exceeds 1200 characters (constant `DETECTOR_CHUNK_CHARS` in `assistant.masking`). Chunks end at whitespace where possible, otherwise at the limit, and overlap by 100 characters. Assuming the detector recognises an entity in a complete chunk, entities of at most 100 characters fit entirely in at least one chunk; longer entities spanning a cut may be only partly detected. DCM validates and shifts each response before merging all spans. The constant `DETECTOR_TOTAL_TIMEOUT` (30 seconds) bounds the complete batched operation; each long-string request is also bounded by the existing per-request timeout. Any failed chunk or an exhausted budget fails the entire string closed. Strings at or below the chunk size retain the single request and timeout. The per-string length and byte limits remain in force. The former settings `DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS` and `DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT` are not read any more and fail the system check when set.

Use bounded error responses `{ "code": "invalid_request" }` (400), `unauthorised` (401 or 403), `too_large` (413), `busy` (429), `unavailable` (503) or `timeout` (504). DCM treats other statuses, malformed responses, expiration of the client timeout and required inputs outside the bound as unavailable. Errors use stable codes and omit text, spans, exception detail and identifiers. The service and client omit request bodies and detected values from logs, metrics and other diagnostics. A required detector failure stops external provider dispatch. Baseline never calls this service.

## Standard masking (field selection)

Nothing is masked and the detector is never called unless trusted app code selects a field. Absent categories, a failed profile lookup or an empty configuration select nothing. Browser input and provider output cannot choose a rule, an exclusion or the capability.

### Rules

A rule set maps a path (tuple of exact JSON path components, `"*"` for a list position) to a kind:

- a semantic type of the category's profile (`person_name`, `email`, `iban`, ...): **direct masking**. The whole value at that path is replaced under the profile (`[MASKED]`, or a restorable name token where the profile allows it). The detector is not contacted, even under the `context` profile. A typed field never selects its siblings or its enclosing object.
- `"free_text"`: **detection**. The string at that path is the only text that may reach the detector, together with the deterministic checks (patterns, card numbers) limited to the profile's types. Only selected strings enter the request, separated by newlines and in one batched pass; keys, paths, surrounding JSON, directly masked values, other strings and UUIDs never do. Existing span validation, length and byte bounds, chunking and timeouts apply. Every selected occurrence is masked on its own; equal text at unselected paths stays unchanged.

An unknown kind, a type missing from the profile, a malformed or empty path, a rule that is a prefix of another, a selected path that meets the wrong structure (a list where an object is required, a non-container before the path ends) and a non-string at a `free_text` path are refused. A missing key or a `null` is simply absent. An empty rule set is valid: the value passes unchanged, no profile is read and no detector call happens. A required release, profile or detection failure stops the affected disclosure; flows without detection stay usable while the detector is down.

Exclusions are path tuples (`"*"` for list positions, `()` for the root). An exclusion that overlaps a rule is invalid, even when the field is absent; Standard validates exclusions too. An exclusion never widens what is masked.

### Where rules are declared

- **Chat payloads.** `ProtectedCategory(profile, fields)`: `fields` is the rule set for every `ProtectedPayload` of that category. `ProtectedPayload(..., rules=...)` replaces it for one payload.
- **Chat input.** `ProtectedInputSpec(category, release_id, source_version, message_kind=None)`. `message_kind` is `None` (the message is not masked, the release is still recorded), a profile type, or `"free_text"` for the whole message. Selecting the message does not select the context: only `ProtectedPayload` parts of the context are prepared, under their category's rules. A chat without a protected input (hook returns `None`) never detects.
- **Chat tool results.** `ToolSpec(..., masking=(FieldSelection(category, content={...}),))` gives the tool's result the same minimum protection on every route, for native and serialized JSON results alike; a serialized result is parsed before masking, so keys never reach the detector.
- **MCP.** `ToolSpec(..., masking=(FieldSelection(category, content={...}, sources={...}),))`. `content` rules apply to the result content of that tool and `sources` rules to its citations. A selection never affects another tool, category or surface; an action without any rules makes no detector call and needs neither a category nor a profile. A result that carries a `ProtectedPayload` drops its citations. See `assistant-mcp.md`.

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

Protected-input provenance records a digest of the mode, schema, category, message kind, category rules and exclusions, bound into the record's MAC. Stored text produced under another rule set or exclusion set is refused (`protected_history_unverified`); start a fresh protected chat after changing the declaration. Payload cache entries are keyed by the effective rules and exclusions, so a rule change never reuses an earlier result. Authorization, consent, revocation, release rechecks and the ban on restoring names at MCP egress are unchanged. Logs and diagnostics never carry raw content.

### Adoption and risk

An undeclared sensitive field is **not** masked. Before adopting, inventory every path through which personal data can reach a provider, an MCP client or stored history: message text, turn context, tool arguments, tool results, citations and source labels, repair and continuation prompts, and copies of one value in several places (a context hook that embeds the submitted message, a tool that echoes another tool's output). Declare each of them; an empty selection is a deliberate statement that the app carries no such data on that surface. Keep technical secret filtering and permission checks as they are; they are independent of this feature.

## Capability and routes

Trusted server code declares a versioned `MaskingCapability` with readiness for each workload and, through the optional `WorkloadMasking.routes` tuple, for each supported route (without it, every paid route of the workload; the subscription route is never implicit). Use `masking_capability_report` to inspect readiness locally; it is never inferred from the package version, detector provisioning or a received profile. Revocation is checked on every dispatch and continuation. Chat, completion and MCP are declared independently.

`WorkloadMasking.mode` and the optional `route_modes` pairs accept only `"standard"`. Any other value, `context` included, makes the workload or route unavailable with the report reason `mode_unsupported`, and the chat or completion is refused (`protected_content_unavailable`) instead of running unmasked. `exclusions_reviewed` is kept so that existing declarations stay valid; it has no meaning any more.

A chat needs a resolved capability when the app configures protected categories, when the protected-input hook returns a protected input for the turn, when an offered tool declares field rules (`ToolSpec.masking`), when protected content is present, or when it declares a capability at all. A one-shot completion needs one when the app configures protected categories, when its prompt carries protected content, or when it declares a capability at all (it has no protected input and no tools). An app that does none of this keeps ordinary chats and completions exactly as before; MCP always needs its declaration. Protected content on the Claude subscription route without a resolved capability is refused.

```python
# doc-example
from django.conf import settings
from django_core_micha.assistant.disclosure import FieldSelection, ProtectedCategory
from django_core_micha.assistant.hooks import ToolSpec, _validate_tool_registry
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking, masking_capability_report

# Empty selection: no profile or detector is needed.
empty = FieldSelection("people")
# Direct typed replacement and mandatory detection.
direct = ProtectedCategory("context", {("email",): "email"})
mandatory = FieldSelection("people", content={("note",): "free_text"})
tool = ToolSpec("read", "Read", "Read records", {"type": "object"}, lambda *_: None, masking=(mandatory,), effect="read")
_validate_tool_registry([tool])
settings.DCM_AI_POLICY_APP_ID = "example-app"
settings.DCM_AI_POLICY_ENVIRONMENT = "test"
settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "example-app", "test", {
    "mcp": WorkloadMasking(ready=True),
})
report = masking_capability_report("mcp", "mcp")
assert report["ready"] and report["mode"] == "standard"
```

### Claude subscription route (DCM-PRIV-14)

The Claude subscription (`claude_cli`) can carry protected chat and one-shot completion under Standard masking. It is off by default and never implied: a capability that does not name the route keeps exactly its paid routes (`openai_api` and `anthropic_api` for chat and completion, `mcp` for MCP).

**Opt in, per workload.** Name `claude_cli` in `WorkloadMasking.routes` and set `subscription_support=1`. Chat and completion are declared independently, so enabling one never enables the other. An unknown `subscription_support` version or a missing route makes the route unavailable, and `masking_capability_report(workload, "claude_cli")` reports `ready: False`; the report for `claude_cli` always carries `grant_required: True` (the report of every other route is unchanged).

**Per-call evidence.** Technical capability is not a grant. Every chat turn and every completion on this route needs current evidence that the subscription route is open to the caller: the user is read again from the database and must be an active, authenticated superuser (billing group `operator`) while the global `operator_subscription` switch of the configuration state is on (`subscription_route.route_open`). No app hook can grant this evidence (`DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE` was removed). The optional `DCM_ASSISTANT_SUBSCRIPTION_ALLOWED(user, chat)` can only narrow it (assistant-chat.md, App hooks and settings): where it is set, every evaluation for a chat, a chat's title and summary included, also needs its `True`; an answer that changes during a call ends the call like any other lapse. A chat it refuses runs on the paid route, which the workload's `routes` must name, or the call is refused; protected history with a protected input that chat wrote on the subscription route is not replayed there (see Rollback). A chat that is not owned by the user is refused. A request parameter, model output or the presence of the CLI proves nothing. The evidence is evaluated again before each disclosure, around every bridge tool call, before a structured repair, and before an answer is returned; a deactivated user, a lost superuser flag, a switched-off route or a database error refuses the call with `protected_content_unavailable` and no CLI call. The route decision of every provider call reads the user's current database row, not the user object that an open WebSocket has held since it connected: a superuser who loses the flag during a running turn gets no further provider call, and the socket itself stays open. The chat's owner is read from the database at each check, so a transfer ends the grant mid-call. The evidence revision is the constant `operator-subscription`: protected chat history is bound to it.

**What reaches the CLI.** Standard masking applies to the same prepared prompt as on the paid routes: message, context, history, system text and bridge tool results (`ToolSpec.masking`, native or serialized, and `ProtectedPayload` results). The release and profile are checked again before an answer is returned. The grant and every release are checked again immediately before the prompt is written to the CLI, so a lapse during start-up sends nothing. Protected history with a protected input that was written under another declaration or route set is refused instead of replayed, as is such history covered by a summary. Protected inputs are bound to the evidence revision. A turn made protected only by a tool result or the turn context carries no protected input and no such binding; it is replayed to the subscription route, whether it was written there or on a paid route, as its stored prepared text (names stay masked). The releases of every replayed turn are checked again before anything reaches the CLI, exactly as on the paid routes: a refused earlier excerpt is skipped under the history rule above. A changed profile or refusal of a current disclosure stops the call. A protected CLI turn is never resumed (`--resume`): every call starts a fresh ephemeral directory that is removed afterwards, and a stored session reference is cleared. A structured repair rebuilds the prepared prompt with generic feedback and never repeats the failed answer. The CLI's stderr is logged by size only, and no diagnostic carries a protected value.

**No paid fallback.** A quota or rate-limit result ends the call: there is no retry on another route, no reroute to a paid provider and no extra usage on this route. Every request still passes `ai_guard` like any other model call.

**Rollback.** Remove `claude_cli` from `routes` (or set `subscription_support=0`, or switch `operator_subscription` off in the configuration state) to switch the route off immediately; every new call is refused. Protected history with a protected input, written on the subscription route, is not accepted by another configuration (`protected_history_unverified`); start a fresh protected chat.

Synthetic adoption examples (both are checked by the test suite):

```python
# doc-example
from django.conf import settings
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking, masking_capability_report

settings.DCM_AI_POLICY_APP_ID = "example-app"
settings.DCM_AI_POLICY_ENVIRONMENT = "test"
# Chat: the paid API routes and the subscription route all run Standard masking.
settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "example-app", "test", {
    "chat": WorkloadMasking(ready=True, routes=("openai_api", "anthropic_api", "claude_cli"),
                            subscription_support=1),
})
report = masking_capability_report("chat", "claude_cli")
assert report["ready"] and report["mode"] == "standard" and report["grant_required"]
assert masking_capability_report("chat", "openai_api")["mode"] == "standard"
assert not masking_capability_report("completion", "claude_cli")["ready"]  # completion stays off
```

```python
# doc-example
from django.conf import settings
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking, masking_capability_report

settings.DCM_AI_POLICY_APP_ID = "example-app"
settings.DCM_AI_POLICY_ENVIRONMENT = "test"
# Completion only, subscription route only.
settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "example-app", "test", {
    "completion": WorkloadMasking(ready=True, routes=("claude_cli",), subscription_support=1),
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
