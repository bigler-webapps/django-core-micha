# Structured extraction and reusable prefixes

`ExtractionRequest` accepts an optional non-empty `cacheable_prefix`. Put stable, authorized text there and the per-request target in `user_prompt`. The provider receives the system prompt followed by the prefix and the remaining request content; existing callers that omit the prefix retain their previous behavior. The caller is responsible for authorization and for choosing a prefix appropriate to the provider's retention policy.

For text requests the Anthropic driver marks the prefix with the provider's ephemeral cache breakpoint (the default five-minute lifetime). OpenAI's Responses API uses its automatic prompt caching when a request and model qualify. Cache eligibility and minimum lengths depend on the provider and model; a cache hit is never guaranteed. The complete prefix is still sent on misses. Anthropic image and file requests include the prefix without an explicit breakpoint. Prefix requests reject provider retention overrides. No application cache of the prefix is created by this library.

The OpenAI driver sends every Responses request, document and receipt extraction alike, with `store: false`, so OpenAI is asked not to keep it as a stored response. A passthrough that sets `store`, directly or through `extra_body`, is refused with status 400. This does not cover OpenAI's abuse-monitoring logs, which OpenAI keeps for up to 30 days regardless, nor the file of a raw-file upload, which the driver deletes after the call on a best-effort basis.

`TokenUsage.input_tokens` represents uncached input; `cache_read_tokens` and `cache_write_tokens` represent provider-reported cached usage. Unknown cache usage is not assumed to be a hit. Pricing uses those categories without counting cached input twice; pre-call budget reservations account for the prefix conservatively.

Provider details: [OpenAI prompt caching](https://platform.openai.com/docs/guides/prompt-caching), [Anthropic prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).
