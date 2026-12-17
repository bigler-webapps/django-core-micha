# DCM-SEC-14 — Passkey removal, register-confirm, WS inventory and activity ping hardened (S278, S300, S298, S285)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: close the open dcm auth findings that do not need a product decision.
- Expected outcome:
  - **S278 (P3).** `PasskeyViewSet.destroy` removes a WebAuthn authenticator through allauth's own flow (`remove_authenticator`). That means:
    - recent re-authentication is required;
    - the `authenticator_removed` signal is sent;
    - recovery codes are cleaned up when the last factor goes.
    - The existing notification mail stays.
  - **S300 (Hardening).** `register_confirm` re-checks that the signup mode still allows the path and that the access code is still valid, not only when `access_code_single_use` is set.
  - **S298 (Hardening).** `assert_all_consumers_secure` reports a consumer that subclasses `BaseSecureConsumer` but overrides `connect` (or reorders the MRO) so that the security check is skipped.
  - **S285 (P4).** The activity ping is recorded only for scopes that an app registered through `ActivityPolicy`, and only when `can_record_activity` allows it for the user. Unregistered scopes are refused (fail closed).
- Existing capabilities:
  - allauth MFA flows;
  - `BaseSecureConsumer`;
  - `ActivityPolicy` and `record_ping`;
  - the signup-mode and access-code helpers used at signup.

## Background
- Findings S278, S300, S298 and S285 in `webapp-management/SECURITY_FINDINGS.md`, verified on `main` 78c98bb. The S278 mail is already sent, so the remaining defect is re-auth, the signal and recovery-code cleanup.
- S252 (the default of `access_code_single_use`) needs a product decision and is not in scope.

## Scope
1. S278: delegate destroy to allauth's removal flow; re-auth required.
2. S300: re-validate signup mode and access code in `register_confirm`.
3. S298: MRO and `connect` override detection in the inventory helper.
4. S285: `can_record_activity` in `ActivityPolicy`; refuse unregistered scopes.
5. Tests per item:
   - destroy without re-auth is refused;
   - the signal fires;
   - register-confirm after a mode switch is refused;
   - a bypassing consumer is reported;
   - a ping to an unregistered scope is refused, and a registered one passes.
6. A minor release with a changelog note on S285. Apps that record activity must register their scopes; list the consumers in the changelog.

## Non-goals / do-not-touch
- S252.
- The default of email verification.
- TOTP removal (separate allauth path).
- No new dependency.

## Tier · precondition / gate
- Tier 3: authentication and authorization decisions.
- Effort: 5/10.
- Before release, check which consumer apps call the activity ping and which scopes they use. A consumer without registration loses presence data until it registers.
- Gate #1 approved (Gate record).

## Risks
- **Presence silently stops in an app:** the changelog lists the consumers, and each pin bump registers its scopes.
- **Passkey removal breaks for users without a recent login:** the re-auth flow is allauth's standard one. Check the ucm UI handles the re-auth response.

## Required evidence
- Tests as in Scope item 5.
- The WS inventory tests of dcm stay green.
- Affected set: `auth`, `activity`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map
- S278: `src/django_core_micha/auth/views.py:875-879` (`PasskeyViewSet.destroy`, mail at `:878`); allauth `allauth.mfa.webauthn.internal.flows.remove_authenticator`.
- S300: `src/django_core_micha/auth/views.py:600-767` (`register_confirm`), access-code re-check only under `access_code_single_use` at `:713-714`; signup-mode checks at `:508`, `:516`.
- S298: `src/django_core_micha/auth/ws_permissions.py:145-171` (`assert_all_consumers_secure`, `issubclass` at `:163`).
- S285: `src/django_core_micha/activity/views.py:44-63` (`ActivityPingView.post`), `activity/services.py:50-100` (`record_ping`), the `ActivityPolicy` definition in `activity/`.
- Tests under `tests/` (auth, activity, ws inventory).
- Environment: tests through the Orchestrator's run. Do not open any `.env`.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`, through `run-worker.py --wo DCM-SEC-14 --repo django-core-micha`.

Launch evidence: unverified until dispatch.

## Review routing

Tier 3: `reviewer` (requirements, engineering, tests lenses) and `sec_reviewer`, on the corrected diff, once.

## Verification

Scoped tests through `tests.py --wo DCM-SEC-14 --select`, then `acceptance.py`. Before release, grep the consumer apps for the activity ping and record their scopes in Completion.

## Register + commit

Register through `wo.py` only. Commit on `main`. After the release, the Security chat sets the covered findings to `[p]`. They count as fixed in an app once that app's pin is bumped.

## Gate record


Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi, release of security wave 2: "Ich gebe sie frei, du koordinierst DCM"). DCM slot coordinated by the BCO Expertenchat after DCM-BILL-24.
- Operator decision 2026-12-17 in the Security chat: creating the WOs, "Ja, anlegen".
- Rules set by the Security chat without a further operator decision, named for Gate #1:
  - the activity ping fails closed for unregistered scopes;
  - S252 stays out until the operator decides it.

## Completion
