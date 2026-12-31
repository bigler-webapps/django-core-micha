# DCM-NOTIF-37 — A reminder mail can say when something takes place instead of when it is due

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: a duty in the reminder mail shows its date and time. It is not "due", it takes place then.
- Expected outcome:
  1. An app can say per message or reminder that its date is the time at which something takes place. The mail then shows only the date, with the time if there is one, for example "29. Dezember 2026 um 14:05 Uhr", without "Fällig am".
  2. Without this statement everything stays as today ("Fällig am ...", "Due on ...", "Échéance le ...").
  3. Both kinds can stand in one mail, and the HTML and the plain text say the same.
  4. It works for reminders and for messages in the collected mail, in German, English and French.
  5. An unknown value of the statement is treated as "due"; the mail is still sent.
- Existing capabilities: `write_moment` already writes the date in words in all three languages.

## Scope + non-goals
- In scope: the statement in the content of a reminder or message, the mail, tests, the notification documentation, `CHANGELOG.md`, version bump (with the package).
- Carried: none
- Non-goals: when a reminder is sent, the lists inside the apps, push messages, the use in jg-ferien (first user, own order).

## Tier · precondition / gate
- Tier: 2 (new option, default unchanged). Effort: 2/10.
- Package: DCM-AUTH-16, DCM-NOTIF-37 and DCM-DX-28 are one package: one session, one release. The Tier 1 entry DCM-DX-22 joins it.

## Risks
- The option gets lost on the way from the reminder to the mail, because the reminder content passes through several steps. T1 goes the whole way from a registered reminder to the finished mail.
- Rollback: the previous version; the statement is then ignored.

## Required evidence
- T1, extended files `src/django_core_micha/notifications/tests/test_email_items_layout.py` and `src/django_core_micha/notifications/tests/test_daily_mail.py`: with and without the statement, date only and date with time, three languages, HTML and text, both kinds in one mail, unknown value.
- T2: the existing tests of reminders and messages stay green (files in the protocol).

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Text of the date:** `src/django_core_micha/notifications/mail_parts.py:79-93` (`format_due_date`), `:96` (`write_moment`), `LABELS`.
- **From content to mail item:** `notifications/message_mail.py:43-64` (`item_from`), `notifications/todo/digest_mail.py:25-38` (`_message_items`) and `_reminder_item`.
- **From reminder to content:** `notifications/todo/engine.py:127-140` (`materialize_todo` keeps the content of the app), `notifications/todo/service.py`.
- **Constraint:** content is stored as JSON; no migration is needed.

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

Acceptance protocol `work-orders/DCM-NOTIF-37.acceptance.json`. No CI run of its own beyond the release run.

## Register + commit

Per `AGENTS.md` → Finalize. The completion report names the published version and the way to state it for jg-ferien.

## Gate record

Gate #1 approved by the operator 2026-12-31 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the three packages): package DCM-DX-28, DCM-NOTIF-37, DCM-AUTH-16 with DCM-DX-22, including its minor or patch release.

## Completion

