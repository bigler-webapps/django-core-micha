# DCM-AUTH-21 — A removed password stays removed

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: saving an account without a usable password removes the password.
- Expected outcome: a password that the app or the sign-in library removes on purpose no longer works afterwards. A person with a confirmed address and a password who signs in with Google or Microsoft keeps the password and can use both ways.
- Existing capabilities: `InvitationOnlySocialAdapter.authenticate_by_email` already matches only accounts with a confirmed address (5.9.0), and the sign-in library removes a password only for an unconfirmed address.

## Scope + non-goals
- In scope: remove the `pre_save` receiver `prevent_password_wipe` in `auth/signals.py` with no replacement; changelog entry; version bump at patch level.
- Non-goals: no change to matching or connecting of provider sign-ins, to settings, or to existing accounts and data. No app is changed; apps take the version with their next pin bump.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (it decides whether a password keeps working).
- Precondition: none.

## Risks
- A code path that saves an account with an empty or unusable password now takes effect. Searched on 2026-12-25 in all repositories: apps do this only for newly created accounts, in test fixtures for new accounts, and in deliberate removals.
- A person whose password is removed sets a new one through «Passwort vergessen».
- The receiver existed so that connecting a provider keeps the password. That now rests on the library's own condition; the second test below holds it.

## Required evidence
Tests in `tests/test_password_removal.py` (new):
1. An account with a password, saved after `set_unusable_password()`, has no usable password, with a full save and with `update_fields`.
2. An account with a confirmed address and a password signs in with Google by address: it is connected and the password still works.
3. The library's removal for an unconfirmed address (`wipe_credentials_if_unverified`) takes effect.
Existing tests run unchanged: `tests/test_social_auto_connect.py`, `tests/test_social_signup.py`, `tests/test_account_without_password.py`, `tests/test_single_use_cleanup_contract.py`, `tests/test_authn_audit.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Affected:** `src/django_core_micha/auth/signals.py:275` (receiver `prevent_password_wipe`), `CHANGELOG.md`, `pyproject.toml` (version).
- **New test file:** `tests/test_password_removal.py`.
- **Existing helpers:** sign-in helpers in `tests/test_social_auto_connect.py` and `tests/test_social_signup.py`.
- **Environment:** tests need `.venv-test/Scripts` first in PATH and the running test database.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch through `run-worker.py --wo DCM-AUTH-21 --repo django-core-micha` per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 3: lenses `requirements`, `engineering`, `tests`, `sec_review`. Name to the security lens: taking over an existing account, a removed password that keeps working, an honest person losing the password.

## Verification

The tests of Part A, then the whole core suite before landing (publish runs it). Acceptance: `work-orders/DCM-AUTH-21.acceptance.json`.

## Register + commit

Next patch release; confirm it on PyPI. Report that apps receive it with their next pin bump.

## Gate record

Gate #1 approved by the operator 2026-12-25 (click «Freigeben» on the question in this order's requirements chat).

## Completion
