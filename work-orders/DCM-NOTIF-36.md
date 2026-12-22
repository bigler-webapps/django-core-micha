# DCM-NOTIF-36 — Important and normal messages, one daily mail, richer mails

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app can send its important messages by e-mail to everybody who has not switched them off, and put everything else into at most one mail a day for those who want it. Today e-mail and push are off for every account until the person switches them on, so important reminders reach nobody.
- Expected outcome, all of it opt-in; an app that uses none of it behaves as with 5.1.3:
  - **On unless switched off.** An app can declare a pair of category and channel as on. The order is then: the person's own choice for this pair, the declared default, and only after that the present rules (stored channel default, `email_opt_in`/`push_opt_in`, off). The declared default therefore also holds for existing accounts whose `email_opt_in` is false.
  - **Level per message.** The app can say for each message and each reminder which category's choice decides about its e-mail and push, independent of the category of its type. A reminder stays a reminder in the feed, in the count and in the clean-up of stale reminders. The level of a reminder may change between two runs.
  - **Daily run.** `send_todo_digests` sends a person at most one mail per run. It lists what is newly due and allowed by the person's choices: first the reminders of the important level, then the others. Someone with only one of the two choices on gets only that part.
  - **Messages for the daily mail.** The app can hand a message to the daily mail instead of having it sent at once. It is sent once, not if the person has already seen it in the app, and not if it is older than three days, so that switching the daily mail on brings no backlog of messages.
  - **Push for important reminders.** The run also sends reminders of the important level by push to those who have it on. Each threshold is recorded per channel: a failed push does not cost the mail and the other way round, and nothing is recorded as sent for a person who got nothing.
  - **No copy in the app any more.** The app can supply what jg-ferien does in its own copy of the run today: which reminders count together for the thresholds, thresholds that were already sent under another identity, a type that is sent only once, whether a reminder is dismissed, and a last check directly before sending.
  - **Mails with a list.** A mail can carry a list of items, each with name, context, due date, an amount and its own link; a text written by a person, shown as a quotation with its line breaks; and at the end the reason for the mail with a link for switching it off. Every part is optional and also stands in the plain-text part. The subject names the first item and the number of the others. The language is that of the recipient.
  - **Feed.** An entry of the feed carries its due date and a context line (for jg-ferien the name of the event) when the app supplied them.
  - **Documented and released.** `docs/design/notifications-platform.md` describes levels, daily mail and the hooks. Published as minor version 5.2.0.
- Existing capabilities: the matrix of category and channel with `choice` and `effective_enabled`, editable pairs, the claim and retry of digest deliveries, `render_email` with title, facts and one button, the text registry.

## Scope + non-goals
- In scope: preferences, router, `notify`, the daily run, mail layout, feed serializer, their tests, the design document, `CHANGELOG.md`, the version bump. A schema change only as an additive nullable column or a new table.
- Decided by the operator: important messages go to existing accounts too, without an announcement mail; every such mail names how to switch it off.
- Decided: the link for switching off leads to the settings page of the app. No one-click token and no `List-Unsubscribe` header.
- Explicit non-goals / do-not-touch: the sender, provider and bounce handling; security mails and other transactional mails, which stay independent of the choices; push action tokens; the messaging package and its pairs; the settings page of ui-core-micha (UCM-NOTIF-19); the adoption in jg-ferien (JG-NOTIF-31).
- Carried: none

## Tier · precondition / gate
- Tier: 2 (new opt-in behaviour behind a minor release).
- Effort: 6/10.
- Precondition: none.
- Follow-up: UCM-NOTIF-19 and JG-NOTIF-31 pin this version.

## Risks
- **Mail to people who did not ask.** A wrong order of the choices would mail people who switched a pair off. The person's own choice always comes first, in the router, in the run and again directly before sending.
- **Duplicates.** Two parallel runs, a message sent at once and again in the daily mail, or a level changed between runs must not bring the same thing twice through the same channel.
- **Text of persons in a mail.** Names, contexts and the quoted text are entered by users: they are escaped, and links are accepted only as the layout accepts its button link today.
- jg-ferien replaces `send_todo_digests` at runtime and calls private functions of the module. It pins 5.1.3 until JG-NOTIF-31 removes that, so the module may be restructured.

## Required evidence
- T1 `test_declared_channel_defaults.py`: the order of the choices, an existing account with `email_opt_in` false, an app without a declaration, a level per message through the router and through `notify`.
- T2 `test_daily_mail.py`: one mail with both parts and with one part; messages waiting for the daily mail (seen, too old, already sent); push and mail recorded apart, one of them failing; the hooks; a choice switched off between claim and sending; two runs one after the other. `test_todo_digests.py` stays green without changes to its assertions.
- T3 `test_email_items_layout.py`: list, quotation and footer in both parts, escaping of names and text, an unsafe link, a mail without any of them unchanged.
- T4 `test_canonical_notification_api.py`: due date and context line in the feed, absent when not supplied.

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
- Feed: `serializers.py:88` (`CanonicalNotificationSerializer`), `views.py:310-392`; settings `views.py:448` (`ChannelMatrixView`).
- What jg-ferien does itself today, as reference for the hooks (read only): `jg-ferien/backend/events/todo_channel.py:885-1003`, `delivery_thresholds_by_group` there.
- Tests in `tests/`: `test_todo_digests.py`, `test_preference_matrix.py`, `test_dispatch.py`, `test_delivery.py`, `test_recipient_language.py`, `test_notif26_reach_and_subscriptions.py`, `test_migrations_in_sync.py`.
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

Affected set; shared core and possibly a migration, so `--full dependency` where the test scope asks for it. Acceptance protocol `work-orders/DCM-NOTIF-36.acceptance.json`.

## Register + commit

Row DCM-NOTIF-36. The push to `main` publishes 5.2.0 (minor release, normal flow). Confirm the release on PyPI. The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

## Completion
