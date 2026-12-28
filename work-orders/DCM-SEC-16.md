# DCM-SEC-16 — A recovery request is decided once

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a decision about a recovery request of a locked-out person stands. Nobody can turn a rejected, used or expired request into a valid link again.
- Expected outcome:
  - `approve` and `reject` work only while the request is pending. In every other state (approved, rejected, completed, expired) the answer is `409` with `{"code": "Auth.RECOVERY_REQUEST_ALREADY_DECIDED", "detail": "..."}`; nothing of the request changes (state, note, who decided, times) and no mail is sent.
  - If two people decide at the same moment, exactly one decision counts; the other person gets the `409`. At most one mail with a link goes out per request.
  - A pending request can be approved however old it is, as today; the link is valid from the approval.
  - Refusals for missing rights and for the own request (`403`) come first and stay as they are.
- Operator decision 2026-12-28: a link that did not arrive is not sent again. The person makes a new request on the sign-in page, which is possible at any time, also with an earlier request open.
- Existing capabilities: the states and the single-use token of the request exist in the core; the support page of ucm already treats `409` as "settled meanwhile".

## Scope + non-goals
- In scope: deciding a request, through the routes and through the two service functions; changelog; patch version.
- Non-goals: sending a link again; the sign-in with the link; cleaning up old requests; who may decide (DCM-AUTH-25); any change in ui-core-micha (its text for the new code comes with UCM-AUTH-30) or in an app; moving the check of the own request (60004edf).
- Carried: none

## Tier · precondition / gate
- Tier: 3 (security: an authentication path). Effort: 2/10.
- Precondition: none.

## Risks
- A check that reads first and writes afterwards does not hold for two decisions at the same moment.
- `is_active()` and `is_expired()` count a pending request from its creation. Used as the condition, they would block approving a request that waited longer than the lifetime of a link.
- A mail sent before the decision is certain could carry a link that is not valid.

## Required evidence
New `tests/test_recovery_request_decided_once.py`, through the real routes unless stated:
- approve and reject on an approved, rejected, completed and expired request: `409` with the code, every field of the request unchanged, no mail;
- the link of a rejected or completed request still does not sign anybody in after the attempt;
- two decisions on the same request, both read while it was pending (through the service functions, with an object read before the other decision): one counts, the second is refused, one mail at most;
- a pending request older than the lifetime of a link is approved, its mail goes out and the link works;
- without rights and for the own request the answer stays `403`, also when the request is already decided.
Existing, unchanged: `tests/test_support_request_permissions.py`, `tests/test_account_mails.py`, `tests/test_single_use_cleanup_contract.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/auth/views.py:1018` `approve`, `:1038` `reject`; `_refuse_own_request` shows the answer format of a refusal.
- `src/django_core_micha/auth/services.py:40` `approve_recovery_request`, `:62` `reject_recovery_request`, `perform_recovery_login` (the sign-in with the link).
- `src/django_core_micha/auth/recovery.py`: `RecoveryRequest` with its states, `mark_resolved`, `mark_completed`, `approved_at` as start of the lifetime.
- `src/django_core_micha/auth/security.py:142` and `views.py:920`: where a request is created.
- `CHANGELOG.md`, `pyproject.toml` (version 5.15.2 today).
- Tests: `tests/test_support_request_permissions.py` shows the setup for people and roles, `tests/test_account_mails.py` the mails.
- Environment: PostgreSQL in the tests; `.venv-test/Scripts` first in PATH.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch through `run-worker.py --wo DCM-SEC-16 --repo django-core-micha` per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 3: lenses `requirements`, `engineering`, `tests`, `sec_review`. Name to the security lens: two decisions at the same moment, and every other way that brings a decided request back to approved.

## Verification

The tests of Part A, no whole suite locally; the publish run is the full suite. Acceptance: `work-orders/DCM-SEC-16.acceptance.json`.

## Register + commit

Patch release; confirm it on PyPI. Report that apps receive it with their next pin bump.

## Gate record

Gate #1 approved by the operator 2026-12-28 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the question about the drawing and the three orders DCM-SEC-16, UCM-AUTH-30, DCM-AUTH-20; text as of django-core-micha fe21525).

## Completion
