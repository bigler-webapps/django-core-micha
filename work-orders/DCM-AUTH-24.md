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


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-AUTH-24-T1 | T | pass | 2026-12-27 15:37 | .claude/scratch/acceptance-DCM-AUTH-24 @5ebfb4d+972577fe; scope backend, 47 tests, batched x2; shared batch wall 13.42s; reported test time 11.12s; files/classes: tests.test_account_self_deletion 3.64s, tests.test_self_edit_delete_restriction 7.01s, tests.test_user_rank_rule 0.47s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-24-T2 | T | pass | 2026-12-27 15:37 | .claude/scratch/acceptance-DCM-AUTH-24 @5ebfb4d+972577fe; scope backend, 71 tests, batched x2; shared batch wall 13.42s; reported test time 11.12s; files/classes: tests.test_account_self_deletion 3.64s, tests.test_self_edit_delete_restriction 7.01s, tests.test_user_rank_rule 0.47s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 118 green 114 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-AUTH-24/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-AUTH-24.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 7 raised · 2 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-AUTH-24-r1/collected.json)
- Findings not accepted: a92a52ba none-for-rejected duplicate; 2aae6fde none-for-rejected incorrect; e613503d none-for-rejected by_design; afcdcfe8 none-for-rejected by_design; b1a61a29 none-for-rejected by_design [Judgement: add per-finding reason text]
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high
- Part B: accurate. Part A was wrong in one point, found by the test gate: it listed `tests/test_user_rank_rule.py` as unchanged although one of its tests asserted the behaviour this order removes (operator amendment, Gate record).
- Lessons learned: before an Envelope names an existing test file as unchanged, search it for the behaviour the order removes (here `is_active` on the own row).
- Reasons for the findings not accepted: a92a52ba same gap as b38c33ac. 2aae6fde the second validation is safe for uploads (the core validators restore the file position, Django rewinds before saving) and costs a few queries on an own-row edit by an administrator only; the pre-check is what covers an app's own `perform_update`. e613503d same form as the refusal in `destroy`, the code is what a client translates. afcdcfe8 a small change to existing logic in an already large module, allowed by the file-size rule. b1a61a29 the patch release is the operator's Gate #1 decision.
- Self-check of the edits after the review: two assertions added in `tests/test_self_edit_delete_restriction.py` for the accepted findings (PATCH persists the name; the refusal carries a detail) and the operator-approved expectation in `tests/test_user_rank_rule.py`. Test code only, no product code; the three affected files ran green afterwards (118 listed, 4 skipped on purpose).
- Release note for the apps: they receive the change with their next pin bump; `bigler-consult` then adapts `backend/users/test_last_owner.py`.
<!-- closeout:end -->