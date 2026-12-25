# Shared privacy module

`django_core_micha.privacy` is an opt-in Django app. A host adopts it by adding it to `INSTALLED_APPS`, providing a validated
`DCM_PRIVACY` manifest, and mounting `django_core_micha.privacy.urls`. The module is not mounted through the shared API router.
Without valid configuration its endpoints return `not_configured`, and its grant guard fails closed.

The manifest binds choices to one app and site. It declares supported locales, the controller and contact, versioned notice
references, optional and required purposes, the services within each purpose, data categories, recipients, transfers, browser
storage, server retention, request triggers, and purpose-owned withdrawal cleanup. Public document references are validated
URLs or site-relative paths; the server does not fetch or proxy them. Required purposes need a necessity justification and are
never stored as choices. A manifest with no optional purposes has no optional-consent banner to show.

Hosts mount `GET manifest/`, `GET choices/`, and `POST choices/`. The first two expose public metadata and browser-scoped state;
the write endpoint is anonymous-safe, CSRF protected, origin checked, size limited, and throttled. Successful writes create or
reuse an opaque signed receipt cookie scoped to the site and server-side receipt row. Choices expire after the configured
validity period, including refusals. The receipt has no user/account link. Reads do not create or refresh it. The signed receipt
and current server-side choice are both required by `has_grant`; unknown, expired, outdated, or unavailable state means no grant.

`PrivacyDecision` stores only purpose and service revision context, decision kind, receipt sequence, server time, locale, notice
version, channel, and request ID. It does not store IP address, user agent, fingerprint, page history, referrer, content, or user
ID. Privacy decisions are not sent to the generic audit log because that would create another evidence copy with independent
retention. `prune_privacy_evidence` prunes decisions, long-expired choices, and then empty old receipts; this release does not
schedule it. Terms acceptance, study consent, AI consent, browser permissions, sessions, and unrelated functional data remain
separate.

Consumers must check `has_grant(request, purpose_id)` before optional server work and require the matching browser grant before
initializing optional browser services. The shared app does not automatically adopt consumers, implement a site-specific notice
UI, or verify deployment edge/runtime behavior. Each host needs route-level evidence before claiming complete coverage.

## Activity counting (5.6.0, DCM-ACT-2)

`django_core_micha.activity` records, for a signed-in person the app's policy allows, that an area of a scope was opened on a day
(person, day, scope, area; once per day). It stores no time of day, duration, address, title, path or device, and it never answers
who: readers get numbers only, and no answer, error or log line contains a person or an id of one. Rows with a person
(`ActivityVisit`) are deleted after three months at the latest (the app can choose less); before that their sums per day and per month
are stored without a person. `ActivityOpening` (has this person opened this object) is kept until the app says the object has ended;
then two fixed numbers are stored and the rows are deleted. Deleting an account deletes its rows; sums and fixed numbers stay. The
core does not hide small numbers (with one expected person, "never opened" names that person). The former hourly presence
(`ActivityBucket`, `activity/ping/`, `activity/query/`) is outgoing and keeps its own retention (`ACTIVITY_RETENTION_DAYS`).
Details: `docs/design/activity.md`.

## Offline actions (5.7.0, DCM-PWA-1)

`django_core_micha.offline` applies an action that a signed-in person made on a device exactly once. For this it keeps, per action,
the person, the id the device made, what was changed (an app string such as `pack-tick:12:7`), the time of the action by the server's
clock and the answer (`DeviceAction`), and per target the time of its last change without a person (`TargetChange`). It keeps no
content of the action, no address, no device data, and writes nothing about an action to a log. A target names things, never names,
e-mail addresses or other personal data (`TargetChange` is not tied to an account). Both tables are deleted 30 days
after creation (change) by `cleanup_device_actions`, which an app adds to `SCHEDULED_COMMANDS`; running it twice changes nothing.
Deleting an account deletes its `DeviceAction` rows. The delivery of `/sw.js` needs no sign-in, sets no cookie and stores nothing.
Details: `docs/design/offline.md`.

## Messaging (5.8.0, DCM-MSG-14)

Chat texts, titles, polls, file names and files stay encrypted under the app's own ring; nothing in 5.8.0 changes who can decrypt
them. What 5.8.0 adds, and what it stores about people:

- **Names, never addresses.** `GET conversations/{id}/participants/`, `other_user` of a direct chat and `display_name` in the read status
  carry the presentational name only (`get_full_name`, or null). No e-mail address or user name is a fallback, in any of them. The app
  can narrow the list of people for a person (`visible_participants`); the core never widens it. Who sees read status detail is
  unchanged (`read_receipt_detail`, never in a direct chat).
- **Access without belonging stores nothing about the person.** A person the app lets in (`has_access_without_membership`) gets no
  participant row, no read state, no thread receipt, no notification and no live frame; opening and reading a chat writes nothing, and
  they count neither among the readers nor among the members. Their own messages, reactions and votes are stored like anyone's. A chat
  between two people is never opened this way and is readable only by its two people, whatever the app answers.
- **Own state is answered per request, never broadcast.** `reacted` and `voted_option_ids` are computed for the person who asks and are
  not part of any live frame, which goes to many people at once.
- **Announcement by mail.** The message keeps two facts: whether mail was chosen and to how many people it went (`mail_requested`,
  `mail_recipient_count`), not who. Title and text of the announcement travel to the mail only as transient values; the stored
  notification holds keys, the link and the message id. The people who get the mail are the members the app names, without the author,
  and a person's own choice against mails of the level, or against e-mail for the chat, counts. A person who left the chat gets
  nothing; a chat between two people goes to those two alone. The mails are rows of the
  notification part and are removed with it (30 days).
- **Links** come from the app and contain what the app puts into them; the core adds nothing and accepts only a path of the site.
- **Put away for all** (`set_conversations_archived`) changes only the state `archived_at` of the people of a chat; it sends no
  notification, and its live frame goes only to the live people the app names. Existing messages, chats and receipts are not moved or rewritten by this release.

## A person deletes the own account (5.10.0, DCM-AUTH-19)

Off by default; an app switches it on with its own part (`docs/design/account-deletion.md`). The deletion is immediate and has no
way back: account, connections to Google and Microsoft, passkeys, second factor, sessions, notifications and everything else of the
person that the core holds go in one transaction, or nothing does. Confirmed at that moment (password, or a new sign-in with the
connected account or a passkey not older than five minutes), and in addition, for every deletion, by a one-time code sent to the
account's address; of the code only a hash is kept, in the server session, for at most ten minutes of validity. A newly added address
blocks deleting for seven days (read from the existing audit event `users.user.email.added`; no audit event is added for this). What it stores about the deletion: an audit record
(`users.user.self_deleted`) with the time and nothing else, no name, no address; the model audit writes nothing about the rows that
go with the account. The person's earlier audit entries stay under the audit retention, without the link to the account. The mail that
confirms the deletion is sent once to the address and the address is not logged, also when the mail fails. Messages stay without the
name: a private chat stays with the other person as the chat of a deleted account (read only), messages in groups stay; when both
accounts of a private chat are deleted the chat is deleted with its attached files. Backups expire as today. An app with billing
cannot switch it on.

## Client duties and known limits (review round, 2026-11-06)

- `POST choices/` requires `config_version` (from the last `GET`/manifest) in addition to `notice_version`; a mismatch answers 409
  `stale_config` with the current state and stores nothing, so a tab showing an older purpose text cannot grant against a newer
  revision.
- `has_grant(request, purpose_id, service_id=None)`: pass `service_id` whenever a specific declared service is being enabled; a
  service not declared under that purpose never inherits the purpose's grant.
- The write API is CSRF protected and its `GET` sets no cookie: clients obtain the token from the host's existing `csrf/`
  endpoint first.
- `site` must be unique per host; the receipt cookie is named `dcm_privacy_<site>` and host-only.
- Known limit: before the first receipt cookie exists, two tabs of one browser can each create a receipt (the server cannot
  correlate cookie-less requests). Clients MUST serialize the first write across tabs (e.g. a Web Locks mutex), re-read state
  after acquiring it, and treat the cookie set by the most recent response as authoritative. Later writes are ordered by
  `expected_seq` and cannot be overridden by a stale grant.
- Choice evidence is pruned from the decision date (`effective_at`), never later than `evidence_retention_days`.
