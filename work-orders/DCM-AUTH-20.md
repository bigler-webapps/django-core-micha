# DCM-AUTH-20 — Confirm again before the address, a first password or a connection is changed

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: somebody at a signed-in device that was left open cannot take over the account.
- Expected outcome:
  - These changes need a confirmation that is at most five minutes old: adding, removing and choosing an e-mail address, setting a first password, connecting and disconnecting Google or Microsoft. Without it nothing changes and the answer is the `401` of allauth with the ways this account can confirm (`data.flows`). A fresh sign-in is not a confirmation.
  - One confirmation counts for all of them and for passkeys and two-step settings, which need it today already.
  - Ways to confirm: the password; a code by mail to a confirmed address of the account; a passkey, the authenticator app or a recovery code. An account with none of them gets the `401` with an empty list.
  - The code by mail has six digits, is valid for 10 minutes and takes five wrong tries. At most five codes per hour go to an address. The mail is written and looks like the other account mails of the core, in de, en and fr, names the app, and says what to do if the person did not ask for the code.
  - New route `GET /api/users/reauthentication/` for the signed-in person: `204` with a confirmation that still counts, otherwise the same `401` as above. It changes nothing and does not extend a confirmation. The page asks it before it leaves for Google or Microsoft, because allauth itself checks only on the way back.
- Operator decisions: confirming again before these changes (2026-12-25); accounts without a password confirm with a code by mail, a passkey or the authenticator app also counts (2026-12-28).
- Existing capabilities: allauth has the check, all ways to confirm and their routes; the core switches the check on for passkeys and two-step settings only. Mails of the account, six-digit codes and their limits exist for deleting an account.

## Scope + non-goals
- In scope: the check for all apps through the shared settings, code and mail, the route, documentation, changelog, minor version.
- Unchanged: deleting the own account with its own stricter confirmation; changing an existing password (asks for it already); links for invitation, password reset and recovery; signing in, also a first sign-in with Google that opens or connects an account; what administrators may do with other accounts.
- Guard only, no change: the own address cannot be changed through `users/<id>/` or `users/current/`, also not by an administrator or superuser.
- Non-goals: signing in with a code by mail (stays off); telling the old address about a change beyond today's notices; any change in ui-core-micha (UCM-AUTH-30) or in an app; 82d59f71 and cf7e87de.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (an authentication decision for every app). Effort: 5/10.
- Precondition: UCM-AUTH-30 is published. The changelog names that version as the lowest one for this release: with an older ucm an account without a password can no longer set one, and connecting Google or Microsoft fails.

## Risks
- **Locked out of a change:** an account without a password, a confirmed address and a second step cannot confirm. It keeps its sign-in; support helps.
- **An address that is not confirmed** must never receive the code, also when it was added just before. Removing or unconfirming the address ends the code.
- **Guessing:** an open session lasts up to 14 days. The limits for codes and wrong tries must hold per account over that time and also for asking again through every route that sends a code.
- **The code in the session:** allauth keeps it readable in the session. Say in the documentation that apps with sessions in signed cookies must not use this way; no app does today.
- **Limits are off in local environments** through the shared settings; tests must switch them on.
- **The mailbox open on the same device** defeats the code, as it defeats the password today (reset by mail). Accepted.

## Required evidence
New `tests/test_reauthentication_required.py`, through the real routes:
- each of the changes in the first point, without a confirmation, after a fresh sign-in, and with one older than five minutes: `401` with the ways of this account, nothing changed; with a recent one: done;
- connecting a provider: without a confirmation the way back connects nothing;
- each way to confirm opens the change: password, code, authenticator app, recovery code, passkey;
- the code: six digits, only to a confirmed address of the own account, not after 10 minutes, not after five wrong tries, not in another session, once; more than five per hour are refused, also through sending again;
- the mail in de, en and fr with text and HTML, name of the app, code, no link;
- the new route: `204`, `401` with ways, `401` with an empty list, an anonymous caller refused, a confirmation is not extended;
- the own address does not change through `users/<id>/` and `users/current/`, for a member, an administrator and a superuser;
- first password through an invitation or reset link works without a confirmation; so does a first sign-in with Google.
Existing, adapted only where they change an address or connection without confirming: `tests/test_account_without_password.py`, `tests/test_account_deletion_mail_code.py`, `tests/test_social_signup.py`, `tests/test_security_notifications.py`. Existing, unchanged: `tests/test_account_deletion_confirmation.py`, `tests/test_account_self_deletion.py`, `tests/test_account_rate_limits.py`, `tests/test_account_mails.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/settings/settings_base.py:405-480`: allauth settings and `ACCOUNT_RATE_LIMITS_DEFAULTS`. allauth settings that matter: `ACCOUNT_REAUTHENTICATION_REQUIRED` (off by default; the social account app follows it), `ACCOUNT_REAUTHENTICATION_TIMEOUT` (300 s), `ACCOUNT_LOGIN_BY_CODE_FORMAT`, `_TIMEOUT` (3 minutes), `_MAX_ATTEMPTS` (3), rate limit `request_login_code` (per address, default `3/m/key`).
- allauth 65.23.3 in `.venv-test/Lib/site-packages/allauth/account/internal/flows/`: `reauthentication.py` (what counts), `reauthenticate_by_code.py`, `_authenticate_by_code.py` (mail `account/email/login_code` with `reauthentication` in its context), `manage_email.py`; `allauth/socialaccount/internal/flows/connect.py`.
- Routes of allauth: `/api/auth/browser/v1/auth/reauthenticate`, `.../reauthenticate/code/request`, `/confirm`, `/resend`; the classic pages under `/api/accounts/` use the same checks.
- `src/django_core_micha/auth/adapters.py:73` `CoreAccountAdapter`: sends the mails of allauth.
- `src/django_core_micha/emails/email_texts.py:233` `ACCOUNT_TEXTS` (kind `deletion_code` as an example), `emails/account_mail_html.py`, `invitations/emails.py:79`.
- `src/django_core_micha/auth/account_deletion_mail_code.py`, `account_deletion_confirmation.py`: the separate rule for deleting; stays as it is.
- `src/django_core_micha/auth/views.py` (`BaseUserViewSet`), `auth/account_deletion_views.py:118`: routes under `users/`.
- `src/django_core_micha/auth/serializers.py:197`: the address is read-only.
- Documentation: `docs/design/account-deletion.md` describes the confirmation for deleting; `README.md`, `CHANGELOG.md`, `pyproject.toml`.
- Tests: `tests/settings.py` does not take the shared settings over by itself.
- Environment: PostgreSQL in the tests; `.venv-test/Scripts` first in PATH.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch through `run-worker.py --wo DCM-AUTH-20 --repo django-core-micha` per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 3: lenses `requirements`, `engineering`, `tests`, `sec_review`. Name to the security lens: every way to change an address, a password or a connection that does not pass the check, the limits of the code over 14 days, and who can receive the code.

## Verification

The tests of Part A, no whole suite locally; the publish run is the full suite. Acceptance: `work-orders/DCM-AUTH-20.acceptance.json`.

## Register + commit

Minor release; confirm it on PyPI. Report the version together with the lowest ucm version: apps raise both pins in one commit.

## Gate record

Gate #1 approved by the operator 2026-12-28 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the question about the drawing and the three orders DCM-SEC-16, UCM-AUTH-30, DCM-AUTH-20; text as of django-core-micha fe21525).

## Completion
