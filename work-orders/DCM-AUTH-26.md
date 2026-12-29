# DCM-AUTH-26 — Security mails in the look and words of the account mails

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a person who receives a mail about a change of their account recognises the app and understands what happened and what to do. Today these mails come as plain library text with the subject prefix "[example.com]", because the site record of nearly every app still holds Django's default.
- Expected outcome:
  - The twelve notices (password changed, set, reset; e-mail address changed, removed; Google/Microsoft connected, disconnected; authenticator app switched on, switched off; passkey added, removed; new recovery codes) go out in the coloured layout of the account mails (head with colour, logo and app name) with a plain-text part that says the same.
  - Subject, head and text name the app as the other account mails do. No subject prefix in brackets.
  - Own short texts in German (du, Swiss spelling), French (tu) and English, in the language of the account. An account in another language gets what the other account mails give it.
  - Each mail says what changed, when (date and time in the time zone of the app) and what to do if it was not the person. The provider is named by its name (Google, Microsoft). A changed address shows the old and the new one, a removed address shows the removed one. No IP address, no browser string, no link.
  - No mail sent through the core's account adapter and no name shown by a passkey or an authenticator app says "example.com" any more: they use the app name, also where the library keeps its own text.
- Operator decisions 2026-12-29: own texts and the new coloured design as for sign-up and the other account mails. Shown to the operator as samples: Google disconnected, password changed, address changed.
- Approved German wording of the samples: "Google wurde getrennt" / "Hallo. Dein Konto bei {app} ist nicht mehr mit Google verbunden."; "Dein Passwort wurde geändert" / "Hallo. Das Passwort deines Kontos bei {app} wurde geändert."; "Deine E-Mail-Adresse wurde geändert" / "Hallo. Dein Konto bei {app} hat eine neue E-Mail-Adresse." with "Bisher", "Neu", "Wann". Advice: "Warst du das nicht? Setze auf der Anmeldeseite sofort ein neues Passwort und melde dich beim Support von {app}."; for a changed address only "Warst du das nicht? Melde dich sofort beim Support von {app}." The other notices follow this pattern.
- Existing capabilities: the texts, languages and layout of the account mails, the app name, colour and logo settings all exist in the core; the layout can show rows of label and value.

## Scope + non-goals
- In scope: the twelve notices, the app name in every other library mail of the adapter, the name for passkeys and authenticator apps, changelog, minor version.
- Non-goals: which events send a notice and to which address (a changed address still goes to the old one); the opt-out `ACCOUNT_EMAIL_NOTIFICATIONS`; the sender address; own texts for the remaining library mails; changing site records; any change in an app or in ui-core-micha; renaming entries already saved in a passkey store or an authenticator app; the open findings 82d59f71 and cf7e87de in the same file.
- Replaces / removes: the library's texts for the twelve notices.
- Deliberately keeps: a failing notice never stops the change itself, and its log line holds no address; the confirmation code mail; overrides of the adapter in cockpit and Cinevia keep working.
- Carried: none

## Tier · precondition / gate
- Tier: 2. Effort: 3/10.
- Precondition: none.

## Risks
- A notice of the library that the core does not know (a later library version) must still go out, with the library's text and the app name, not disappear.
- A drawing error in the HTML part must leave the text mail, as for the other account mails.
- The name of a passkey is only a label. The domain it is bound to must not change, otherwise saved passkeys stop working.
- Addresses and names of providers reach the HTML part and must be escaped.

## Required evidence
New `tests/test_security_mail_texts.py`, with a site record named `example.com` and an app name set:
- for each of the twelve notices in de, fr and en: subject, text and HTML name the app, none contains `example.com`, the IP address, the browser string or a link; the HTML carries the colour of the app; German and French use the informal address;
- provider name, old, new and removed address and the local time appear where stated; an address with special characters is escaped in the HTML part;
- the language is that of the account, not that of the request;
- an unknown notice goes out with the library's text and the app name;
- if the layout fails, the text mail goes out;
- the passkey name and the issuer of an authenticator app are the app name, the domain of the passkey is unchanged.
Existing `tests/test_security_notifications.py`: the subjects it expects change to the new ones; who gets a mail, when, the opt-out and the failure case stay as they are. Existing, unchanged: `tests/test_account_mails.py`, `tests/test_reauthentication_required.py`, `tests/test_social_signup.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/auth/adapters.py:74` `CoreAccountAdapter` (`send_notification_mail`, `send_mail`), `:137` `CoreMFAAdapter`; the library builds the prefix in `format_email_subject`, the site in `send_mail`, the names in `_get_site_name`.
- `src/django_core_micha/emails/email_texts.py`: `ACCOUNT_TEXTS`, `ACCOUNT_FOOTER`, `get_project_name`, `get_preferred_language`.
- `src/django_core_micha/emails/account_mail_html.py`: `render_account_mail_html`; `src/django_core_micha/notifications/email_layout.py` `render_email` takes rows through `presentation`, `mail_parts.py` `MailParts`.
- Notices of the library (django-allauth 65.23.3): `account/email/` `password_changed`, `password_set`, `password_reset`, `email_changed` (`from_email`, `to_email`), `email_deleted` (`deleted_email`); `socialaccount/email/` `account_connected`, `account_disconnected` (`provider`); `mfa/email/` `totp_activated`, `totp_deactivated`, `webauthn_added`, `webauthn_removed`, `recovery_codes_generated`.
- `src/django_core_micha/invitations/views.py:231`: the core's own call for a first or reset password.
- App overrides of the adapter: `cockpit/backend/users/adapters.py` (`set_password`), `Cinevia/backend/users/adapters.py` (`send_password_reset_mail`) and its `templates/account/email/base_message.txt`.
- `docs/design/notifications-platform.md:571`, `CHANGELOG.md`, `pyproject.toml` (5.16.0 today).
- Tests: `tests/test_security_notifications.py` triggers the notices, `tests/test_account_mails.py` checks both parts and the form of address.
- Environment: PostgreSQL in the tests; `.venv-test/Scripts` first in PATH.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch through `run-worker.py --wo DCM-AUTH-26 --repo django-core-micha` per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 2 with new logic: lenses `requirements`, `engineering`, `tests`. Name to them: the unknown notice, the unchanged domain of the passkey, and the French and German wording.

## Verification

The tests of Part A, no whole suite locally; the publish run is the full suite. Acceptance: `work-orders/DCM-AUTH-26.acceptance.json`. Send the Expertenchat a picture of the finished German mails for the operator.

## Register + commit

Minor release; confirm it on PyPI. The changelog says that every app's security mails change with this version and that `PROJECT_NAME`, `NOTIFICATION_EMAIL_ACCENT` and `NOTIFICATION_EMAIL_LOGO_URL` decide how they look.

## Gate record

Gate #1 approved by the operator 2026-12-29 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the order as committed in 49ed072).

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-AUTH-26-T1 | T | pass | 2026-12-29 10:08 | .claude/scratch/acceptance-DCM-AUTH-26 @3aba9ef+a1c5309c; scope backend, 81 tests, batched x2; shared batch wall 12.56s; reported test time 9.75s; files/classes: tests.test_account_mails 0.19s, tests.test_reauthentication_required 1.47s, tests.test_security_mail_texts 0.22s, tests.test_security_notifications 6.39s, tests.test_social_signup 1.48s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-26-T2 | T | pass | 2026-12-29 10:08 | .claude/scratch/acceptance-DCM-AUTH-26 @3aba9ef+a1c5309c; scope backend, 119 tests, batched x2; shared batch wall 12.56s; reported test time 9.75s; files/classes: tests.test_account_mails 0.19s, tests.test_reauthentication_required 1.47s, tests.test_security_mail_texts 0.22s, tests.test_security_notifications 6.39s, tests.test_social_signup 1.48s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 2
- Tests: gate backend: affected set GREEN listed 311 green 311 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-AUTH-26/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-AUTH-26.md, acceptance block)
- Review: agy/gemini-helium-medium · lenses: requirements, engineering, tests · 9 raised · 4 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-AUTH-26-r1/collected.json, .claude/scratch/review-DCM-AUTH-26-r1-patch-delta/collected.json)
- Findings not accepted: e1424a2b (no caller passes `current_site` to `send_mail`, and the library itself lets the context win); 8557aa36 (`USE_TZ` is on in the core and in every app, the stamp is the library's aware `timezone.now()`); 04bd7c6a (the library always passes the stamp); 8d8f4d5c (the library templates only print `current_site.domain` as text, never in an address); 00ac6722 (`site.name` is set to the app name one line above, so the domain is replaced)
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: implementation and fixes claude/sonnet (L2, codex on quota hold); review agy/gemini-helium-medium
- Part B: accurate
- Lessons learned: in Git Bash the `.venv-test/Scripts` prefix for `tests.py` and `acceptance.py` must be written `/c/...`; a `C:/...` form splits PATH and ends in `[WinError 2]`.
<!-- closeout:end -->

Built: texts in `emails/security_notice_texts.py`, mail in `emails/security_mail.py`, adapters in `auth/adapters.py`.
Subjects are `<heading> – <app>`, because Part A wants the subject to name the app and the heading alone does not.
Other library mails keep the library text, with the app name in the `[...]` prefix, the site name and the domain.