# DCM-AUTH-17 — An account takes the language in which somebody registers

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: somebody who registers on a German page gets German mails and a German app. Today every new account carries "en", the default of the core's profile model, whatever the page or the app says. In apps that save the choice of the language the screen even switches to English after the first sign-in.
- Expected outcome, with a minor version and without a migration in the apps:
  - **Registration.** The language of the page is taken when somebody asks for the registration mail. The mail is in this language, and the account created by its link has it, also when the link is opened in another browser. This holds for every way of registering: open, access code, allowed address, QR code and registration link.
  - **Invitation.** The mail to a new person is in the language of the app (`LANGUAGE_CODE`) instead of English. When the person accepts and sets the first password, the account takes the language of that page.
  - **No usable language** in the request, or one the core does not know: the language of the app.
  - **Existing accounts keep theirs.** Neither a repeated invitation nor a new password nor signing in changes the language of an account that has been used.
  - An app whose users have no profile, or a profile without a language, works as today.
- Existing capabilities: ui-core-micha sends the language of the screen with every request (`Accept-Language`); the mails exist in German, English and French; `get_preferred_language` and `get_pending_registration_language` choose the texts.

## Scope + non-goals
- In scope: the registration request and its signed link, confirming a registration, inviting, accepting an invitation, the language of the two mails, tests, `CHANGELOG.md`, version bump.
- Explicit non-goals / do-not-touch: the default in `AbstractUserProfile` (changing it would force a migration on every app); the language of notifications (`notifications/dispatch.py` keeps its order); switching existing accounts (each app decides, JG-I18N-10 does it for the JG); who may register or invite, lifetimes and contents of links beyond the language; new languages.
- Carried: none

## Tier · precondition / gate
- Tier: 2 (behaviour behind a minor release; no decision about access changes).
- Effort: 4/10.
- Precondition: none. DCM-AUTH-18 follows and uses the same rule.

## Risks
- **Links already sent.** A registration link signed by the previous version carries no language and must still work for its 24 hours; the account then gets the language of the app.
- **The language comes from the request**, so it is untrusted: only a known language is stored or used.
- **An app with its own default** in its profile model (Spesix, the JG) must not end up with a language that neither the page nor the app chose.
- **Order of creation.** Apps create the profile in their own signal when the user is saved. The language has to arrive in an app that does so and in one that does not.

## Required evidence
- T1 `tests/test_account_language.py`: registration in French gives a French mail and a French account, also when it is confirmed by a request in another language; open, access-code and QR registration; a link without a language; an unknown language; an invitation in an app with `LANGUAGE_CODE` "de" and in one with "en"; accepting it on a French page; a repeated invitation of a used account; a user without a profile.
- T2 `tests/test_account_mails.py`, `tests/test_registration_extension.py`, `tests/test_registration_context_serializer.py` and `tests/test_invite_link_lifetime.py` stay green; expectations about "en" as the language of a new account may change.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths relative to `src/django_core_micha/`.
- Default: `auth/models.py:26` (`AbstractUserProfile.language`, "en"; abstract, so the column and its default live in each app's migrations).
- Registration: `auth/views.py:473` (`register_request`), `:571` (signed link), `:582` (mail), `:599` (`register_confirm`), `:734-752` (user, address, profile, hooks); `auth/policy.py:551` (`create_pending_registration_token`, optional fields are added at the end) and `decode_pending_registration_token`.
- Older creation path: `auth/views.py:265` (`_upsert_user_for_registration`).
- Invitation: `invitations/mixins.py:77` (`_mark_invited_profile`), `:114` (`invite`); accepting in `invitations/views.py:173` (`post`, shared with the new password; `had_password` tells them apart).
- Mails: `invitations/emails.py` (`send_pending_registration_email`, `send_invite_or_reset_email`), `emails/email_texts.py:20`, `:39` (already accepts a language), `SUPPORTED_LANGUAGES` there; callers: `auth/views.py:582` (registration), `invitations/mixins.py:37` (reset), `:156` (invitation).
- Sender of the language: `ui-core-micha/src/auth/apiClient.jsx:13` (`Accept-Language`); no app installs Django's `LocaleMiddleware`.
- Documentation: `docs/design/registration-extension.md`, `CHANGELOG.md`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 2 with new logic: requirements, engineering, tests. No frontend, no security review.

## Verification

Affected set; shared core, so `--full dependency` where the test scope asks for it. Acceptance protocol `work-orders/DCM-AUTH-17.acceptance.json`.

## Register + commit

Row DCM-AUTH-17. The push to `main` publishes the next minor version (normal flow). Confirm the release on PyPI. The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Gate #1 approved by the operator 2026-12-22 (handover table in the coordinating session local_06532bbc-1b03-477d-b91a-1787f8fdbf74, "Kannst du diese koordinieren?", this order listed as "hier, sofort"); implemented on this computer, in parallel with UCM-AUTH-21.

## Completion
