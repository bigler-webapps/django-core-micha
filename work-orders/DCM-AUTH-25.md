# DCM-AUTH-25 — One rule for who sees and decides recovery requests

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: whoever sees the support tab can read the requests of locked-out people and decide them.
- Expected outcome: one rule answers three questions: the flag `can_view_support`, reading requests (`list`, `retrieve`) and
  deciding them (`approve`, `reject`). Allowed are support agents (`profile.is_support_agent`), people who may manage support agents
  (`SUPPORT_ASSIGN_ROLE_LEVEL`, default 3), and superusers. Everybody else gets `403` and the flag is false.
- The security requirement for administrators stays as it is today on these routes: an administrator whose session does not reach
  the level the policy asks for gets `403`; the flag is then false too, also when that administrator is a support agent.
- Nobody decides the own request, superusers included: `403` with `{"code": "Auth.OWN_RECOVERY_REQUEST", "detail": "..."}`; the detail
  says that another person has to decide. Seeing the own request in the list stays possible.
- Operator decision 2026-12-27: administrators and support agents may both see and decide.
- Existing capabilities: both permission classes and the flag exist in the core; ucm shows tab and actions by `can_view_support`.

## Scope + non-goals
- In scope: the shared rule and its use in the flag and on the four routes; changelog; patch version.
- Unchanged: who may appoint support agents or assign a support contact; `recovery-login`; the fields of a request (the token stays
  out of every answer); the recovery link goes only to the mailbox of the locked-out person, who still needs the password.
- The importable names `IsSupportAgent` and `IsAssignedSupportOrAdmin` stay available.
- Non-goals: deciding a request that is no longer pending (DCM-SEC-16); a rule about whose request a support agent may decide; any
  change in ui-core-micha or in an app. `jg-ferien` and `spesix` compute their own flags and show the tab to superusers only; that stays.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (an authorization decision). Effort: 2/10.
- Precondition: none.

## Risks
- New power: a support agent without an administrator role can approve requests, including those of administrators, and is not bound
  to the second factor of the administrator policy. Accepted with the operator decision; the mailbox and the password remain needed.
- Without the rule for the own request a support agent who lost the second factor could approve the own request and get around it with
  password and mailbox alone.
- New sight: an administrator reads address and message of the requests without being a support agent.
- A call without a request context must stay refused, as `IsSupportAgent` does today.

## Required evidence
New `tests/test_support_request_permissions.py`, through the real routes for `list`, `retrieve`, `approve` and `reject`:
- allowed: support agent with a low role, administrator who is no support agent, superuser; the decision changes the status;
- refused with `403`, request unchanged: a signed-in person who is neither, a person below the level; an anonymous caller is refused too (`401` or `403`);
- refused: an administrator, with and without being a support agent, whose session does not satisfy the policy;
- own request: `approve` and `reject` refused with the code for a support agent, an administrator and a superuser, request unchanged;
- for each of these people the flag `can_view_support` equals the answer of the list;
- no answer contains the token.
Existing, unchanged: `tests/test_auth_policy_threshold.py`, `tests/test_auth_perf.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/auth/permissions.py:105` `can_manage_support_agents` (level plus policy), `:36` `_admin_policy_satisfied` (memo per request; true when the request is missing).
- `src/django_core_micha/auth/permissions.py:156` `IsAssignedSupportOrAdmin` and `:167` `IsSupportAgent`: the two rules that differ today.
- `src/django_core_micha/auth/serializers.py:285` `get_ui_permissions`, flag at `:319`: checks the support agent without the policy.
- `src/django_core_micha/auth/views.py:967` `RecoveryRequestViewSet`, `get_permissions` at `:992`; `approve` and `reject` also call the object check.
- `src/django_core_micha/auth/views.py:456` `destroy`: the answer format of an existing refusal for the own account.
- `src/django_core_micha/api_urls.py:28`: the route `recovery-requests`.
- `src/django_core_micha/auth/access.py:100`: the level, with `SUPPORT_ASSIGN_ROLE_LEVEL`.
- `CHANGELOG.md`, `pyproject.toml` (version 5.15.1 today).
- Tests: the test settings use the plain Django user without a profile model; `tests/test_self_edit_delete_restriction.py` shows roles and security levels in settings, `tests/test_account_self_deletion.py` creates recovery requests.
- Environment: tests need `.venv-test/Scripts` first in PATH.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch through `run-worker.py --wo DCM-AUTH-25 --repo django-core-micha` per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 3: lenses `requirements`, `engineering`, `tests`, `sec_review`. Name to the security lens: anybody beyond the three groups who
gains access, the second-factor requirement of administrators, and a call without a request.

## Verification

The tests of Part A, no whole suite locally; the publish run is the full suite. Acceptance: `work-orders/DCM-AUTH-25.acceptance.json`.

## Register + commit

Patch release; confirm it on PyPI. Report that apps receive it with their next pin bump.

## Gate record

Gate #1 approved by the operator 2026-12-27 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the question whether to approve and start DCM-AUTH-25 and have it published as a patch version; the refusal of the own request and the power of support agents over requests of administrators were named in that message; it covers Part A as of 448c4c9).

## Completion
