# Carried findings

Accepted findings of a closing review pass that were deliberately not fixed. One line each: date, source WO, file, finding, severity.

- 2026-11-28 · DCM-NOTIF-32 · `src/django_core_micha/notifications/tests/test_push_actions.py` · no explicit test that the canonical feed serializer exposes no token field (realtime events and logs are asserted) · nit
- 2026-11-28 · DCM-DX-18 · `src/django_core_micha/test_management/local_proxy.py` · request validation runs outside the 150 s per-request bound · nit
- 2026-11-28 · DCM-DX-18 · `src/django_core_micha/test_management/local_proxy.py` · a validation can pass and the isolation can change within the 2 s reuse window before the frame is sent (accepted design, re-checked at dispatch) · nit
- 2026-11-28 · DCM-DX-18 · `src/django_core_micha/test_management/relay_pool.py` · the pool spawns the exec process before the dispatch-time validation; an invalid state discards a process that never carried a request · nit
- 2026-12-02 · DCM-CHAT-29 · `src/django_core_micha/assistant/drivers/openai_api.py`, `anthropic_api.py` · model-authored tool-call arguments earlier in the same turn that restate released material are replayed unredacted after a reference is revoked (non-goal: no retroactive redaction of model output; documented in assistant-chat.md) · defect
- 2026-11-30 · DCM-CHAT-27 · `tests/test_policy_independent_masking.py` · old-consumer compatibility uses a representative fixture rather than executing a released consumer implementation · defect
- 2026-12-10 · DCM-CHAT-33 · `src/django_core_micha/assistant/mcp_actions.py` (`display_object_scopes`) · consent GET lists only scopes referenced by a read group with an MCP-exposed action (same rule as `display_groups`); a scope behind a group without exposed actions is not shown · defect
- 2026-12-10 · DCM-CHAT-33 · `src/django_core_micha/assistant/tests/test_object_grants.py` · no test reuses one chat object across invocations after its catalogue loses scopes (the stale-attribute fix in `invoke_tool` is unpinned) · defect
- 2026-12-10 · DCM-CHAT-33 · `src/django_core_micha/assistant/tests/test_object_grants.py` · revision test never changes a group's `object_scope`, so dropping it from `catalogue_revision` would pass · defect
- 2026-12-11 · DCM-PRIV-7 · `src/django_core_micha/assistant/masking.py` (`_detect_spans`) · after the total budget cancels a chunk call, the detector client's worker thread may run on to the per-request timeout (the string still fails closed at once) · defect
- 2026-12-11 · DCM-PRIV-7 · `src/django_core_micha/assistant/masking.py` (`_detect_spans`) · a partial name span in one chunk plus the full name span from the overlapping chunk merges as ambiguous and masks as `[MASKED]` instead of a restorable placeholder (over-masking, allowed by the Envelope) · defect
- 2026-12-11 · DCM-PRIV-7 · `tests/test_masking_chunked_detection.py` · the single-request compatibility test uses a fake detector and does not pin the HTTP body or timeout of the existing client · nit
- 2026-12-11 · DCM-PRIV-8 · `src/django_core_micha/assistant/tests/test_protected_context_static.py` · the detector stub masks the message under both categories, so a protected-field message masked only in the second pass is not isolated from the first-pass masking · defect
- 2026-12-11 · DCM-PRIV-8 · `src/django_core_micha/assistant/tests/test_protected_context_static.py` · the stub detects only the submitted message, so an email in an undeclared plain part vs the same email in static text is not pinned · defect
- 2026-12-12 · DCM-SEC-9 · `src/django_core_micha/invitations/mixins.py` (`_reset_mail_executor`) · reset mail is queued in the web worker's memory (4 threads, unbounded queue): a restart before delivery loses the mail, and a multi-IP flood on a known address can grow the queue; the neutral response requires mail off the request path, a durable or bounded queue needs a dcm-wide mail outbox · defect
- 2026-12-12 · DCM-SEC-9 · `tests/test_security_abuse_bounds.py` (`test_reset_throttle_fallback`) · the reset throttle test pins the appended class and scope but does not drive requests through a view to a 429 · defect

| Date | Source WO | File | Finding | Severity |
| --- | --- | --- | --- | --- |
| 2026-12-12 | DCM-PRIV-10 | `src/django_core_micha/assistant/masking.py` (`mask_value`, batched text bounds) | the 16384-character / 65536-byte bound now applies to the whole batched text, so a structured value whose detector-bound strings together exceed it fails closed where per-string calls passed; fixed by Part A, a chunk-level bound instead would be a follow-up decision | defect |
| 2026-12-12 | DCM-PRIV-10 | `src/django_core_micha/assistant/mcp_service.py` (`_mask_egress`) | a tool static_text path never overrides a type the category config declares for the same path (config wins, documented); a reviewer read the opposite as intended | nit |
