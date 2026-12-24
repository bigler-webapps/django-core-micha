# DCM-AUTH-18 — Open an account with Google where registration is open, and say why a sign-in with Google or Microsoft fails

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: where an app lets anybody register, a person can open the account with Google instead of a mail and a password. And a sign-in with Google or Microsoft that does not work says why. Today both only sign in to an account that exists, and every failure returns the same general message.
- Expected outcome, with a minor version and without a migration:
  - **Opening with Google.** Condition: the app's registration rules allow open registration (`allow_self_signup_open`), Google confirms the address, and there is no account with it. Nothing is stored about the person until they confirm on a page of the app that they want an account with this address. After that the account exists with a confirmed address and first and last name from Google if given, is connected to Google, and the person is signed in. Everything that follows a registration holds as well: hooks of the app, new-person mark, language (DCM-AUTH-17), terms, second-factor rule, audit record, limits on the number of registrations.
  - **The address is the one Google confirmed.** An address sent with the confirmation is not used. The registration rules and the existence of an account are checked again at that moment.
  - **Reasons.** The return address carries `error=<code>`: `signup_available` (account can be opened now), `no_account` (Google confirms the address, no account, registration not open), `invitation_pending` (account was invited and never used: the link in the invitation leads in), `not_connected` (everything where the provider does not confirm the address, and an account whose own address is not confirmed). All other failures stay as today.
  - **Microsoft opens no account.** It does not confirm the address. An account is connected to Microsoft while signed in, as today.
  - **An account without a password** is a full account: the person can set a password through «Passwort vergessen» and, signed in, without entering a former one. The data of one's own account say whether it has a password.
  - **Connections of one's own account** can be listed and removed, with a refusal when no other way to sign in would be left.
- Existing capabilities: django-allauth keeps a started registration in the session and offers its confirmation, the list of connections and their removal (headless API, already mounted); the pending-registration flow of the core with its rules, hooks and limits; `provider_vouched_email`.

## Scope + non-goals
- In scope: the social adapter, the reasons in the return address, confirming the registration, the flag about the password, setting a first password, tests, `docs/design/registration-extension.md`, `CHANGELOG.md`, version bump.
- Decided by the operator: opening an account with a provider is wanted where registration is open. Google and Microsoft were asked for; Microsoft is left out because it does not confirm addresses.
- Explicit non-goals / do-not-touch: registration with access code, QR code, registration link or allowed address, which stay with the mail; signing in and connecting accounts that exist, including the rule that only a confirmed address of the provider meets a confirmed address of the account (S7); the general allauth registration, which stays closed (S13); other providers; the screens (UCM-AUTH-20); changing an app's registration rules.
- Known and accepted: a person who removes the connection to Google and later signs in with Google at the same confirmed address is connected again.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (decides who gets an account and how somebody is signed in). Security review.
- Effort: 6/10.
- Precondition: DCM-AUTH-17 landed.
- Follow-up: UCM-AUTH-20 uses the codes, the confirmation and the flag about the password.

## Risks
- **Taking over an account.** No path of this order may connect a provider account to an existing account that is not connected today: an unconfirmed address, an invited account, an account created between start and confirmation, an address differing in upper and lower case.
- **Finding out who has an account.** With Microsoft anybody can state any address. The answer is therefore the same with and without an account. Reasons that tell about an account appear only for an address Google confirmed for this person.
- **A registration nobody wanted.** Without the confirmation of the person nothing is created, also when the return is loaded twice, the session is old, or the confirmation comes from another page (CSRF).
- **Rules switched off meanwhile.** Closing the registration in the app also stops started ones.
- **Older screens.** With an older ui-core-micha a person sees the general message as today, since any `error` shows it. No new state may lead to a blank or silent page there.
- **Apps with extra fields** at registration (`get_registration_request_serializer`) cannot collect them here. For an app that extends it, opening with Google is off and the code is `no_account`. No app does so today.

## Required evidence
- T1 `tests/test_social_signup.py`: opening with a confirmed Google address (account, address, name, connection, signed in, language, hooks); nothing stored before the confirmation; another address in the confirmation; registration closed at the start and closed in between; an account that appears in between; an unconfirmed Google address; Microsoft with and without an account gives the same answer; an invited account; an account with an unconfirmed address; an app with its own registration serializer; the limit on registrations; the four codes and an unchanged general failure.
- T2 `tests/test_account_without_password.py`: «Passwort vergessen», a first password while signed in, a former password still required where one exists, the flag in one's own data and nowhere else, removing the only way to sign in is refused.
- T3 `tests/test_social_auto_connect.py`, `tests/test_authn_audit.py`, `tests/test_registration_throttles.py` and `src/django_core_micha/terms/tests/test_terms.py` stay green without changes to their assertions.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths relative to `src/django_core_micha/`.
- Who may in: `auth/adapters.py:16` (`InvitationOnlySocialAdapter.is_open_for_signup`), `:55` (general registration stays closed), `auth/social.py` (`provider_vouched_email`), `auth/signals.py:279` (`force_auto_connect_on_email_match`), `:264` (`prevent_password_wipe`).
- Settings: `settings/settings_base.py:457-463` (`SOCIALACCOUNT_*`, `AUTO_SIGNUP` True), `:466` (providers), `:508` (headless return addresses), `:433` (limits, `signup` per address).
- What a registration does: `auth/views.py:611-795` (`register_confirm`: rules checked again, transaction, confirmed `EmailAddress`, profile mark, `apply_registration_context`), `:292` (serializer an app may extend); throttles `:322`; rules `auth/policy.py:303` (`get_policy_state`).
- Overrides of `apply_registration_context` in the apps: jg-ferien, maana, hram, each called with a dictionary that may be empty.
- Library (read only): `allauth/headless/socialaccount/views.py` (`ProviderSignupView` with the started registration of the session, `ManageProvidersView`), `allauth/socialaccount/internal/flows/signup.py`, `flows/connect.py` (`validate_disconnect`), `socialaccount/adapter.py` (`is_email_verified`: Microsoft is unconfirmed unless configured).
- Password: `invitations/mixins.py:213` (`reset_request`), `invitations/views.py:210` (`had_password`); changing it goes through allauth headless `account/password/change`.
- One's own data: `auth/views.py:375` (`current`), serializer in `auth/serializers.py`; other people's data come from the same serializer.
- Audit: `auth/signals.py:217-260`, `auth/_audit_helpers.py`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. No frontend. The security lens gets the risks of Part A and the named library files as context.

## Verification

Affected set incl. the permission and throttle tests of the account endpoints; shared core, so `--full dependency` where the test scope asks for it. Acceptance protocol `work-orders/DCM-AUTH-18.acceptance.json`. No sign-in at a real provider is needed: the answers of Google and Microsoft are built with the objects of the library.

## Register + commit

Row DCM-AUTH-18. The push to `main` publishes the next minor version (normal flow). Confirm the release on PyPI. The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Set aside with UCM-AUTH-20, which holds its screens; operator 2026-12-22 (message in the Expertenchat: "Wir lassen für den Moment AUTH-20 weg").

Gate #1 approved by the operator 2026-12-24 (message in the Expertenchat: "Ja, freigeben", for DCM-AUTH-18 and UCM-AUTH-20 together).

## Completion
