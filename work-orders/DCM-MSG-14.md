# DCM-MSG-14 - The server side of one calm chat per occasion

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: jg-ferien gets one chat per event in place of three channels. For that the messaging part has gaps: a chat with more than 50 messages opens at its oldest 50, answers are missing in the course of a chat, the own vote is gone after a reload, and links in notifications lead to an address that no app has.
- Expected outcome: A chat opens at its end and can be read back from there; answers stand in order of time with what they answer; the own vote and reaction are known; somebody the app allows can write without belonging to the chat; an announcement can go out by mail as well. UCM-MSG-21 shows it, JG-UX-92 uses it.
- Existing capabilities: chats per scope with rights from the app, announcements, polls, reactions, files, receipts, live updates, putting away, the notifications with levels, choice per person and mail design. Everything here builds on them.

## Scope + non-goals
- In scope, binding criteria:
  - **F01** The end first: on request the messages come from the newest backwards in pages, each page in order of time. From any point the caller can go on to older and to newer ones, and it can ask for the surroundings of one message. No message is missing or comes twice, also when new ones arrive in between or several have the same time.
  - **F02** Answers in the course: on request the messages include answers. Each answer brings a short quote: who wrote the answered message, its kind and the beginning of its text; of a deleted one only that it is deleted. Any message of the same chat can be answered, an answer too. Answers from before appear at their time.
  - **F03** What is one's own: lists and single messages say which answers of a poll and which reactions are those of the person who asks. Live updates go to several people and never contain that.
  - **F04** What one may: a chat says whether this person may write, announce, start a poll and see who has read, whether they belong to it, how many people do, from where they have not read yet, and which announcement is the newest. Between two people it gives the name of the other, never an address. The client decides nothing about rights itself.
  - **F05** Access without belonging: the app can let a person read and write in a chat they do not belong to. They can answer, react, vote, announce and add files. They do not become a member by it, get no notification of any kind, have nothing unread and do not count among the readers; opening the chat stores nothing about them and gives no error. Without this permission everything is refused as today. Chats between two people can never be opened this way, whatever the app answers.
  - **F06** People of a chat: whoever reads a chat can get the names of its people, as far as the app allows; the app can narrow the list for a person. Who has read a message comes with names, only for those who may see it.
  - **F07** Announcement by mail: when an announcement is written the author chooses whether it goes out by mail too; the app says whether this is offered and what is chosen at first. With mail each other member gets it once, with title and text, under the level the app names, also if the chat is muted for them; a choice of the person against mails of this level counts. Nobody gets two mails for it. Without mail it arrives like any message. The message keeps what was chosen and to how many people it went. Before sending, the number can be asked for.
  - **F08** Links: the app says at which of its addresses a chat and a message are found. Bell, push and mail use it. An app that says nothing keeps the present address.
  - **F09** Put away: a chat can be put away and brought back; live updates say which of the two it was. The app can put away chats for all their people at once, without a notice. A new message brings a chat back for everybody but its author, as today. Unread numbers can be had without muted and put away chats.
  - **F10** Speed: the list of chats, its unread numbers and a page of messages need the same number of database calls however many chats and messages there are. More than 100 chats come in pages.
  - **F11** What exists stays: calls and answers of today keep their meaning; new behaviour comes on request or as additional fields. The frontend 5.8.0 and 5.10.0 works unchanged against this version.
- Deliberately keeps: encryption, files and their check, limits, moderation, the address for a single thread, the protection against a message sent twice.
- Explicit non-goals / do-not-touch:
  - No search in texts of messages, no change of who can decrypt, no new kind of chat, no word or rule of a certain app.
  - No message, chat or receipt is moved or rewritten.
  - Not adopted from the open findings: 4ceed9f9 and 27f689b7 (DCM-SEC-15), which concern files of deleted messages.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (who may read and write in a chat, and mails to people). Additive, at most new fields without a value; a minor release. Effort: 7/10.
- Precondition: none. UCM-MSG-21 and JG-UX-92 need it published.
- Rollback: older code runs on; it ignores the new fields.

## Risks
- Main risk: access without belonging (F05) opens more than meant. Each way into a chat, its files, polls, reactions, receipts and people asks the same rule, and a chat between two people is closed in the core itself.
- A mail that goes to somebody twice, to its author or to somebody who left the chat (F07). Sending twice with the same id sends one mail.
- Messages with the same time at the border of a page (F01).

## Required evidence
- T1 `src/django_core_micha/messaging/tests/test_history.py` (new): F01, F02, F03: 0, 1, 50, 51 and 500 messages, same times, new ones in between, both directions, surroundings, answers old and new, deleted, votes and reactions of two people, a live update.
- T2 `src/django_core_micha/messaging/tests/test_access_without_membership.py` (new): F04, F05, F06: every call of the messaging part for member, allowed, not allowed, left and foreign app; a chat between two people with an app that allows everything.
- T3 `src/django_core_micha/messaging/tests/test_announcement_mail.py` (new): F07, F08: with and without mail, muted, chosen against mails, both reasons for a mail at once, sent twice, left in the meantime, number before sending, title in the text, link with and without an answer of the app.
- T4 `src/django_core_micha/messaging/tests/test_chat_list.py` (new): F09, F10: put away and back, for all, unread numbers, number of database calls with 1 and 60 chats, 130 chats.
- T5 `test_services.py`, `test_views.py`, `test_serializers.py`, `test_notifications.py`, `test_policy.py`, `test_models.py`, `test_ws_inventory.py` in the same folder: F11, unchanged except for additions.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths are below `src/django_core_micha/messaging/`, read at `main` 406a3f1 (version 5.7.0).
- Pages of messages: `views.py:59-118` (`_message_page_response`, `_paginate_rows`: cursor on `created_at`, ascending, limit 50), `views.py:213` (`ConversationMessagesView`, only messages that answer nothing), `views.py:376` (`ThreadView`).
- Own votes: `views.py:34` (`_poll_response` has them, lists do not); `serializers.py:44, 69, 97` (reactions with a number only, poll, message).
- List of chats: `views.py:172` (membership needed, right asked per row, at most 100), `serializers.py:139-190` (`other_user_id` without a name), `services.py:333` (one count per chat).
- Rights: `policy.py:21-60` (what an app implements; `can_view_conversation`, `can_post`, `moderation_rights`, `resolve_recipients`), `services.py:25-47` (`_require_view`, `_require_participant`), used in `services.py:152, 218-317`.
- Answers: `services.py:152` (`send_message` accepts answers to first messages only), thread receipts `services.py:306`.
- Receipts: `services.py:343, 363`; names `serializers.py:55` (`_serialize_sender`: name or nothing).
- Live updates: `realtime.py:10`, `services.py:325, 438-462` (`conversation_archived` with its state).
- Notifications: `notifications.py:20-110` (`link` is `/messaging/conversations/<id>/`); level, channels and mail in `../notifications/api.py` and `../notifications/router.py`.
- Apps that answer the present rules (read only): `jg-ferien/backend/messaging/platform_policy.py`.
- Documentation: `docs/design/messaging-platform.md` is the contract for the frontend; `docs/design/privacy.md`, `CHANGELOG.md`; the entry in `webapp-management/SHARED_CAPABILITIES.md` follows with the landing.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`; two implementers (feature, tests), launches along messages and answers (F01 to F03), access and people (F04 to F06), then announcements, links and list (F07 to F10).

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. The security lens gets F03, F04, F05, F06 and F07 by name.

## Verification

Affected set; acceptance protocol `work-orders/DCM-MSG-14.acceptance.json`.

## Register + commit

Row DCM-MSG-14, short title "Chat: Verlauf, Zugang, Ankündigung". The push to `main` publishes the next minor version (normal flow).

## Gate record

Gate #1 approved by the operator 2026-12-24 (answer "Ja, freigeben" in the Expertenchat to the question naming DCM-MSG-14, UCM-MSG-21 and JG-UX-92).

## Completion


Delivered as 5.8.0 (additive), published: publish run 51610227284 on 7a9d9f9 succeeded and 5.8.0 is on PyPI (2026-12-24). Contract for the frontend: `docs/design/messaging-platform.md`.

Reviews beside the ledger. Round 1 ran the four lenses; the Google lenses cut the diff off near its end (test files). Two
native Claude reviewer passes, not counted in the ledger, closed that: a security pass over F03 to F07 (two defects, both
fixed: the single view of a chat showed content to a person without read access, and a guest became a member by opening a
keyed chat; F03 and F07 without finding) and a tests pass over the cut files (defects in the tests, fixed). One fix round,
then a second review of the fixes (engineering, sec_review) without a blocker.

Edits by the Orchestrator after the last review, each checked by the messaging tests: the announcement mail goes only to
those of the counted people who are still in the chat and have not switched its e-mail off (the fix worker had let a
person who left receive it, against the named risk); the chats handed to the app policy in the unread numbers and in
put-away-for-all are loaded with their scope; distinct times in tests; the flaky DCM-CI-4 test got distinct times
(additions only).

T5: existing view tests changed beyond additions where F03 asks for it (`reacted`, `voted_option_ids` in REST answers).
Reaction routes answer 405 for a wrong method (before, a server error).

Choice to confirm: a person's per-chat e-mail switch (`email_enabled` false) also excludes the announcement mail.
The Claude workers had no shell, so the hook canary did not run in them: hook coverage of the workers is unverified.

<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-MSG-14-T1 | T | pass | 2026-12-24 15:57 | .claude/scratch/acceptance-DCM-MSG-14 @6a2eab4+c4c15581; scope backend, 20 tests, batched x5; shared batch wall 27.00s; reported test time 24.12s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.80s, src.django_core_micha.messaging.tests.test_announcement_mail 3.03s, src.django_core_micha.messaging.tests.test_chat_list 1.97s, src.django_core_micha.messaging.tests.test_history 11.65s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_notifications 0.33s, src.django_core_micha.messaging.tests.test_policy 0.00s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.00s, src.django_core_micha.messaging.tests.test_views 1.06s, src.django_core_micha.messaging.tests.test_ws_inventory 0.08s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup | earlier tree: 6a2eab4+c4c15581 |
| DCM-MSG-14-T2 | T | pass | 2026-12-24 15:57 | .claude/scratch/acceptance-DCM-MSG-14 @6a2eab4+c4c15581; scope backend, 17 tests, batched x5; shared batch wall 27.00s; reported test time 24.12s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.80s, src.django_core_micha.messaging.tests.test_announcement_mail 3.03s, src.django_core_micha.messaging.tests.test_chat_list 1.97s, src.django_core_micha.messaging.tests.test_history 11.65s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_notifications 0.33s, src.django_core_micha.messaging.tests.test_policy 0.00s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.00s, src.django_core_micha.messaging.tests.test_views 1.06s, src.django_core_micha.messaging.tests.test_ws_inventory 0.08s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup | earlier tree: 6a2eab4+c4c15581 |
| DCM-MSG-14-T3 | T | pass | 2026-12-24 15:57 | .claude/scratch/acceptance-DCM-MSG-14 @6a2eab4+c4c15581; scope backend, 30 tests, batched x5; shared batch wall 27.00s; reported test time 24.12s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.80s, src.django_core_micha.messaging.tests.test_announcement_mail 3.03s, src.django_core_micha.messaging.tests.test_chat_list 1.97s, src.django_core_micha.messaging.tests.test_history 11.65s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_notifications 0.33s, src.django_core_micha.messaging.tests.test_policy 0.00s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.00s, src.django_core_micha.messaging.tests.test_views 1.06s, src.django_core_micha.messaging.tests.test_ws_inventory 0.08s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup | earlier tree: 6a2eab4+c4c15581 |
| DCM-MSG-14-T4 | T | pass | 2026-12-24 15:57 | .claude/scratch/acceptance-DCM-MSG-14 @6a2eab4+c4c15581; scope backend, 11 tests, batched x5; shared batch wall 27.00s; reported test time 24.12s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.80s, src.django_core_micha.messaging.tests.test_announcement_mail 3.03s, src.django_core_micha.messaging.tests.test_chat_list 1.97s, src.django_core_micha.messaging.tests.test_history 11.65s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_notifications 0.33s, src.django_core_micha.messaging.tests.test_policy 0.00s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.00s, src.django_core_micha.messaging.tests.test_views 1.06s, src.django_core_micha.messaging.tests.test_ws_inventory 0.08s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup | earlier tree: 6a2eab4+c4c15581 |
| DCM-MSG-14-T5 | T | pass | 2026-12-24 15:59 | .claude/scratch/acceptance-DCM-MSG-14 @6a2eab4+c8b78b1b; scope backend, 97 tests; wall 9.78s; reported test time 8.02s; files/classes: src.django_core_micha.messaging.tests.test_services 8.02s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 20.05s; reported test time 8.33s; files/classes: src.django_core_micha.messaging.tests.test_views 8.33s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 28.53s; reported test time 6.31s; files/classes: src.django_core_micha.messaging.tests.test_serializers 6.31s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 37.69s; reported test time 6.53s; files/classes: src.django_core_micha.messaging.tests.test_notifications 6.53s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 39.30s; reported test time 0.00s; files/classes: src.django_core_micha.messaging.tests.test_policy 0.00s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 47.09s; reported test time 6.03s; files/classes: src.django_core_micha.messaging.tests.test_models 6.03s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 48.91s; reported test time 0.01s; files/classes: src.django_core_micha.messaging.tests.test_ws_inventory 0.01s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: GREEN listed 4314 green 4307 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-MSG-14/backend.json)
- Acceptance: 5 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-MSG-14.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 37 raised · 27 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-MSG-14-r1/collected.json, .claude/scratch/review-DCM-MSG-14-r1-patch-delta/collected.json)
- Findings not accepted: 7f5c665e none-for-rejected incorrect; b272db85 none-for-rejected by_design; b1e768a3 none-for-rejected by_design; 1911be9f none-for-rejected incorrect; 4c9b2ab0 none-for-rejected by_design; 94cf2c82 none-for-rejected already_handled; 14576996 none-for-rejected by_design; d2188c00 none-for-rejected by_design; 77515565 none-for-rejected by_design; 9ee61d97 none-for-rejected out_of_scope. Reasons: 7f5c665e the mail rows do get an expiry; b272db85 the changed assertions in the existing view tests are what F03 asks for; b1e768a3 the preference lookup per person is the existing router, carried as a row; 1911be9f an empty id list runs no query; 4c9b2ab0, 14576996, d2188c00, 77515565 intended behaviour; 94cf2c82 covered by the history tests; 9ee61d97 older than this WO, carried as a defect row
- Carried: opened 6e575363, a2a9f6a0, de72e7a9, 1894b796, baf7db76, 8e736f0d, d6be5666, 635d365d, 310686a0, a5dbb7e4; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high
- Part B: accurate
- Lessons learned: on Windows consecutive rows can get the same `created_at`, so tests that depend on order must set distinct times (this was also the cause of DCM-CI-4); a brief for a fix worker must name the WO risk a finding touches, or the worker may weaken it to match the code (the mail to a person who had left); a diff of about 230 kB is truncated by the Google lenses, so plan a second reader for the tail.
<!-- closeout:end -->