# DCM-AUTH-16 — Form errors stay at a field named message, code, params or i18nKey

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: a refused form field shows its error at the field, also when the field is called `message`, `code`, `params` or `i18nKey`.
- Expected outcome:
  1. A field error of the REST framework (a list of errors, or nested errors of a sub-form) under one of these four names is reported with this name as `field` and with its own code and message, like the error of any other field.
  2. This also holds next to other fields and inside nested forms and lists; the path of the field is complete.
  3. A finished error object as the apps raise it today (`code`, `message`, `i18nKey` as plain values, `params` as an object with any content) gives the same answer as today.
  4. Answers for 401, 403 and 429 and their audit entries do not change.
- Existing capabilities: bigler-consult carries a corrected copy of this handler; it shows the need and most of the rule.

## Scope + non-goals
- In scope: the shared error handler, tests, `CHANGELOG.md`, version bump (with the package).
- Carried: none
- Non-goals: removing the copy in bigler-consult (that app does it with its pin), the shape of the answer, frontend code.

## Tier · precondition / gate
- Tier: 2 (changed logic of a shared handler; no authorization decision changes). Effort: 2/10.
- Package: DCM-AUTH-16, DCM-NOTIF-37 and DCM-DX-28 are one package: one session, one release. The Tier 1 entry DCM-DX-22 joins it.

## Risks
- Every app uses this handler. An error object that carries a list inside `params` must stay an error object; the copy in bigler-consult looks only at the first level. T1 covers this case.
- Rollback: the previous version.

## Required evidence
- T1, new file `tests/test_exception_handler_fields.py`: each of the four names as a field, alone, with other fields, nested and in a list; finished error objects with and without `params`, with a list inside `params`; plain and list errors without a field.
- T2: `tests/test_drf_audit.py` stays green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Place:** `src/django_core_micha/auth/exception_handler.py:31-75` (`_is_error_object`, `_flatten`).
- **Reference (read only):** `bigler-consult/backend/backend/exception_handler.py`.
- **Existing tests of the handler:** `tests/test_drf_audit.py`.
- **Constraint:** the REST framework turns plain values of a `ValidationError` into `ErrorDetail` strings and field errors into lists.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 2 without frontend: requirements, engineering and tests, one round over the diff of the whole package.

## Verification

Acceptance protocol `work-orders/DCM-AUTH-16.acceptance.json`. No CI run of its own beyond the release run.

## Register + commit

Per `AGENTS.md` → Finalize. The completion report names the published version for bigler-consult.

## Gate record

Gate #1 approved by the operator 2026-12-31 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the three packages): package DCM-DX-28, DCM-NOTIF-37, DCM-AUTH-16 with DCM-DX-22, including its minor or patch release.

## Completion

- Release 5.19.0 (version for bigler-consult; it can drop its own copy of the handler with this pin).
  Implementation: claude/sonnet; fixes and release: Orchestrator.
- Compared with the copy in bigler-consult: a list beside the four names means field errors in both; the core also
  reads a nested sub-form (a dict value) as field errors, which the copy does not.
- Review: package round 1, recorded in `work-orders/DCM-NOTIF-37.md` (agy/gemini-helium-medium, requirements,
  engineering, tests); for this WO: accepted and fixed: a list beside a plain code was swallowed, two test gaps.
- Tests: gate affected set green, 85 tests; acceptance T1 and T2 pass.
- Part B: errors: the handler lines are 25-64, not 31-75 (found by the Orchestrator)


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-AUTH-16-T1 | T | pass | 2026-12-31 22:21 | .claude/scratch/acceptance-DCM-AUTH-16 @c4e567c+69393f61; scope backend, 19 tests, batched x2; shared batch wall 9.22s; reported test time 6.67s; files/classes: tests.test_drf_audit.TestAuditFailureSafety 0.00s, tests.test_drf_audit.TestNotAuthenticated 6.51s, tests.test_drf_audit.TestPermissionDenied 0.03s, tests.test_drf_audit.TestThrottled 0.02s, tests.test_drf_audit.TestUnhandledException 0.01s, tests.test_exception_handler_fields 0.10s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-16-T2 | T | pass | 2026-12-31 22:21 | .claude/scratch/acceptance-DCM-AUTH-16 @c4e567c+69393f61; scope backend, 13 tests, batched x2; shared batch wall 9.22s; reported test time 6.67s; files/classes: tests.test_drf_audit.TestAuditFailureSafety 0.00s, tests.test_drf_audit.TestNotAuthenticated 6.51s, tests.test_drf_audit.TestPermissionDenied 0.03s, tests.test_drf_audit.TestThrottled 0.02s, tests.test_drf_audit.TestUnhandledException 0.01s, tests.test_exception_handler_fields 0.10s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->