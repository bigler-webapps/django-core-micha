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


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-NOTIF-37-T1 | T | pass | 2026-12-31 22:21 | .claude/scratch/acceptance-DCM-NOTIF-37 @c4e567c+aec2d591; scope backend, 50 tests, batched x2; shared batch wall 13.77s; reported test time 11.19s; files/classes: src.django_core_micha.notifications.tests.test_daily_mail 1.37s, src.django_core_micha.notifications.tests.test_daily_mail_messages 0.49s, src.django_core_micha.notifications.tests.test_email_items_layout 7.73s, src.django_core_micha.notifications.tests.test_todo_digests 0.90s, src.django_core_micha.notifications.tests.test_todo_engine 0.10s, src.django_core_micha.notifications.tests.test_todo_service 0.61s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-37-T2 | T | pass | 2026-12-31 22:21 | .claude/scratch/acceptance-DCM-NOTIF-37 @c4e567c+aec2d591; scope backend, 40 tests, batched x2; shared batch wall 13.77s; reported test time 11.19s; files/classes: src.django_core_micha.notifications.tests.test_daily_mail 1.37s, src.django_core_micha.notifications.tests.test_daily_mail_messages 0.49s, src.django_core_micha.notifications.tests.test_email_items_layout 7.73s, src.django_core_micha.notifications.tests.test_todo_digests 0.90s, src.django_core_micha.notifications.tests.test_todo_engine 0.10s, src.django_core_micha.notifications.tests.test_todo_service 0.61s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 2
- Tests: gate backend: affected set GREEN listed 90 green 90 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-NOTIF-37/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-NOTIF-37.md, acceptance block)
- Review: agy/gemini-helium-medium · lenses: requirements, engineering, tests · 9 raised · 4 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-NOTIF-37-r1/collected.json)
- Findings not accepted: fdcac5e4 nit other; e22c4029 none-for-rejected already_handled; 0816612c none-for-rejected by_design; 0a0187bf nit other; 6ae03d73 nit other [fdcac5e4: DCM-DX-22 changes only a repository test command, nothing a consumer sees. e22c4029: the T2 files are named in the acceptance protocol and its result table is above. 0816612c: a dict of nothing but `params` with errors inside cannot be told from a sub-form called `params`, outcome 1 decides for the field. 0a0187bf: test helper only, a late write holds the same files. 6ae03d73: no caller passes a progress callback to the health check's executor.]
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium
- Part B: accurate
- Lessons learned: the review runner sends only the leading WO's Part A, so a package round needs the other outcomes quoted in Completion; `tests.py` needs a gate run with `--wo` per WO of the package.
<!-- closeout:end -->
### Package scope of review round 1
One round covers the whole package. Beside Part A above, these approved outcomes apply (quoted from the other Part A):

DCM-DX-28: (1) The migration files of the app are read once per process. Every later check reuses them. (2) Which
migrations the database has applied is read from the database in every check, so a migration that is missing in the
database is still reported, also when it goes missing while the process runs. (3) What counts as healthy, the answers,
the texts, the 3 second limit and the 10 second result cache stay as they are. (4) If the first reading takes longer than
the limit, this one check reports the timeout as today, and the reading is still used by the next check. (5) Parallel
checks do not read the files several times, and an error while reading is not kept. Non-goals: a longer time limit,
other checks, the start scripts, the monitoring.

DCM-AUTH-16: (1) A field error of the REST framework (a list of errors, or nested errors of a sub-form) under
`message`, `code`, `params` or `i18nKey` is reported with this name as `field` and with its own code and message, like
the error of any other field. (2) This also holds next to other fields and inside nested forms and lists; the path of
the field is complete. (3) A finished error object as the apps raise it today (`code`, `message`, `i18nKey` as plain
values, `params` as an object with any content) gives the same answer as today. (4) Answers for 401, 403 and 429 and
their audit entries do not change. Non-goals: removing the copy in an app, the shape of the answer, frontend code.

DCM-DX-22 (Tier 1): the disposal-proof test scope no longer depends on a one-off handles file; the proof stays opt-in.
Package: one release (minor or patch) with one `CHANGELOG.md` entry.

### Result
Release 5.19.0. Way to state it (for jg-ferien): content key `due_kind: "event"` next to `due`, in reminder content,
message content or an item of `content["email"]["items"]`. Push messages keep "Fällig am".
Author: claude/sonnet (implementation worker); Orchestrator fixes, DCM-DX-22, version and CHANGELOG: claude/sonnet.

### Self-check of the changes after the review
Within accepted findings, no second review (3 defects, no blocker): `_is_error_object` now treats any list or dict
outside `params` as field errors (8d03dbd3); tests compare `params` values and cover `params` alone and a plain code
beside a list (cf4c2b0f, 98c37b03, ce9f6212). Ran the three gates above after the fix, all green. No authorization or
audit path touched (401, 403 and 429 answers are built elsewhere in the file; `tests/test_drf_audit.py` green).

