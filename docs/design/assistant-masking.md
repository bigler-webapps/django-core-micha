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
