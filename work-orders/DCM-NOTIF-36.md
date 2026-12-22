# DCM-NOTIF-36 — Important and normal messages, one daily mail, a new look for all mails

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app can send its important messages by e-mail to everybody who has not switched them off, and put everything else into at most one mail a day for those who want it. Today e-mail and push are off for every account until the person switches them on, so important reminders reach nobody. All mails of an app, the ones about the account included, look like they belong to that app.
- Expected outcome. All of it is opt-in and an app that uses none of it behaves as with 5.1.3, except the look of the mails and the wording of the account mails, which every app gets with this version:
  - **On unless switched off.** An app can declare a pair of category and channel as on. The order is then: the person's own choice for this pair, the declared default, and only after that the present rules (stored channel default, `email_opt_in`/`push_opt_in`, off). The declared default therefore also holds for existing accounts whose `email_opt_in` is false.
  - **Level per message.** The app can say for each message and each reminder which category's choice decides about its e-mail and push, independent of the category of its type. A reminder stays a reminder in the feed, in the count and in the clean-up of stale reminders. The level of a reminder may change between two runs.
  - **Daily run.** `send_todo_digests` sends a person at most one mail per run. It lists what is newly due and allowed by the person's choices: first the reminders of the important level, then the others. Someone with only one of the two choices on gets only that part.
  - **Messages for the daily mail.** The app can hand a message to the daily mail instead of having it sent at once. It is sent once, not if the person has already seen it in the app, and not if it is older than three days, so that switching the daily mail on brings no backlog of messages.
  - **Push for important reminders.** The run also sends reminders of the important level by push to those who have it on. Each threshold is recorded per channel: a failed push does not cost the mail and the other way round, and nothing is recorded as sent for a person who got nothing.
  - **No copy in the app any more.** The app can supply what jg-ferien does in its own copy of the run today: which reminders count together for the thresholds, thresholds that were already sent under another identity, a type that is sent only once, whether a reminder is dismissed, and a last check directly before sending.
  - **Mails with a list.** A mail can carry a list of items, each with name, context, due date, an amount and its own link; a text written by a person, shown as a quotation with its line breaks; and at the end the reason for the mail with a link for switching it off. Every part is optional and also stands in the plain-text part. The subject names the first item and the number of the others. The language is that of the recipient.
  - **Look of the mails.** Every mail that the notifications send has the look of the reference mails: a head in the colour of the app with logo, app name and title, the content on a white card, reason and switch-off link under it. The colour comes from `NOTIFICATION_EMAIL_ACCENT` as today, with the present default and contrast check. The logo comes from a new setting `NOTIFICATION_EMAIL_LOGO_URL`, a path on the public address of the app or an https address; without a usable one the name stands alone. A message can be marked as bad news and then has a dark red head. A fact can be shown as no longer valid, struck through. Dark mode keeps the look with enough contrast in the colour of the app. The line that a mailbox shows next to the subject is the first useful information, not the app name. Besides the logo a mail loads nothing from outside.
  - **Account mails.** Confirming a registration, invitation, new password and recovering the sign-in come in the same look, with one button and the link also in the plain-text part. They say du in German and tu in French; texts as in the reference mails, the other languages accordingly. Validity, the advice for people who did not ask for the mail, sender, reply address, recipients, links and the behaviour in local and test instances stay as they are.
  - **Feed.** An entry of the feed carries its due date and a context line (for jg-ferien the name of the event) when the app supplied them.
  - **Documented and released.** `docs/design/notifications-platform.md` describes levels, daily mail and the hooks. Published as minor version 5.2.0.
- Existing capabilities: the matrix of category and channel with `choice` and `effective_enabled`, editable pairs, the claim and retry of digest deliveries, `render_email` with title, facts and one button, its colour setting and safe links, the text registry, the texts of the account mails.

## Scope + non-goals
- In scope: preferences, router, `notify`, the daily run, mail layout, the four account mails, feed serializer, their tests, the design document, `CHANGELOG.md`, the version bump. A schema change only as an additive nullable column or a new table.
- Decided by the operator: important messages go to existing accounts too, without an announcement mail; every such mail names how to switch it off.
- Reference mails: `work-orders/assets/DCM-NOTIF-36/*.html`, complete mails with light and dark mode as examples of one app; outcome and values bind, the markup is free as long as common mail programs, Outlook for Windows included, show it. Same look in `jg-ferien/work-orders/assets/app-prototype.html@35128026`, scenes `#jg-notif-31-mail*` and `#jg-notif-32-mail*`.
- Decided by the operator: the look «Farbiger Kopf», for the account mails too and in all apps; they say du everywhere.
- Decided: the link for switching off leads to the settings page of the app. No one-click token and no `List-Unsubscribe` header.
- Explicit non-goals / do-not-touch: the sender, provider and bounce handling; making the account mails depend on the choices, they always go out; the invitation to a team package (`billing/seat_invitations.py`); who may invite, reset or recover, and how links are made; push action tokens; the messaging package and its pairs; the settings page of ui-core-micha (UCM-NOTIF-19); the adoption in jg-ferien (JG-NOTIF-31).
- Carried: none

## Tier · precondition / gate
- Tier: 2 (new opt-in behaviour behind a minor release).
- Effort: 7/10.
- Precondition: none.
- Follow-up: UCM-NOTIF-19 and JG-NOTIF-31 pin this version.

## Risks
- **Mail to people who did not ask.** A wrong order of the choices would mail people who switched a pair off. The person's own choice always comes first, in the router, in the run and again directly before sending.
- **Duplicates.** Two parallel runs, a message sent at once and again in the daily mail, or a level changed between runs must not bring the same thing twice through the same channel.
- **Text of persons in a mail.** Names, contexts and the quoted text are entered by users: they are escaped, and links are accepted only as the layout accepts its button link today.
- **An account mail without its link** would lock people out. If the button cannot be drawn, the mail still goes out with the link as text, and a missing colour or logo never stops a mail.
- **Every app changes its look** when it moves to this version. The changelog says so in its first line, with the two settings.
- The test mailbox of jg-ferien reads subject and text from the function for the registration mail; the signatures of these functions and the link in the text stay.
- jg-ferien replaces `send_todo_digests` at runtime and calls private functions of the module. It pins 5.1.3 until JG-NOTIF-31 removes that, so the module may be restructured.

## Required evidence
- T1 `test_declared_channel_defaults.py`: the order of the choices, an existing account with `email_opt_in` false, an app without a declaration, a level per message through the router and through `notify`.
- T2 `test_daily_mail.py`: one mail with both parts and with one part; messages waiting for the daily mail (seen, too old, already sent); push and mail recorded apart, one of them failing; the hooks; a choice switched off between claim and sending; two runs one after the other. `test_todo_digests.py` stays green without changes to its assertions.
- T3 `test_email_items_layout.py`: list, quotation and footer in both parts, escaping of names and text, an unsafe link; head with colour and logo, without logo, with an unusable logo address or colour, the red head, a struck-through fact, the preview line. Assertions of `test_delivery.py` about the former look may change.
- T4 `test_canonical_notification_api.py`: due date and context line in the feed, absent when not supplied.
- T5 `tests/test_account_mails.py`: the four mails in three languages with both parts and the link in each, du and tu, the greeting with an escaped name, sender and reply address, a local instance that sends nothing. `test_test_management_mail_capture.py` and `test_invite_link_lifetime.py` stay green; only wording may change there.
- The look itself: the Orchestrator renders the seven reference cases with the real functions at 375 and 1280 px, light and dark, and compares them with the reference mails. There is no page in this repository that an automatic image check could open.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths relative to `src/django_core_micha/notifications/`.
- Choices: `prefs.py:9` (`is_channel_enabled`), `:60` (`register_editable_channel_pair`), `:76` (`is_digest_email_enabled`, imported by jg-ferien); models `NotificationCategoryChannelPreference`, `NotificationChannelDefault`, `NotificationPreference` in `models.py`.
- Routing: `router.py:14` (`resolve_channels`), `api.py:146` (`notify`), `:208` (`notify_subscribers`); `serializers.py:28-44` also asks the router.
- Daily run: `todo/digests.py:41` (`_new_thresholds`), `:56` (`_get_digest_delivery_with_retry`, channel email), `:103-115`, `:117` (`_reconcile_todo_overlays`, by category `todo`), `:138` (`send_todo_digests`); command `management/commands/send_todo_digests.py`; registration of types in `todo/registry.py`, derivation in `todo/service.py` (`:112` due date).
- Deliveries: `models.py:287` (`NotificationDelivery`, unique per recipient, channel and threshold), newest migration `0012_notificationpushactiontoken`.
- Sending: `delivery.py:117` (`_send_email`), `:215` (`_send_push`), `dispatch.py:35` (language of the recipient), `:92` (preview choice of the push).
- Layout: `email_layout.py:12` (`resolve_presentation`), `:46` (`_safe_url`), `:75` (`render_email`); texts through `text_registry.py`.
- Account mails: `../emails/email_texts.py` (texts and `render_*`, used by apps) and a second copy of the same texts in `../emails/__init__.py`, from which `get_project_name` is imported; sending in `../invitations/emails.py:10`, `:39` and `../auth/services.py:17`; test capture `../test_management/mail_capture.py`.
- Feed: `serializers.py:88` (`CanonicalNotificationSerializer`), `views.py:310-392`; settings `views.py:448` (`ChannelMatrixView`).
- What jg-ferien does itself today, as reference for the hooks (read only): `jg-ferien/backend/events/todo_channel.py:885-1003`, `delivery_thresholds_by_group` there.
- Tests in `tests/`: `test_todo_digests.py`, `test_preference_matrix.py`, `test_dispatch.py`, `test_delivery.py`, `test_recipient_language.py`, `test_notif26_reach_and_subscriptions.py`, `test_migrations_in_sync.py`; in the repository's `tests/`: `test_test_management_mail_capture.py`, `test_invite_link_lifetime.py`.
- Documentation: `docs/design/notifications-platform.md:470-520`, `CHANGELOG.md`.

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

Affected set; shared core and possibly a migration, so `--full dependency` where the test scope asks for it. Acceptance protocol `work-orders/DCM-NOTIF-36.acceptance.json`. Compare the rendered mails with the reference mails (375 and 1280 px, light and dark) before the push and name the pictures in the Completion.

## Register + commit

Row DCM-NOTIF-36. The push to `main` publishes 5.2.0 (minor release, normal flow). Confirm the release on PyPI. The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Gate #1 approved by the operator 2026-12-22 (message "Kern hier starten" in the Expertenchat, in answer to the question whether all four orders DCM-NOTIF-36, UCM-NOTIF-19, JG-NOTIF-31 and JG-NOTIF-32 are approved; the look of the mails was added the same day at the operator's request ("Können wir noch eine schöne html-Gestaltung der Mails angehen?") with the choices "B Farbiger Kopf", account mails "Ja, in allen Apps" and form of address "Du"); implemented on this computer.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-NOTIF-36-T1 | T | pass | 2026-12-22 18:36 | .claude/scratch/acceptance-DCM-NOTIF-36 @d1a8792+ea9ad7d3; scope backend, 10 tests, batched x5; shared batch wall 17.38s; reported test time 14.90s; files/classes: src.django_core_micha.notifications.tests.test_canonical_notification_api 0.95s, src.django_core_micha.notifications.tests.test_daily_mail 1.53s, src.django_core_micha.notifications.tests.test_declared_channel_defaults 7.39s, src.django_core_micha.notifications.tests.test_delivery 0.18s, src.django_core_micha.notifications.tests.test_email_items_layout 0.04s, src.django_core_micha.notifications.tests.test_preference_matrix 2.14s, src.django_core_micha.notifications.tests.test_todo_digests 0.86s, tests.test_account_mails 0.29s, tests.test_invite_link_lifetime 0.05s, tests.test_test_management_mail_capture 1.49s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-36-T2 | T | pass | 2026-12-22 18:36 | .claude/scratch/acceptance-DCM-NOTIF-36 @d1a8792+ea9ad7d3; scope backend, 36 tests, batched x5; shared batch wall 17.38s; reported test time 14.90s; files/classes: src.django_core_micha.notifications.tests.test_canonical_notification_api 0.95s, src.django_core_micha.notifications.tests.test_daily_mail 1.53s, src.django_core_micha.notifications.tests.test_declared_channel_defaults 7.39s, src.django_core_micha.notifications.tests.test_delivery 0.18s, src.django_core_micha.notifications.tests.test_email_items_layout 0.04s, src.django_core_micha.notifications.tests.test_preference_matrix 2.14s, src.django_core_micha.notifications.tests.test_todo_digests 0.86s, tests.test_account_mails 0.29s, tests.test_invite_link_lifetime 0.05s, tests.test_test_management_mail_capture 1.49s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-36-T3 | T | pass | 2026-12-22 18:36 | .claude/scratch/acceptance-DCM-NOTIF-36 @d1a8792+ea9ad7d3; scope backend, 52 tests, batched x5; shared batch wall 17.38s; reported test time 14.90s; files/classes: src.django_core_micha.notifications.tests.test_canonical_notification_api 0.95s, src.django_core_micha.notifications.tests.test_daily_mail 1.53s, src.django_core_micha.notifications.tests.test_declared_channel_defaults 7.39s, src.django_core_micha.notifications.tests.test_delivery 0.18s, src.django_core_micha.notifications.tests.test_email_items_layout 0.04s, src.django_core_micha.notifications.tests.test_preference_matrix 2.14s, src.django_core_micha.notifications.tests.test_todo_digests 0.86s, tests.test_account_mails 0.29s, tests.test_invite_link_lifetime 0.05s, tests.test_test_management_mail_capture 1.49s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-36-T4 | T | pass | 2026-12-22 18:36 | .claude/scratch/acceptance-DCM-NOTIF-36 @d1a8792+ea9ad7d3; scope backend, 29 tests, batched x5; shared batch wall 17.38s; reported test time 14.90s; files/classes: src.django_core_micha.notifications.tests.test_canonical_notification_api 0.95s, src.django_core_micha.notifications.tests.test_daily_mail 1.53s, src.django_core_micha.notifications.tests.test_declared_channel_defaults 7.39s, src.django_core_micha.notifications.tests.test_delivery 0.18s, src.django_core_micha.notifications.tests.test_email_items_layout 0.04s, src.django_core_micha.notifications.tests.test_preference_matrix 2.14s, src.django_core_micha.notifications.tests.test_todo_digests 0.86s, tests.test_account_mails 0.29s, tests.test_invite_link_lifetime 0.05s, tests.test_test_management_mail_capture 1.49s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-36-T5 | T | pass | 2026-12-22 18:36 | .claude/scratch/acceptance-DCM-NOTIF-36 @d1a8792+ea9ad7d3; scope backend, 49 tests, batched x5; shared batch wall 17.38s; reported test time 14.90s; files/classes: src.django_core_micha.notifications.tests.test_canonical_notification_api 0.95s, src.django_core_micha.notifications.tests.test_daily_mail 1.53s, src.django_core_micha.notifications.tests.test_declared_channel_defaults 7.39s, src.django_core_micha.notifications.tests.test_delivery 0.18s, src.django_core_micha.notifications.tests.test_email_items_layout 0.04s, src.django_core_micha.notifications.tests.test_preference_matrix 2.14s, src.django_core_micha.notifications.tests.test_todo_digests 0.86s, tests.test_account_mails 0.29s, tests.test_invite_link_lifetime 0.05s, tests.test_test_management_mail_capture 1.49s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 2
- Tests: gate backend: GREEN listed 3757 green 3749 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-NOTIF-36/backend.json)
- Acceptance: 5 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-NOTIF-36.md, acceptance block)
- Review: claude/haiku · lenses: requirements, engineering, tests · 71 raised · 24 accepted · worst accepted: blocker (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-NOTIF-36-r1/collected.json, .claude/scratch/review-DCM-NOTIF-36-r2/collected.json, .claude/scratch/review-DCM-NOTIF-36-r2-patch-delta/collected.json)
- Findings not accepted: 348dcc4b blocker by_design; 089f4a01 defect by_design; 71e2b12a defect by_design; 02a94ecc defect incorrect; 278d3fa9 defect incorrect; 882af3d3 defect incorrect; d46908a0 defect already_handled; fc016f85 defect by_design; 15908268 nit by_design; 696a0eb8 nit by_design; 958d3e02 defect by_design; 5c54dc9a defect by_design; c0f0fbb7 defect incorrect; a94be534 defect out_of_scope; 396ab1e3 defect incorrect; 33c3731c defect duplicate; 4e990109 defect incorrect; ccf50192 nit other; 05408301 nit other; d3aeb4a9 defect by_design; 605c5030 defect incorrect; 16857c87 nit already_handled; 96b2909b nit by_design; 333f7c91 nit incorrect; a9e07abd nit incorrect; 9c02a0ff blocker by_design; 8c7da911 defect by_design; 49c1df86 defect incorrect; 86146011 defect by_design; 38750406 defect by_design; efe924ad defect incorrect; 1ca8891a nit by_design; c7141144 nit out_of_scope; e634a386 nit other; dfc83230 nit by_design; 576aa97c nit other; 592d96fc defect incorrect; 3ed908b6 defect incorrect; 462445b3 defect incorrect; a91f972c defect incorrect; 4a21566d nit other; bb94300f nit other; 5aa48010 nit incorrect; a91b7261 defect incorrect; 311094c1 nit incorrect; 3e2a4417 nit incorrect; 33b02e81 nit by_design Reasons: both rejected blockers (348dcc4b, 9c02a0ff) question that the person's choices and the declared default decide over `email_opt_in`, which Part A decides; the other `by_design` items follow Part A or keep earlier behaviour on purpose; `incorrect` and `already_handled` items did not hold against the code (among the last pass: the partial unique constraint exists, the claim holder's rows are final before the extra group records, thresholds are per group, `OPEN_STATES` is imported); the rest is style or cost without effect.
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: claude/haiku
- Part B: accurate
- Lessons learned: run this repository's tests with `.venv-test/Scripts` first on `PATH`, or the installed package shadows the checkout; give parametrized tests explicit `ids`, or a changed parameter list leaves the old names `missing` in the gate; a claim kept on one row of a group disappears with that row.
<!-- closeout:end -->

Notes by the Orchestrator

- Rendered mails compared with the reference mails in `work-orders/assets/DCM-NOTIF-36/` at 375 and 1280 px, light and dark, under `.claude/scratch/notif36-mails/shots/`: `sheet-erinnerung`, `sheet-verschoben`, `sheet-abgesagt`, `sheet-registrierung`, `sheet-einladung`, `sheet-passwort`, `sheet-wiederherstellung` (each `-375.png` and `-1280.png`). They match apart from one deliberate difference: reminder dates carry the year ("Faellig am 30. Juni 2027"). No horizontal overflow; the only outside request is the logo. The mails rendered after the last fix are byte-identical to the compared ones.
- One assertion in `test_recipient_language.py` changed with the new layout: it now tells the visible part of the mail from the preview line.
- After the closing review round, one fix pass (the blocker: a group's thresholds were recorded on its first member only; line breaks in a mail subject; thresholds claimed for people without an address; missing tests) had a delta review (claude/haiku, engineering): 11 raised, 0 accepted.
- Known limit: the other members of a group are recorded only after the send returns; a process that dies during a send leaves the record on the first member alone.
- Tier 2: no security review.
- Released: 5.2.0 is on PyPI (confirmed 2026-12-22; commits `226928f` and `59889df`, publish run 51126267009).