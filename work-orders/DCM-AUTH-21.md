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

Built: the `pre_save` receiver `prevent_password_wipe` is removed without replacement, with the two imports only it used; changelog and version 5.12.2. Apps receive it with their next pin bump.

Deviations and self-check:
- Part A test 2 as first written called the core's connect receiver directly and never reached the library's removal condition. The Orchestrator rewrote it before the review: the whole Google callback, asserting that the condition is asked and the password still works.
- After the review (round 1, no blocker): one parametrized test for a save with `password = ""` added by the fix worker (test only, no second review).
- Mutation check with the old receiver temporarily restored: 5 of 6 new tests red, the Google sign-in test green (it holds the unchanged branch). `signals.py` afterwards identical to the reviewed content.
- `tests/test_security_notifications.py`: one comment that named the removed receiver corrected.
- Checked for the review's consumer-path concern: no Python file in the workspace imports the removed name; the core has no writable password field, and its one password write on an existing account (`invitations/views.py`) refuses an empty value.
- Google routes were excluded from the review payload (`personal_data`: the author line of `pyproject.toml` is in the diff context). The Codex account was on quota hold.
- Review counts: the generated block below counts every lens report (23 raised, 4 accepted). Deduplicated: 18 raised, 2 accepted (the empty-password test, defect; the red-before proof, nit). The register line carries the deduplicated numbers. `engineering` and `sec_review` ran on the same model family as the authors.
- Whole core suite after the last change: 4656 listed, 0 red, 7 skipped.


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-AUTH-21-T1 | T | pass | 2026-12-25 15:45 | .claude/scratch/acceptance-DCM-AUTH-21 @850a9af+c09e6da2; scope backend, 6 tests, batched x2; shared batch wall 15.06s; reported test time 12.01s; files/classes: tests.test_account_without_password 0.21s, tests.test_authn_audit.TestEmailSignals 0.02s, tests.test_authn_audit.TestMfaSignals 0.02s, tests.test_authn_audit.TestPasswordSignals 0.02s, tests.test_authn_audit.TestPiiGuard 0.01s, tests.test_authn_audit.TestSocialSignals 0.02s, tests.test_authn_audit.TestUserLoggedIn 0.02s, tests.test_authn_audit.TestUserLoggedOut 0.01s, tests.test_authn_audit.TestUserLoginFailed 0.01s, tests.test_password_removal 6.95s, tests.test_single_use_cleanup_contract 2.72s, tests.test_social_auto_connect 0.12s, tests.test_social_signup 1.86s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-21-T2 | T | pass | 2026-12-25 15:45 | .claude/scratch/acceptance-DCM-AUTH-21 @850a9af+c09e6da2; scope backend, 93 tests, batched x2; shared batch wall 15.06s; reported test time 12.01s; files/classes: tests.test_account_without_password 0.21s, tests.test_authn_audit.TestEmailSignals 0.02s, tests.test_authn_audit.TestMfaSignals 0.02s, tests.test_authn_audit.TestPasswordSignals 0.02s, tests.test_authn_audit.TestPiiGuard 0.01s, tests.test_authn_audit.TestSocialSignals 0.02s, tests.test_authn_audit.TestUserLoggedIn 0.02s, tests.test_authn_audit.TestUserLoggedOut 0.01s, tests.test_authn_audit.TestUserLoginFailed 0.01s, tests.test_password_removal 6.95s, tests.test_single_use_cleanup_contract 2.72s, tests.test_social_auto_connect 0.12s, tests.test_social_signup 1.86s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: GREEN listed 4656 green 4649 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-AUTH-21/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-AUTH-21.md, acceptance block)
- Review: claude/haiku, claude/sonnet · lenses: requirements, engineering, tests, sec_review · 23 raised · 4 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-AUTH-21-r1/collected.json)
- Findings not accepted: 234aed06 blocker incorrect; ae0aa1b5 defect incorrect; 6c41d796 defect by_design; 4fbfac30 nit by_design; 06433708 nit duplicate; 36bc9e25 defect incorrect; 51198237 nit already_handled; 74eea87f unknown duplicate; 8adf584c defect out_of_scope; 155b1b96 defect by_design; 93a82230 defect already_handled; a21f26a8 defect incorrect; 06dca273 nit by_design; 05cd4982 defect duplicate; 988d3288 nit incorrect; 25a059e1 defect by_design; d1e9884b defect already_handled; ee1dd746 nit by_design; 202073b9 nit by_design [Judgement: the two "missing" findings are wrong, the Gate record and Part B exist and the lens sees Part A only. The removed name is a signal receiver nobody imports, so the approved patch level stands. Microsoft, a password sign-in afterwards and a flow-level removal test are beyond Part A evidence; the adapter matches confirmed addresses only. The spy's argument is keyword-only in the library.]
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: claude/haiku, claude/sonnet
- Part B: errors: the comment in tests/test_security_notifications.py was not in the map (Orchestrator)
- Lessons learned: (1) a test that claims a provider sign-in keeps a password must drive the whole callback; calling the core's connect receiver alone never reaches allauth's removal condition. (2) The requirements lens receives Part A only and reports Gate record and Part B as missing. (3) tests.py and acceptance.py on this repo need .venv-test/Scripts first in PATH, else BLOCKED with a bare WinError 2.
<!-- closeout:end -->