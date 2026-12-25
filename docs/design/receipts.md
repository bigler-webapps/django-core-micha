# Receipt recognition (`django_core_micha.receipts`)

Opt-in module (label `dcm_receipts`) on top of `django_core_micha.extraction`. Install: add `django_core_micha.receipts` to `INSTALLED_APPS`, install `django-core-micha[ai,extraction,receipts]` and migrate (one table, the consent). Without the app there is no table and no route. The module stores nothing else: neither files nor results.

## What it does

`read_receipts(user, content, *, context=None, extension=None)` reads one file that holds one or several receipts and returns normalised receipt dicts. Order of checks, each before the next: authenticated user, standing consent, size, type, optional daily count, file preparation, consent again (a revocation that arrived while the file was prepared), provider call through `extract_document` (budget reservation and the spend cap apply to every reading), JSON salvage, normalisers, extension normaliser, account filter, "nothing recognised".

Core fields of a receipt: `merchant`, `date` (ISO or empty), `total` (absolute value, two places, or empty), `currency` (default `CHF`), `payment_method` (`cash|card|other|unknown`), `items` (`description`, `amount`, `box`), `vat` (`rate`, `amount`), `box` (`x,y,w,h`, 0-1, `null` when unknown), `confidence` (`high|low`), and `account_suggestions` (`account_id`, `confidence`) only when the app configured the accounts hook. The provider schema is strict (every property required, `additionalProperties: false`, no type arrays; an unknown value is an empty string, an unknown box is zeros that the normaliser turns into `null`).

## App seams

- `DCM_RECEIPTS_EXTENSION`: dotted path to an object with `properties` (JSON-schema fragments added to every receipt), `prompt` (appended after the core rules, never replacing them) and `normalise(receipt, context) -> receipt` (runs after the core normalisers; whatever it does to a core field is discarded). Naming a core property is a configuration error. The `extension=` argument wins over the setting.
- **Per-reading prompt from the request context (3.8.0).** An extension may also define `validate_context(context, user)` and `prompt_for(validated, user)`. The reader calls `validate_context` exactly once per reading, after the file checks and BEFORE the daily count, the file preparation and any provider call; it returns the validated value, or raises anything to refuse: the reading then ends with `invalid_request` (400), consumes no count and never reaches the provider (the exception text is not logged or returned, only its class). `prompt_for` is called once, only with the validated value, and its text (control characters removed, at most 2000 characters) is appended to the prompt of THAT reading after the static `prompt`; an exception in it is logged by class and the reading continues without the text. The raw request context never enters the prompt: the extension decides which validated values it uses. An extension that defines `prompt_for` without `validate_context` is refused (`provider_unavailable`) rather than given the raw context. When `validate_context` exists, `get_accounts` and the extension's `normalise` also receive the validated value instead of the raw one. An extension with neither method behaves as before.
- `DCM_RECEIPTS_ACCOUNTS_HOOK`: dotted path to `fn(user, context) -> [{"id", "name"}]` (at most 200). The prompt lists them; only ids from that list come back, at most three per receipt. A failing hook means no suggestion, never a failed reading. `context` is whatever the client sent to the endpoint: the hook must validate it.
- Settings: `DCM_RECEIPTS_PROVIDER` (`openai`), `DCM_RECEIPTS_MODEL` (`gpt-6-luna`, central default, rate-table row exists), `DCM_RECEIPTS_EFFORT` (`low`), `DCM_RECEIPTS_MAX_OUTPUT_TOKENS` (8000, because thinking counts against the limit; an app that sets it keeps its value), `DCM_RECEIPTS_DAILY_LIMIT` (unset = no count limit; N refuses the N+1th reading of a user per day, atomically; a failed provider call keeps its count), `DCM_RECEIPTS_READER` (`live`, or `fake`), `DCM_RECEIPTS_FALLBACK_CURRENCY` (default `CHF`: the currency used when a receipt's currency is unreadable; a three-letter code in any case, or `none` to leave it empty; a currency printed on the receipt always wins; any other value is a configuration error, system check `dcm_receipts.E003`, and the reading is refused with `provider_unavailable` before it consumes a count; the prompt sentence about the default currency follows the setting). A multi-currency app should set `none` or its own default; a CHF-only app keeps the default.
- `DCM_RECEIPTS_DISCLOSED_PROVIDERS`: list of receipt providers covered by the app’s disclosure (`openai`, `anthropic`). Only released models of a listed family are used for receipts (the model comes from the central release in the stored configuration state; `DCM_RECEIPTS_AI_POLICY_CATALOGUE` was removed and is a system-check error while set). When unset, it defaults to the single `DCM_RECEIPTS_PROVIDER`; an invalid list or unavailable route refuses recognition before dispatch. The list is what a consent must cover in every mode (enrolled, unenrolled, fake); the restriction to released models of a listed family applies to enrolled apps; an unenrolled reader refuses (`provider_unavailable`) when `DCM_RECEIPTS_PROVIDER` is not listed (see Consent).
- Keys: `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` as for the assistant.

## Consent

`ReceiptConsent` (one row per user; `granted_at`, `revoked_at`, `source`, `providers`). Active when granted and not revoked after. Every change is audited through the audit log (`dcm_receipts.receiptconsent.*`), including `providers`. `consent.grant/revoke/state/has_consent`; `consent.import_consents([(user, granted_at), ...], source=..., providers=[...])` for the consumer migrations: idempotent, never re-grants someone who revoked later, never lowers a grant; it raises `ValueError` for anything but a list, tuple or set of known provider names. Granting while the disclosed list is invalid stores nothing (the row stays as it is, no audit event).

Consent per provider (5.12.0): a grant stores the providers the app discloses at that moment (`DCM_RECEIPTS_DISCLOSED_PROVIDERS`, unset means the single `DCM_RECEIPTS_PROVIDER`); the server decides this, a request cannot name providers. `has_consent`, `granted` of the consent route and the checks in the reader are true only if the consent is active and covers every provider disclosed now: a newly disclosed provider asks the person again, fewer disclosed providers keep the consent, an invalid list counts as no consent. A row without providers (every consent from before 5.12.0, or an import without `providers`) covers none; the row and its times stay. `import_consents` accepts `providers` (the providers the imported consents were given for); a newer import on an active consent adds them to what the row already covers. An import with nothing to import makes no database query. Recognition without consent is refused (`consent_required`) before the file is read.

Claude: the Anthropic extraction driver sends `thinking` only when the request carries a non-empty value; the receipt reader sends none, so the model follows its own default.

## REST (the app includes `django_core_micha.receipts.urls`)

Session auth, CSRF enforced, every response `Cache-Control: no-store`, errors are `{"code": ...}` only.

- `GET|POST|DELETE consent/` -> `{"granted", "granted_at", "revoked_at"}` (POST grants, DELETE revokes).
- `POST read/` multipart: `file`, optional `context` (JSON object string) -> `{"receipts": [...]}`.

| code | status |
|---|---|
| `authentication_required` | 401 |
| `consent_required` | 403 |
| `invalid_request` | 400 |
| `file_too_large` | 413 |
| `unsupported_file_type` | 415 |
| `nothing_recognised` | 422 |
| `count_limit_reached`, `monthly_cap_reached`, `insufficient_tokens` | 429 |
| `provider_unavailable` | 503 |

`monthly_cap_reached` and `insufficient_tokens` are denial codes of `ai_policy.ai_guard` that reach the client. Every other guard denial (`not_served`, `model_not_released`, `unpriced_route`) is logged server-side and answered as `provider_unavailable`, so no configuration state is exposed. Every reading is reserved before the provider call (purpose `receipts`) and settled once, or released when nothing reached the provider. Extraction and receipts need an enrolled app: without a stored configuration state the guard denies with `not_served`.

Provider text, exception text and file names never reach the client or the log (class names only).

## Files

Type is sniffed from the bytes, not the name: JPEG, PNG, PDF, HEIC/HEIF, up to 10 MB (`file_too_large` is also answered from the declared `Content-Length` before the multipart body is parsed; the deployment's proxy should still cap request bodies). Images larger than 40 megapixels are refused before decoding. HEIC is converted by `pillow-heif` and everything is resized and sent as JPEG. A PDF with a text layer sends the text; a PDF without goes through the upload path of the extraction module under the neutral name `receipt.pdf`. The provider never receives the user's file name or identity.

## Duplicate fingerprint

`fingerprint.perceptual_hash(bytes)` is a 64-bit difference hash (Pillow only), `hamming_distance`, `is_probable_duplicate(a, b, threshold=5)`.

## Fake reader

`DCM_RECEIPTS_READER = "fake"` returns deterministic receipts without a provider (two receipts when the content starts with `FAKE-MUL`). It is refused unless `ENV_TYPE` is `local` or `test` (system check `dcm_receipts.E001` and a runtime refusal) and runs the same consent, type, size and count gates.

## Known limits

Consent is checked twice (at the start and right before the provider call), not held as a lock across the call: a revocation in the last milliseconds can still let one call through. PDF text extraction is bounded by the extraction module's character cap, not by page count.
