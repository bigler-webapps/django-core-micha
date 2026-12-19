# DCM-SEC-15 — Upload extension from the detected type, soft-deleted attachments gone, generated .env private (S302, S282, S435)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: close the dcm file and data findings.
- Expected outcome:
  - **S302 (P3).** `SafeFileField`/`SafeImageField` store a file with the extension of its detected type, never the client's extension when the two disagree. A file whose detected type is not allowed is still refused. Today a polyglot keeps a client extension such as `.html`, protected only by the Traefik download headers.
  - **S282 (P4).** Soft-deleting a message removes its attachment rows and blobs, including thumbnails, in the same transaction. The serializer and the download view also refuse attachments of a deleted message.
  - **S435 (Hardening, dcm part).** `scripts/generate_env.py` creates the file with mode 0600, using `os.open` with explicit mode, and writes it atomically. The server-side permissions belong to WM-SEC-66.
- Existing capabilities:
  - `detect_mime` and `validate_upload`;
  - the messaging soft-delete service;
  - the storage backend's delete.

## Background
- Findings S302, S282 and S435 in `webapp-management/SECURITY_FINDINGS.md`, verified on `main` 78c98bb.

## Scope
1. S302: map the detected MIME type to a canonical extension in `pre_save`; tests with a polyglot (PNG bytes named `.html`) and a correct file.
2. S282: delete attachments and blobs on soft delete; refuse attachments of a deleted message in serializer and download; tests.
3. S435: create with mode 0600 and replace atomically; a test on POSIX that the mode is 0600.
4. A patch release with a changelog entry.

## Non-goals / do-not-touch
- Existing stored files are not renamed (forward only).
- No change to the Traefik headers.
- `/srv/apps` permissions and the deploy action (WM-SEC-66).
- No new dependency.

## Tier · precondition / gate
- Tier 3: data exposure (files, deleted messages, secrets on disk).
- Effort: 3/10.
- No precondition.
- Gate #1 approved (Gate record).

## Risks
- **A consumer depends on the original extension:** for example a download name shown to the user. The stored name changes only its extension. The display name stays if the model keeps one; check the consumers' upload fields.
- **Soft delete is used as an undo:** blobs are gone afterwards. Check that no consumer offers a restore.

## Required evidence
- Tests as in Scope items 1 to 3.
- Affected set: `validators`, `fields`, `messaging`, `scripts`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map
- S302:
  - `src/django_core_micha/validators/upload.py:52-109` (`validate_upload` `:87-109`, `detect_mime` check `:100-109`);
  - `src/django_core_micha/fields/safe_file.py:85-94` (`pre_save`, filename only).
- S282:
  - `src/django_core_micha/messaging/services.py:202-213` (`soft_delete_message`);
  - `messaging/serializers.py:109`;
  - `messaging/views.py:264-276` (`AttachmentDownloadView.get`).
- S435: `src/django_core_micha/scripts/generate_env.py:29-33` (`open(path, "w")` at `:31`).
- Tests under `tests/`; `CHANGELOG.md`, `pyproject.toml`.
- Environment: tests through the Orchestrator's run. Do not open any `.env`.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`, through `run-worker.py --wo DCM-SEC-15 --repo django-core-micha`.

Launch evidence: unverified until dispatch.

## Review routing

Tier 3: `reviewer` (requirements, engineering, tests lenses) and `sec_reviewer`, on the corrected diff, once.

## Verification

Scoped tests through `tests.py --wo DCM-SEC-15 --select`, then `acceptance.py`. Before release, check the consumers for a restore of soft-deleted messages and for code that reads the original extension.

## Register + commit

Register through `wo.py` only. Commit on `main`. After the release, the Security chat sets the covered findings to `[p]` (S435 only for its dcm part).

## Gate record


Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi, release of security wave 2: "Ich gebe sie frei, du koordinierst DCM"). DCM slot coordinated by the BCO Expertenchat after DCM-BILL-24.
- Operator decision 2026-12-17 in the Security chat: creating the WOs, "Ja, anlegen".
- Rules set by the Security chat without a further operator decision, named for Gate #1:
  - forward only for stored files;
  - soft delete removes blobs.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-SEC-15-T1 | T | pass | 2026-12-19 02:24 | .claude/scratch/acceptance-DCM-SEC-15 @790e0b5+d8b57f21; scope backend, 3033 tests; wall 588.10s; reported test time 551.96s; files/classes: src.django_core_micha.activity.tests.test_policy 0.00s, src.django_core_micha.activity.tests.test_services 0.67s, src.django_core_micha.activity.tests.test_views 0.33s, src.django_core_micha.assistant.tests.test_aborted_turn_cost 1.60s, src.django_core_micha.assistant.tests.test_access_recheck 1.70s, src.django_core_micha.assistant.tests.test_actor_chat_authorization 5.15s, src.django_core_micha.assistant.tests.test_cancel_during_turn_start 0.14s, src.django_core_micha.assistant.tests.test_chat_field_selection 5.48s, src.django_core_micha.assistant.tests.test_chat_list 0.23s, src.django_core_micha.assistant.tests.test_chat_masking_modes 15.62s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 3.58s, src.django_core_micha.assistant.tests.test_chunk_b 1.62s, src.django_core_micha.assistant.tests.test_cli_bridge_answer 1.73s, src.django_core_micha.assistant.tests.test_cli_pre_init 1.25s, src.django_core_micha.assistant.tests.test_client_context 0.79s, src.django_core_micha.assistant.tests.test_completion 3.57s, src.django_core_micha.assistant.tests.test_completion_structured 12.20s, src.django_core_micha.assistant.tests.test_core 4.07s, src.django_core_micha.assistant.tests.test_driver_logging 0.03s, src.django_core_micha.assistant.tests.test_generated_title 21.59s, src.django_core_micha.assistant.tests.test_group_authority 0.59s, src.django_core_micha.assistant.tests.test_group_catalogue_validation 0.00s, src.django_core_micha.assistant.tests.test_group_chat_summary 2.79s, src.django_core_micha.assistant.tests.test_group_context_filtering 0.26s, src.django_core_micha.assistant.tests.test_group_only_chat 4.73s, src.django_core_micha.assistant.tests.test_limit_models 3.18s, src.django_core_micha.assistant.tests.test_live_group_boundaries 0.47s, src.django_core_micha.assistant.tests.test_live_group_intersection 0.17s, src.django_core_micha.assistant.tests.test_live_group_migration 8.12s, src.django_core_micha.assistant.tests.test_lookup_authorization 0.05s, src.django_core_micha.assistant.tests.test_managed_policy 15.06s, src.django_core_micha.assistant.tests.test_mcp_actions 7.84s, src.django_core_micha.assistant.tests.test_mcp_client_compatibility 1.52s, src.django_core_micha.assistant.tests.test_mcp_disclosure 8.01s, src.django_core_micha.assistant.tests.test_mcp_field_selection 11.68s, src.django_core_micha.assistant.tests.test_mcp_masking_modes 13.18s, src.django_core_micha.assistant.tests.test_mcp_oauth 1.59s, src.django_core_micha.assistant.tests.test_mcp_object_grants 5.84s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.03s, src.django_core_micha.assistant.tests.test_mcp_refresh_tokens 1.15s, src.django_core_micha.assistant.tests.test_mcp_request_tolerance 1.71s, src.django_core_micha.assistant.tests.test_mcp_route_availability 0.05s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 9.33s, src.django_core_micha.assistant.tests.test_object_grants 1.67s, src.django_core_micha.assistant.tests.test_pre_init_timeout 3.88s, src.django_core_micha.assistant.tests.test_protected_context_static 0.88s, src.django_core_micha.assistant.tests.test_protected_delivery 0.62s, src.django_core_micha.assistant.tests.test_protected_input 11.09s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 1.92s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 4.49s, src.django_core_micha.assistant.tests.test_protected_turn_flow 1.16s, src.django_core_micha.assistant.tests.test_provider_execution 1.25s, src.django_core_micha.assistant.tests.test_review_fixes_shared_structured 3.82s, src.django_core_micha.assistant.tests.test_scope_list_status 0.16s, src.django_core_micha.assistant.tests.test_session_upkeep 1.67s, src.django_core_micha.assistant.tests.test_shared_live_view 0.19s, src.django_core_micha.assistant.tests.test_shared_scopes 0.56s, src.django_core_micha.assistant.tests.test_structured_turns 0.78s, src.django_core_micha.assistant.tests.test_subscription_capability 1.89s, src.django_core_micha.assistant.tests.test_subscription_chat_protection 18.51s, src.django_core_micha.assistant.tests.test_subscription_completion_protection 3.99s, src.django_core_micha.assistant.tests.test_tool_handlers 0.74s, src.django_core_micha.assistant.tests.test_tool_result_validity 1.93s, src.django_core_micha.assistant.tests.test_tool_result_validity_cli_bridge 0.13s, src.django_core_micha.assistant.tests.test_tool_result_validity_context 1.21s, src.django_core_micha.assistant.tests.test_tool_result_validity_regressions 2.44s, src.django_core_micha.assistant.tests.test_tools_for_chat 3.01s, src.django_core_micha.assistant.tests.test_turn_hooks 1.33s, src.django_core_micha.assistant.tests.test_turn_safeguards 0.35s, src.django_core_micha.assistant.tests.test_usage_cost_chunk_a 0.94s, src.django_core_micha.messaging.tests.test_attachments 1.66s, src.django_core_micha.messaging.tests.test_crypto 0.01s, src.django_core_micha.messaging.tests.test_message_deletion_attachments 0.70s, src.django_core_micha.messaging.tests.test_models 0.16s, src.django_core_micha.messaging.tests.test_notifications 2.44s, src.django_core_micha.messaging.tests.test_policy 0.00s, src.django_core_micha.messaging.tests.test_serializers 1.02s, src.django_core_micha.messaging.tests.test_services 5.24s, src.django_core_micha.messaging.tests.test_views 4.66s, src.django_core_micha.messaging.tests.test_ws_inventory 0.00s, src.django_core_micha.notifications.tests.test_canonical_notification_api 4.10s, src.django_core_micha.notifications.tests.test_delivery 0.65s, src.django_core_micha.notifications.tests.test_dispatch 1.02s, src.django_core_micha.notifications.tests.test_migrations_in_sync 0.26s, src.django_core_micha.notifications.tests.test_models 0.04s, src.django_core_micha.notifications.tests.test_notif26_reach_and_subscriptions 1.37s, src.django_core_micha.notifications.tests.test_notification_api 2.21s, src.django_core_micha.notifications.tests.test_notification_feed_indexes 12.32s, src.django_core_micha.notifications.tests.test_notification_models 0.45s, src.django_core_micha.notifications.tests.test_preference_matrix 6.30s, src.django_core_micha.notifications.tests.test_prune_notifications 0.13s, src.django_core_micha.notifications.tests.test_push_action_endpoints 6.39s, src.django_core_micha.notifications.tests.test_push_actions 1.45s, src.django_core_micha.notifications.tests.test_push_subscription 0.13s, src.django_core_micha.notifications.tests.test_push_worker_integration 2.89s, src.django_core_micha.notifications.tests.test_recipient_language 2.26s, src.django_core_micha.notifications.tests.test_todo_digests 3.23s, src.django_core_micha.notifications.tests.test_todo_engine 0.01s, src.django_core_micha.notifications.tests.test_todo_registry 0.01s, src.django_core_micha.notifications.tests.test_todo_service 2.90s, src.django_core_micha.notifications.tests.test_validators 0.01s, src.django_core_micha.notifications.tests.test_ws_inventory 0.01s, src.django_core_micha.onboarding.tests.test_onboarding 0.62s, src.django_core_micha.privacy.tests.test_choices_api 0.51s, src.django_core_micha.privacy.tests.test_failures_and_checks 0.37s, src.django_core_micha.privacy.tests.test_guard_and_ordering 0.84s, src.django_core_micha.privacy.tests.test_manifest 0.03s, src.django_core_micha.privacy.tests.test_retention_and_isolation 0.32s, src.django_core_micha.privacy.tests.test_review_hardening 0.40s, src.django_core_micha.receipts.tests.test_managed_receipts 1.79s, src.django_core_micha.receipts.tests.test_receipts 2.83s, src.django_core_micha.receipts.tests.test_receipts_context_currency 0.75s, src.django_core_micha.scheduler.tests.test_declaration 0.03s, src.django_core_micha.scheduler.tests.test_engine 0.04s, src.django_core_micha.scheduler.tests.test_runner 4.05s, src.django_core_micha.terms.tests.test_terms 2.54s, tests.test_aborted_turn_cost 22.33s, tests.test_account_rate_limits 0.02s, tests.test_admin_mfa_middleware.TestCallGate 0.05s, tests.test_admin_mfa_middleware.TestHasMfa 0.01s, tests.test_admin_mfa_middleware.TestNeedsMfaCheck 0.02s, tests.test_admin_session_mfa 0.11s, tests.test_ai_policy 38.12s, tests.test_ai_policy_access_upgrade 3.16s, tests.test_ai_policy_transport 0.01s, tests.test_assistant_masking 0.06s, tests.test_auditlog.TestMiddleware 0.03s, tests.test_auditlog.TestPruneCommand 0.24s, tests.test_auditlog.TestRedact 0.01s, tests.test_auditlog.TestRegister 0.02s, tests.test_auditlog.TestSignals 0.43s, tests.test_auth_perf 0.20s, tests.test_auth_policy_cache 0.49s, tests.test_auth_policy_threshold 0.80s, tests.test_auth_throttles 0.01s, tests.test_auth_throttles.TestPerAccessCodeScopedRateThrottle 0.01s, tests.test_auth_throttles.TestPerEmailScopedRateThrottle 0.01s, tests.test_authn_audit.TestEmailSignals 0.27s, tests.test_authn_audit.TestMfaSignals 0.11s, tests.test_authn_audit.TestPasswordSignals 0.07s, tests.test_authn_audit.TestPiiGuard 0.11s, tests.test_authn_audit.TestSocialSignals 0.08s, tests.test_authn_audit.TestUserLoggedIn 0.18s, tests.test_authn_audit.TestUserLoggedOut 0.03s, tests.test_authn_audit.TestUserLoginFailed 0.07s, tests.test_bootstrap 3.06s, tests.test_channel_layer 0.76s, tests.test_client_ip 0.02s, tests.test_database_driver 0.16s, tests.test_declared_dependencies 1.35s, tests.test_detector_rotation_confirmation 14.37s, tests.test_drf_audit.TestAuditFailureSafety 0.03s, tests.test_drf_audit.TestNotAuthenticated 0.05s, tests.test_drf_audit.TestPermissionDenied 0.13s, tests.test_drf_audit.TestThrottled 0.11s, tests.test_drf_audit.TestUnhandledException 0.03s, tests.test_drf_stock_throttle_identity 0.01s, tests.test_drift_check 0.16s, tests.test_email_provider.TestEmailProviderResolution 0.02s, tests.test_extraction 0.16s, tests.test_extraction_cache_safety 0.81s, tests.test_generate_env 0.13s, tests.test_generate_env_file_write 0.05s, tests.test_generate_env_identity 0.26s, tests.test_health_view 3.04s, tests.test_health_view.TestBackwardCompat 0.40s, tests.test_health_view.TestConfigCheck 0.02s, tests.test_health_view.TestDbFailureRedaction 0.02s, tests.test_health_view.TestMigrationsCheck 0.01s, tests.test_health_view.TestVersionInfo 0.30s, tests.test_invite_link_lifetime 0.15s, tests.test_masking_batched_detection 0.04s, tests.test_masking_chunked_detection 1.07s, tests.test_masking_field_selection 0.36s, tests.test_masking_profiles 1.35s, tests.test_masking_static_text 0.05s, tests.test_mcp_egress_structure_masking 0.07s, tests.test_operator_policy_ack_binding 0.81s, tests.test_operator_policy_regressions 0.70s, tests.test_operator_route_dispatch 10.11s, tests.test_operator_route_recheck_and_summary 12.14s, tests.test_optional_extras 4.28s, tests.test_policy_independent_masking 2.48s, tests.test_policy_operator_route_v2 1.92s, tests.test_redis_sessions_config 0.01s, tests.test_registration_context_serializer 0.01s, tests.test_registration_extension 2.57s, tests.test_registration_throttles 0.13s, tests.test_reimbursements_core 0.04s, tests.test_reimbursements_render 2.20s, tests.test_run_dev 0.17s, tests.test_safe_file_detected_extension 0.07s, tests.test_safe_file_field.TestSafeFileFieldDeconstruct 0.00s, tests.test_safe_file_field.TestSafeFileFieldInit 0.01s, tests.test_safe_file_field.TestSafeFileFieldPreSave 0.01s, tests.test_safe_file_field.TestSafeFileFieldValidatorBehaviour 0.00s, tests.test_safe_file_field.TestSanitizeFilename 0.01s, tests.test_safe_file_field.TestValidateUpload 0.01s, tests.test_safe_image_field.TestSafeImageFieldDefaults 0.01s, tests.test_safe_image_field.TestSafeImageFieldOverride 0.00s, tests.test_safe_image_field.TestSafeImageFieldValidation 0.01s, tests.test_security_abuse_bounds 0.64s, tests.test_security_notifications 3.30s, tests.test_self_edit_delete_restriction 1.19s, tests.test_settings_base_dependencies 4.02s, tests.test_single_use_cleanup_contract 8.61s, tests.test_single_use_concurrency_and_binding 4.42s, tests.test_social_auto_connect 0.75s, tests.test_spreadsheet_safety 0.05s, tests.test_stable_family_contract 16.60s, tests.test_static_immutable 0.69s, tests.test_sync_secrets 14.13s, tests.test_sync_secrets_ops_delivery 7.02s, tests.test_test_management 0.92s, tests.test_test_management_bridge 0.01s, tests.test_test_management_consumers 2.33s, tests.test_test_management_disposal 1.27s, tests.test_test_management_disposal_proof 0.01s, tests.test_test_management_http_relay 0.01s, tests.test_test_management_isolation 0.06s, tests.test_test_management_launcher 0.32s, tests.test_test_management_mail_capture 4.84s, tests.test_test_management_persistent_relay 7.34s, tests.test_test_management_pgvector_proof 0.36s, tests.test_test_management_postgis_proof 0.39s, tests.test_test_management_proxy_backlog 0.79s, tests.test_test_management_relay_dispatch 2.33s, tests.test_test_management_relay_snapshot 0.03s, tests.test_test_management_safety 0.58s, tests.test_test_management_single_use 1.51s, tests.test_test_management_single_use_disposal 0.11s, tests.test_test_management_synthetic_config 2.16s, tests.test_testpaths_coverage 0.01s, tests.test_turnstile 0.03s, tests.test_user_create_permission 0.79s, tests.test_user_rank_rule 2.53s, tests.test_ws_permissions 0.07s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
- Acceptance T1 (whole backend scope, 3033 tests, slot of the Security Expert): first run 1 failure, `scheduler/tests/test_runner.py::test_only_one_database_session_holds_the_advisory_lock` (advisory-lock session timing, code untouched by this WO); alone on the same tree it passed, and the rerun of T1 passed (table above, tree 790e0b5+d8b57f21). pre-existing red: flaky, not reproduced; the test is a candidate for a flake rebuild if it recurs.
- Operator rule 2026-12-19 (precedes Part A item 4): no version bump, no release heading; the CHANGELOG entry sits under `## Unreleased`; the register goes to `in-review`. The patch release is collected into a later batch.
- Implemented: claude/sonnet (writer, L3) with a fix round (L2); the Orchestrator (claude/claude-sonnet-5-5) restored the old `sanitize_filename` ordering in `safe_file.py` and made two small post-review edits (see below).
- S302: `extension_for_detected_type` in `validators/upload.py` (canonical extension from `filetype`), applied in `SafeFileField.pre_save` before the file is committed to storage; forward only. The `sanitize_filename` step after `FileField.pre_save` is dead code (the file is committed by then); the worker briefly activated it, which would have changed every consumer's stored names, so it was kept as it was (carried row).
- S282: `delete_message_attachments` (rows in the transaction, blobs and thumbnails on commit, no storage name in logs); the serializer returns no attachments for a deleted message; the download view answers 404.
- S435 dcm part: `write_env_file` creates a temp file next to the target with `O_EXCL` and mode 0600 and swaps it in with `os.replace`.
- Review: round 1 raised 8, round 2 (closing) raised 6, no blocker; `requirements` raised the missing version bump twice (rejected: operator rule). Accepted fixes: logging of storage names, early return without attachments, tests for thumbnail-less attachments, a failing blob delete, mechanics of the 0600 creation, `SafeImageField`, undetectable content, committed files. Carried: 4 rows in `work-orders/carried.md` (orphaned blob after a failed storage delete is the only defect) plus one pre-existing note on the dead sanitize step.
- Self-check of the two edits after round 2 (logger.error with the exception class instead of logger.exception; FlakyStorage text embeds the name; new committed-file test): small, inside reviewed findings; affected set 203 green, 0 red.
- Tests: `tests.py --wo DCM-SEC-15 --select ...` with `PYTHONPATH=<webapps>/django-core-micha/src`: 203 listed, 203 green (the POSIX-only mode assertions skip on this Windows host; the mechanics are pinned platform-independently by spying `os.open`/`os.replace`).
- Consumer check (Part C): no consumer restores a soft-deleted message (no backend path sets `deleted_at` back to null; the `Chat.restore` string in `ui-core-micha` is an unused translation entry). Code reading the stored extension: hram `news` maps `.jpg/.jpeg/.png/.webp` to a content type (compatible with the canonical `.jpg`); hram `scenario` and `population_grid` accept `.tif/.tiff` (canonical `.tif`); maana `qda` reads the client name for transcription, not the stored name; jg-ferien `SafeImageField` uses go through Django URLs, no extension dependence found. Existing stored files are not renamed.
- Part B: accurate.
