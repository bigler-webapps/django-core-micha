# DCM-AUTH-24 — Nobody sets the own account inactive

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a person who manages users cannot lock themselves, and thereby possibly the whole administration, out of an app.
- Expected outcome: `PATCH` and `PUT users/{id}/` on the own row are refused when they would make the account inactive, for every
  role and for superusers. The answer is `403` with `{"code": "Auth.OWN_ACCOUNT_DEACTIVATION", "detail": "..."}`; the detail says that
  another administrator has to do it. Nothing of the refused request is saved.
- Existing capabilities: `BaseUserViewSet.destroy` already refuses deleting the own account for everybody in the same form;
  `users/current/` accepts only safe profile fields. No control for it exists in ui-core-micha.

## Scope + non-goals
- In scope: the refusal in the shared user routes; one line in `docs/design/account-deletion.md` next to the rule for `DELETE`;
  changelog; patch version.
- Unchanged: people without user administration keep today's `400` with `disallowed_fields`; administrators edit the other fields of
  their own row, also with a request that carries `is_active` as true; deactivating and reactivating others follows today's rank rule.
- The changelog names what an app may notice: `bigler-consult` answers the own deactivation of the last owner with its own `400`
  today, and `backend/users/test_last_owner.py` expects that; it adapts with its next pin bump.
- Non-goals: two administrators deactivating each other at the same moment; a rule for the last administrator; the own role
  (`update-role`); a text or control in ui-core-micha; any change in an app.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (an authorization decision). Effort: 2/10.
- Precondition: none.

## Risks
- An app can replace the saving step of the shared view: `innoservice` overrides `perform_update` without calling the shared one, and
  `bigler-consult` overrides `update` and `perform_update`. The refusal must hold in both cases.
- The value arrives in several spellings (`false`, `"false"`, `0`), and a form-encoded `PUT` without the field counts as false. What
  decides is the value that would be saved, not the raw input.

## Required evidence
Extended `tests/test_self_edit_delete_restriction.py`:
- administrator by role and superuser, each with `PATCH` and `PUT`: `403` with the code, the account stays active, and another field
  sent along is not saved;
- the same with `"false"`, and with a form-encoded `PUT` that leaves the field out;
- the same on a view that overrides `perform_update` without calling the shared one;
- an administrator changes the own name with `PATCH`, and with `PUT` including `is_active: true`: saved as today.
Existing, unchanged: the other tests of that file, `tests/test_account_self_deletion.py`, and `tests/test_user_rank_rule.py`
except the last assertions of `test_level_two_self_edit_rules_remain_in_force`: the own deactivation of a users manager now
expects `403` and an account that stays active (the old expectation was the behaviour this order removes).

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/auth/views.py:405` `BaseUserViewSet.update`: serves `PATCH` and `PUT`; resolves the row, applies the rank rule, and the safe-field rule for people without user administration.
- `src/django_core_micha/auth/views.py:439` `destroy`: the existing refusal for the own row and its answer format.
- `src/django_core_micha/auth/views.py:392` `current`: has its own field rule, not affected.
- `src/django_core_micha/auth/serializers.py:144` `BaseUserSerializer`: `is_active` is writable; apps subclass it, tests use a serializer of their own.
- `innoservice/backend/users/views.py:30` and `bigler-consult/backend/users/views.py:48-58`: the overrides to survive (read only).
- `docs/design/account-deletion.md:213`: the rule for `DELETE` on the own row.
- `CHANGELOG.md`, `pyproject.toml` (version 5.15.0 today).
- Tests: `tests/test_self_edit_delete_restriction.py` has the views, fixtures and request helper; the helper sends form data unless told otherwise.
- Environment: tests need `.venv-test/Scripts` first in PATH.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch through `run-worker.py --wo DCM-AUTH-24 --repo django-core-micha` per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 3: lenses `requirements`, `engineering`, `tests`, `sec_review`. Name to the security lens: ways around the refusal through an
app's override or another spelling of the value, and an administrator who can no longer edit the own profile.

## Verification

The tests of Part A, no whole suite locally; the publish run is the full suite. Acceptance: `work-orders/DCM-AUTH-24.acceptance.json`.

## Register + commit

Patch release; confirm it on PyPI. Report that apps receive it with their next pin bump and that `bigler-consult` adapts
`backend/users/test_last_owner.py` with it.

## Gate record

Gate #1 approved by the operator 2026-12-27 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the question whether to approve and start DCM-AUTH-24 and have it published as a patch version; it covers Part A as of 7d5876f).

2026-12-27 Operator: in `tests/test_user_rank_rule.py` the last assertions of `test_level_two_self_edit_rules_remain_in_force` change to `403` with the account staying active; Part A, Required evidence, says so (answer "Test anpassen" to the question in the Orchestrator chat "DCM-AUTH-24 Eigenes Konto nicht selbst stilllegen").

## Completion
