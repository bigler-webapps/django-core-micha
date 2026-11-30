# Carried findings

Accepted findings of a closing review pass that were deliberately not fixed. One line each: date, source WO, file, finding, severity.

- 2026-11-28 · DCM-NOTIF-32 · `src/django_core_micha/notifications/tests/test_push_actions.py` · no explicit test that the canonical feed serializer exposes no token field (realtime events and logs are asserted) · nit
- 2026-11-28 · DCM-DX-18 · `src/django_core_micha/test_management/local_proxy.py` · request validation runs outside the 150 s per-request bound · nit
- 2026-11-28 · DCM-DX-18 · `src/django_core_micha/test_management/local_proxy.py` · a validation can pass and the isolation can change within the 2 s reuse window before the frame is sent (accepted design, re-checked at dispatch) · nit
- 2026-11-28 · DCM-DX-18 · `src/django_core_micha/test_management/relay_pool.py` · the pool spawns the exec process before the dispatch-time validation; an invalid state discards a process that never carried a request · nit
- 2026-11-30 · DCM-CHAT-27 · `tests/test_policy_independent_masking.py` · old-consumer compatibility uses a representative fixture rather than executing a released consumer implementation · defect
