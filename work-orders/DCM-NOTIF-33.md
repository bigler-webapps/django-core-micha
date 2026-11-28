# DCM-NOTIF-33 - Name the NotificationPushActionToken expiry index in the model

Tier 3 (change inside shared-core). Report back to local_5b5543f0-e394-5ed1-b027-1de7bb41556e.

## Part A

Goal: dcm 3.47.0 shipped a migration/model mismatch. Migration 0012 names the index on
(expires_at, consumed_at) `notif_action_expiry_idx`, but `NotificationPushActionToken.Meta.indexes`
declares it without a name, so `makemigrations --check` in every consumer app wants a new
`0013_rename_...` migration (Gustav `test_migrations_complete` is red; GUS-NOTIF-5 waits).

Outcome: the model declares `name="notif_action_expiry_idx"`; no new migration; a dcm test asserts
`makemigrations --check --dry-run` finds no changes for the notifications app; patch release.

Scope: `notifications/models.py` (one index), one new test, version sync (`pyproject.toml`,
`CHANGELOG.md`). Exclusions: no migration, no other model or behaviour change.

Release: requested as 3.47.1, impossible because main is at 3.48.1 (DCM-DX-18); released as 3.48.2
and stated in the changelog.

Tests to write: notifications test running `makemigrations --check --dry-run` for the app label.

## Gate record

Gate #1 approved by the operator 2026-11-28 (requester message from Micha, via the DCM-DX-18 Orchestrator session).

## Part C (Orchestrator only)

Author: Orchestrator (small one-line fix; implementer dispatch skipped as disproportionate, independent review still runs).
