# Messaging Platform — Design

Status: **Binding design** (MSG-1, 2026-07-31; independent review closed). **Consumer re-ordering (operator, 2026-07-31): built consumer-agnostic — jg-ferien is the first intended beneficiary (MSG-5 adoption/migration, pulled forward), spesix is deferred; the spesix demand gate no longer gates MSG-2/3 and moves to the deferred MSG-4.** `notifications-platform.md` remains authoritative for notification routing/delivery; this document defines Layer 3.

> Operator decision 2026-07-31: MSG-2/3 build the abstract platform and are **not** gated on spesix. The [spesix demand gate](#go--no-go) applies only to MSG-4 (deferred). The spesix paper test remains as validation of the abstraction against a hypothetical second shape; it never authorises a weaker build.

## Principle and boundary

Messaging is durable shared conversation data; notifications are recipient-specific delivery signals. Messaging uses the existing single Layer-1 socket, produces `notify()` signals, owns no second consumer, and has no client-to-server WebSocket path: every write is authenticated REST. Each registered `app_key` is an isolated tenant; cross-app messaging, key reuse and participant lookup are forbidden.

V1 includes jg parity (direct/group/broadcast/managed, reactions, replies (since 5.8.0 to any message of the same chat, see [Messaging 5.8.0](#messaging-580-dcm-msg-14)), polls, images, author edit/soft-delete, read ticks, mute/unread, encryption/rotation, break-glass audit, notifications, nullable-sender system messages, per-scope config) and object threads, delivered watermarks, retention, channel preferences, archive and files. Search, typing (v1.x REST-ping candidate), scanner infrastructure, inbound WS and jg migration implementation are non-goals.

## Domain model

All public IDs are opaque UUIDs; timestamps are UTC. `app` means `MessagingApp(app_key unique, active, keyset_id, created_at)`.

| Model | Fields / constraints |
|---|---|
| `MessagingScope` | `app`, `kind` (`container`,`object`,`global`), nullable `content_type`+`object_id` GenericFK, JSON `config`, timestamps. Global has neither ref; others require both; unique `(app,kind,content_type,object_id)`. An app provisions a canonical scope for one of its own objects with `get_or_create(kind=OBJECT, content_type=..., object_id=...)`; no messaging-side per-model provisioning API is needed. Config holds `dm_policy`, `group_chat_enabled`, `everyone_can_post` and app-validated keys. |
| `Conversation` | `app`, `scope`, `kind` (`direct`,`group`,`broadcast`,`managed`,`object_thread`), encrypted nullable `title`, `external_key`, canonical direct `user_low/user_high`, `last_message_at`, `retention_policy` (`never` default), nullable `delete_after`, timestamps. Unique direct `(app,scope,user_low,user_high)` and keyed managed/group/broadcast `(app,scope,kind,external_key)`; a non-null `external_key` makes these conversations reusable and idempotent, while an unkeyed call remains an ad-hoc creation for backward compatibility. The group-key migration retains the earliest legacy duplicate key and makes later duplicates unkeyed, preserving all rows. Object threads require an object scope. DMs may be container-scoped or global. |
| `ConversationParticipant` | `conversation,user`, `membership_source` (`manual`,`provider`), `last_delivered_at`, `last_read_at`, `muted`, nullable `email_enabled/push_enabled` overrides, `archived_at`, `joined_at`, `removed_at`; unique pair. Removed rows retain audit but are not live. |
| `Message` | `conversation`, nullable `sender`, `kind` (`chat`,`announcement`,`poll`,`system`), encrypted `title/body/link_target`, nullable `reply_to`, `client_request_id`, nullable `mail_requested` and `mail_recipient_count` (5.8.0, announcements only), `edited_at/deleted_at/deleted_by`, timestamps. Reply target is any message of the same conversation, an answer too (since 5.8.0; before, a root only); a thread (`thread/`, `reply_count`) is the direct answers of a message that answers nothing; idempotency unique `(conversation,sender,client_request_id)`. |
| `MessageReaction` | `message,user,emoji` (validated grapheme, max 16), timestamps; unique triple. |
| `MessageAttachment` | `message`, encrypted blob key and filename, `content_type,byte_size,sha256,order`, image dimensions/encrypted thumbnail key, `scan_state` and metadata. Blob and thumbnail use the app ring. |
| `MessageThreadReceipt` | `root,user,last_read_at`, unique pair. |
| `Poll`, `PollOption`, `PollVote` | Poll: one-to-one message, encrypted question, `allow_multiple,created_by,closed_at`; option: encrypted text/order; vote: option/user/time. Service transaction enforces one vote for single polls. |
| `MessagingAuditEvent` | `app,actor,action,target GenericFK,reason,request/correlation metadata,time`; mandatory for break-glass attempts, no plaintext. |

**Relationship to the existing `django_core_micha.auditlog` subpackage:** deliberately a separate model, not a reuse. `auditlog.AuditEvent` is a generic *change*-audit facility — apps `register()` a model once, listing `redact_fields`, and get automatic signal-driven logging of writes to that model; it has no per-app tenant field and no target GenericFK, and one model can only be registered once process-wide. Messaging's break-glass need is an explicit *read*-access log (who viewed decrypted content and why), not a write audit, and needs per-app tenant scoping (`app`) that `auditlog.AuditEvent` does not carry — so it does not fit the registration model. `MessagingAuditEvent` is therefore its own table, populated by an explicit call from the break-glass code path (never signal-driven), not a second consumer of the generic registry.

The four future seams are schema now: object thread, delivered watermark, retention fields, and participant channel/archive state. `last_delivered_at` means current authenticated realtime fan-out, not email/push acknowledgement. `last_read_at` is jg's explicit-read semantic. `all_read` excludes current non-sender participants. Only moderators see per-recipient detail for non-DMs; **DMs never expose recipient detail**, including to moderators. Archive is participant-local (a person puts a chat away with `archive/`; an app can put chats away for all their people with `set_conversations_archived`) and clears on a new message for everybody but its author. `never` is v1's only retention policy.

## App hook contract

Each app registers one deterministic, tenant-safe provider; dcm does not import app models or attach app signals.

```python
class MessagingPolicy(Protocol):
 def can_open_direct(self, *, actor: User, target: User, scope: ScopeRef | None) -> bool: ...
 def can_view_conversation(self, *, actor: User, conversation: ConversationRef) -> bool: ...
 def can_post(self, *, actor: User | None, conversation: ConversationRef, message_kind: str) -> bool: ...
 def moderation_rights(self, *, actor: User, conversation: ConversationRef, message: MessageRef | None=None) -> frozenset[str]: ...
 def resolve_recipients(self, *, conversation: ConversationRef, trigger: Literal['create','message','membership_refresh']) -> Iterable[User]: ...
 def provision_membership(self, *, conversation: ConversationRef, trigger: Literal['scope_created','domain_changed','reconcile']) -> MembershipSnapshot: ...
 def validate_scope(self, *, actor: User, scope: ScopeRef, conversation_kind: str) -> ScopeConfig: ...
```

Optional methods, read with `getattr` (a policy without them behaves as in 5.7.0; the full list with their meaning is in [App checklist](#app-checklist-what-an-app-answers-or-registers)): `has_access_without_membership`, `visible_participants`, `announcement_mail`, `message_link`, `viewable_conversation_ids`.

Self-DM rejection is core-owned. Moderation rights are `edit_any`, `delete_any`, `read_receipt_detail`, `manage_config`, `open_broadcast`, `open_group`, `create_managed`; authors retain edit/delete of own non-deleted messages. Recipient resolution is live before every send: dcm intersects it with current participants and excludes sender/muted recipients for notifications. Provisioning returns `{members, external_key, remove_absent}`; dcm reconciles that snapshot on every create/re-open for every non-direct kind and apps invoke `reconcile_membership(..., trigger="domain_changed")` from their membership-changing signals. dcm upserts provider members and marks absent provider rows removed only when requested, so an empty default snapshot cannot remove manual participants. jg `event_all`/`event_team` becomes managed conversations reconciled by its Event/Registration/Membership signals; its group and broadcast conversations use the same seam. spesix expense-claim derivation uses this identical seam.

## Encryption-at-rest — hard gate

`sync-secrets` provisions a distinct ordered Fernet ring per app: `MESSAGING_KEYRINGS[app_key] = [primary, old...]`. Missing/malformed/empty or shared rings fail registration closed. MultiFernet encrypts all text, poll content, filenames, blobs and thumbnails; no plaintext fallback exists. Rotation: provision new key; deploy `[new,old...]`; resumably re-encrypt text/blobs under locks; verify; remove old later. Storage decrypts only in authenticated conversation-policy views; no generic `/media/`, public URL, storage bypass or inline foreign-content rendering. Break-glass requires policy capability, explicit reason and `MessagingAuditEvent` (including denial), never routine admin rendering.

If MSG-2 cannot implement rings through `sync-secrets` without cross-app exposure, STOP and offer only per-app secret settings, a KMS envelope-key adapter, or messaging deferral—never a shared key.

## REST contract

Base `/api/messaging/`; authenticated users only. Every read uses `can_view_conversation` (or the access without belonging of 5.8.0, see below; one rule in `messaging/access.py` for every route and service). Lists return `{results,next_cursor}` with signed opaque `(created_at,id)` cursor, default/max 50/100 (messages) and 100/100 (chats); bad cursor is 400. The table below is the contract of 5.7.0; everything 5.8.0 adds or changes is in [Messaging 5.8.0](#messaging-580-dcm-msg-14), which wins where the two differ. `Idempotency-Key` plus `client_request_id` protects optimistic POST retries.

| Endpoint | Contract / permission |
|---|---|
| `GET conversations/?scope_kind=&content_type=&object_id=&include_archived=&cursor=&limit=` | summaries plus participant-local archive/channels (unread numbers come from `unread-count/`); validated scope/viewer; pages of at most 100 chats. |
| `POST conversations/direct/` | `{target_user_id,scope?}`; omitted scope = global; `can_open_direct`. |
| `POST conversations/group|broadcast|managed|object-thread/` | Group `{scope,title,participant_ids,external_key?}`; broadcast/managed `{scope,external_key?}`. A supplied key makes group/broadcast/managed idempotent: an authorized actor re-opens and joins the same conversation (a person with access without belonging does not join, see 5.8.0); no key remains an ad-hoc creation. Object requires object scope. Respective scope config/capability; providers own live membership for every non-direct kind. |
| `GET/PATCH conversations/{id}/config/` | Scope config; `manage_config`. |
| `POST conversations/{id}/archive/` / `preferences/` | `{archived}`; `{muted?,email_enabled?:bool|null,push_enabled?:bool|null}`; current participant. |
| `GET/POST conversations/{id}/messages/?cursor=` | roots ordered chronologically (more modes since 5.8.0); POST `{kind,body?,title?,link_target?,reply_to?,client_request_id?,send_mail?}`; viewer / `can_post`. |
| `POST conversations/{id}/attachments/` | multipart `files[]`, optional body/reply/client id → chat message + attachments; `can_post`. |
| `POST conversations/{id}/polls/` | `{question,options,allow_multiple,client_request_id?}`; `can_post`. |
| `GET/PATCH/DELETE messages/{id}/` | PATCH body/title/link only; DELETE soft delete; viewer then author or `edit_any/delete_any`. |
| `POST messages/{id}/reactions/`, `DELETE messages/{id}/reactions/{emoji}/` | `{emoji}` / aggregate projection; viewer/current participant. |
| `GET messages/{root_id}/thread/?cursor=`, `POST messages/{root_id}/thread/read/` | replies / `{read_at?}` advances own thread receipt; viewer/current participant. |
| `POST conversations/{id}/read/`, `GET messages/{id}/read-status/` | `{read_at?}` (server clamps) / `{all_read,delivered_count,recipient_detail?}`; detail requires `read_receipt_detail`, never direct. |
| `POST polls/{id}/vote/`, `POST polls/{id}/close/` | `{option_ids}` / current poll; participant/open poll, then author or moderator to close. |
| `GET attachments/{id}/` / `thumbnail/`; `GET unread-count/` | authenticated decrypt-and-stream / `{unread_count,by_conversation}` (`?exclude_muted=true&exclude_archived=true` since 5.8.0). |
| `GET conversations/{id}/`, `GET conversations/{id}/participants/`, `GET conversations/{id}/announcement-mail/` | 5.8.0, see below. |

Inaccessible objects are 404; capability failure is 403. Polls are immutable except vote/close; messages cannot alter sender/conversation/kind/reply/attachments.

## Tenant resolution and deletion semantics (operator decisions, 2026-07-31, MSG-2 chunk-3 review)

Two questions this design left open surfaced during MSG-2 chunk 3 and are resolved here. Both are binding.

**1. `app_key` is never client-supplied.** No request body, query parameter or header carries `app_key`; a client-supplied value is ignored, never cross-checked-and-trusted. The tenant is resolved server-side:

- **Scope given** (container or object): `app` is derived from the `MessagingScope` row. This is the only authority.
- **Scope omitted** (global): resolved from the `MessagingApp` registry. Exactly one active registration → that app. More than one → **fail closed** (400/409, "global-scope conversation requires an explicit scope in a multi-app deployment"). Zero → the same fail-closed error as an unregistered app.

The resolution lives in one registry-level function. It cannot go through `MessagingPolicy`, which is registered *per* `app_key` and so cannot resolve one. This encodes the actual deployment topology — `MESSAGING_KEYRINGS` is a per-deployment setting and each consuming app is its own Django project and database, so a deployment holds one app — while keeping the schema's multi-tenancy honest: the ambiguous case is a server-side configuration error, not a client-supplied trust input. Binding a tenant to user identity (a `User`↔`MessagingApp` membership dimension) is the correct answer *if* one deployment ever holds two tenants; it is deliberately not built now (YAGNI guardrail, §Open design risks in the roadmap), and this function is the seam where it would land. A test must assert that a supplied `app_key` has no effect.

**Clarification (2026-07-31, MSG-2b):** cross-app participant lookup stays forbidden, but the mechanism is `MessagingPolicy.can_open_direct(actor, target, scope)` — nothing else. An earlier wording here ("the target user is validated against the resolved tenant") was read as licence for a core-level check that the target already has a `ConversationParticipant` row in the resolved app; that is wrong on both sides. It **blocks legitimate first contact** (a DM can then only be continued, never started), and it is **not a real boundary** either, since any user acquires such a row after a single conversation. The core owns tenant resolution and self-DM rejection; who may be addressed inside a resolved tenant is an app decision, and `can_open_direct` is where the design already puts it. `open_direct` calls it before any row is created.

**2. Soft delete clears content.** `soft_delete_message` blanks `body`, `title` and `link_target` in addition to setting `deleted_at`/`deleted_by` — jg's precedent. Deletion is irreversible and deleted content is unreadable even through break-glass. The alternative (retain ciphertext, never serialize it) would preserve a moderation/evidence path, but no retention or evidence requirement is recorded anywhere, so it would be an unrequested privacy liability. The `message_deleted` realtime frame carries `message_id`, `deleted_at` and `deleted_by` only — never content; broadcasting the decrypted body at the moment of deletion is the exact failure this rules out.

## A deleted account (5.10.0, DCM-AUTH-19)

Whoever deletes an account (the person, the administration, a script), the messaging keeps what is
not the person's alone and never keeps the name. Migration `0004`: `Conversation.user_low` and
`user_high` are `SET_NULL`, the check `msg_direct_has_canonical_pair` is dropped, the unique
constraint `msg_direct_app_scope_pair_uniq` stays (two chats of the same two living people stay
impossible, also at the same moment; a side that is NULL never collides). Existing chats are
unchanged. Forward-only once the first account with a private chat has been deleted.

- **Private chat:** stays with the other person as the chat of a deleted account, with its history.
  `other_user_id` and `other_user` are empty as for an unknown person; the conversation carries
  `other_user_deleted: true` (the key is absent otherwise). The remaining person keeps reading,
  read state (`read/`, thread read), archive and preferences. Nobody can write: sending a message,
  an answer, files or a poll, voting, closing a poll, reacting and editing a message are `403
  {"code": "Messaging.ACCOUNT_DELETED"}` (`can_post`, `can_announce`, `can_create_poll` are false);
  deleting one's own message still works. The chat is not continued by a new account of
  the same person: `open_direct` with that account opens a new chat.
- **Both accounts deleted:** the chat is deleted with its messages (the second deletion does it, also
  when both are deleted in one operation), and the files attached to them are removed from storage
  after the commit.
- **Groups and other chats:** the messages stay; `sender` and `sender_id` are null.
- **The mark:** a message of a deleted account has `sender_deleted: true` (also in `quote`,
  `last_message` and `latest_announcement`); the key is absent otherwise, and absent on a system
  message, which has no sender of its own. Reactions, votes, read marks and members of the deleted
  account are deleted with it, so no copy of the name remains in any answer; text others wrote is not
  changed.
- **Older screens** read `sender` null and `other_user` null as for an unknown person; the new keys
  are additional.

## Poll read contract and conversation preview (design amendment, 2026-07-31, MSG-2c)

A gap in the original design, found by the post-MSG-3 audit: this document specified how to **create**,
**vote on** and **close** a poll, and never how to **read** one. No GET, no serialized question, options
or results. MSG-2 implemented the spec faithfully — `ConversationPollView` returns `{id, message_id,
closed_at}` and nothing else — so a poll is unrenderable, and MSG-3's `PollCard` was built against
fields no endpoint produces. Likewise `serialize_conversation` returns `last_message_at` but no
`last_message`, so a conversation list can order by recency but cannot show a preview. Both are closed
here.

**A poll is read as part of its message, not through its own endpoint.** `serialize_message` embeds a
`poll` object when `kind == "poll"` and omits the key otherwise; a timeline page therefore renders polls
without an N+1 fetch. `POST conversations/{id}/polls/`, `POST polls/{id}/vote/` and `POST polls/{id}/close/`
all return the same projection, so a mutation needs no follow-up read. No standalone `GET polls/{id}/`
is added — nothing needs one.

**The projection is split in two, and the split is load-bearing.** `serialize_poll(poll)` returns the
**viewer-independent** core: `{id, question, allow_multiple, closed_at, created_by_id, options: [{id,
text, order, vote_count, voters}]}`. `question` and `option.text` are decrypted under the app ring for
authorized participants, exactly like message bodies. Only REST call sites, which know the requesting
user, add the **viewer-specific** `voted_option_ids`.

This is not a stylistic choice. `serialize_message` is embedded verbatim into the `message` and
`message_edited` frames (`realtime.py`), computed once and fanned out identically to every recipient —
so anything `serialize_message` embeds is, by construction, broadcast to all viewers. If the poll embed
carried `voted_option_ids`, those two already-shipped frames would start leaking one viewer's vote to
everyone, and would violate the viewer-independence rule stated below. **`serialize_message` embeds the
core projection only; `voted_option_ids` is never reachable through a realtime frame.**

**Voter identity is visible to participants in every conversation kind, including `direct`.**
`option.voters` carries participant **user ids** — never names; dcm exposes `sender_id` and not a
display name elsewhere, and resolving identity is the host's job.

An earlier draft of this amendment omitted `voters` for direct conversations "per the DM carve-out".
That was wrong twice over and is corrected here. First, it protected nothing: a direct conversation has
exactly two participants, so a viewer subtracting their own vote from each `vote_count` recovers the
other's vote exactly. A carve-out that the neighbouring field defeats is worse than none, because it
reads as a guarantee. Second, it misread the carve-out. "DMs never expose recipient detail, including to
moderators" exists to stop a **third party** from seeing who-read-what inside a DM — and a moderator
cannot view a DM at all (`can_view_conversation`, and break-glass is denied outright for `direct`).
Between the two people actually in the conversation there is no third party to protect from. The
carve-out governs moderator reach, not participant-to-participant visibility, and it does not transfer
to polls. The read-receipt rule in §Domain model is unchanged.

**`serialize_conversation` gains `last_message`:** `{id, sender_id, kind, excerpt, created_at}`, or
`null` when the conversation has none. `excerpt` is the decrypted body truncated to a bounded length
(server-owned, not client-negotiable), empty for a soft-deleted message, and for a poll it is the poll
question — that is what makes a "📊 question" preview possible client-side. Decryption cost is real: a
list page decrypts one message per conversation, so the bound matters and the field is not optional
padding.

**Realtime frames carry viewer-independent data only.** A general rule the poll case forced into the
open: one frame payload is fanned out to many recipients, so nothing viewer-specific may ride it.
`poll_updated` carries `serialize_poll`'s core projection and never `voted_option_ids`; a client derives
its own vote state from `voters`, which is why `voters` being present in every conversation kind also
makes the realtime path work without a per-viewer refetch. The same rule governs `read_state` and
`delivered` — aggregate only — and it applies retroactively to `message` and `message_edited`, which
embed `serialize_message` and must therefore never gain a viewer-specific field.

## Thread reply state and managed-conversation identity (design amendment, 2026-07-31, MSG-2d)

Two more read-side gaps, found by MSG-3b when it tried to render against the contract. Both follow the
viewer-independence split established above; neither needs a schema change.

**A thread's reply state is not readable.** `MessageThreadReceipt` is written by
`POST messages/{root_id}/thread/read/` and never read back into any payload, and `serialize_message`
carries no reply count. A client that mounts fresh therefore cannot tell whether a root message has
replies at all, let alone unread ones — it can only discover them by expanding every thread. The
`thread_read_state` frame added in MSG-2c signals a *change* but gives a newly-connected client no
starting point. `serialize_message` gains two **viewer-independent** fields: `reply_count` and
`last_reply_at` (`null` when there are none). **A soft-deleted reply still counts**: deletion clears the
content but keeps the row, and the thread renders it as a tombstone — excluding it would make "3 replies"
expand into four visible items. The count must agree with what the thread shows. The viewer's own receipt, `thread_last_read_at`, is
**viewer-specific and REST-only** — added by the same call sites that add `voted_option_ids`, never
present on a realtime frame. A client shows an unread-replies marker when
`last_reply_at > thread_last_read_at`, and treats a null receipt as "all unread".

**Managed conversations are indistinguishable from each other.** `Conversation.external_key` carries the
app's own identity for a managed or broadcast conversation — jg's `event_all` versus `event_team` — but
`serialize_conversation` omits it, so a client sees only `kind: "managed"` and cannot label or
differentiate the two. `serialize_conversation` gains `external_key` (`null` where the kind does not use
one). It is app-supplied, non-sensitive and already visible to every participant by construction; the
host owns what it means and how to display it, exactly as with `sender_id`.

## Messaging 5.8.0 (DCM-MSG-14)

Everything below is additive: a call without the new parameters answers as in 5.7.0, new fields are added to existing answers, and the frontend 5.8.0 and 5.10.0 works unchanged. Nothing existing (message, chat, receipt) is moved or rewritten. All paths are below `/api/messaging/`. Errors keep the shapes above: an object the person may not read is 404, a missing right is 403, bad input is 400.

### Access rule (one rule for every route and service)

`messaging/access.py` is asked by every way into a chat: messages (list, single, send, edit, delete), thread, files (download, thumbnail, upload), polls, reactions, read and batch read status, config, people, the chat itself. A person has one of four levels in a chat:

| Level | Who | Reads | Writes |
|---|---|---|---|
| member | live participant row (`removed_at` empty) and `can_view_conversation` true | yes | yes, where `can_post` / `moderation_rights` allow |
| guest | no live row, chat **not** direct, `has_access_without_membership` true (the app is not asked `can_view_conversation`) | yes | yes, same rules as a member |
| reader | no live row, `can_view_conversation` true | yes | no |
| nothing | anyone else (also a person who left) | no (404) | no |

`can_post` (per message kind) and `moderation_rights` are still asked for a member and a guest. A reader or a person with nothing who tries to write is refused: 404 on reaction, vote, close, `read/` and `thread/read/`; 403 on sending (message, file, poll). **A chat between two people (`kind` direct) belongs to those two people alone:** the app is never asked `has_access_without_membership`, and anyone who is neither `user_low` nor `user_high` gets nothing, whatever `can_view_conversation` answers. Without `has_access_without_membership` everything is refused as in 5.7.0.

A guest can send, answer, attach files, react, vote, create and close polls, edit and delete (the existing author/`edit_any`/`delete_any` rules) and announce. A guest never becomes a member by this and has no participant row. They get no notification of any kind, no live frame, have nothing unread, and count neither among the readers of a message (`all_read`, `recipient_count`, `read_count`, `recipient_detail`) nor among `member_count`. Opening a chat stores nothing about them and gives no error. Their `POST conversations/{id}/read/` is `204` and stores nothing; `POST messages/{root_id}/thread/read/` is `200 {"last_read_at": null}` and stores nothing. `archive/` and `preferences/` need a live participant row and answer 404 without one. Opening a keyed chat (`external_key`) through `POST conversations/group|broadcast|managed/` adds no participant row for a person who has no live row and access without belonging, whether the call creates the chat or finds it (the app's own participants and the provider's membership are unchanged). A call without a key stays as it is: the creator of an ad-hoc chat joins.

### Reading a chat from its end

`GET conversations/{id}/messages/`. Without any of the parameters below nothing changes: messages that answer nothing, oldest first, `{results, next_cursor}`, `?cursor=` (exclusive), `?limit=` (default 50, 1 to 100).

| Parameter | Meaning |
|---|---|
| `include_replies=true` | answers are included, each at its time; works with and without the parameters below |
| `latest=true` | the newest `limit` messages |
| `before=<cursor>` | the newest `limit` messages strictly older than the cursor |
| `after=<cursor>` | the oldest `limit` messages strictly newer than the cursor |
| `around=<message id>` | the message and its surroundings, at most `limit` in total, the message in the middle; if one side has fewer messages the other side takes the rest |

At most one of `latest`, `before`, `after`, `around` (else 400); none of them together with `cursor` (400). They answer `{results, older_cursor, newer_cursor, has_older, has_newer}`, `results` always oldest first:

- `older_cursor` points before the first message of the page and is null exactly when `has_older` is false. Use it as `before=`.
- `newer_cursor` points after the last message of the page and is set whenever the page has messages, also when `has_newer` is false, so a client can ask later for new ones with `after=`. An empty page agrees with what the next call returns. Empty `after=` page: `has_older` is true only if a message exists strictly before the cursor (what `before=` with that cursor returns), and `older_cursor` is then the given cursor; `newer_cursor` echoes the given cursor. Empty `before=` page: `has_newer` is true only if a message exists strictly after the cursor, and `newer_cursor` is then the given cursor (otherwise null). Without `include_replies=true` all of this counts first messages only.
- `around` with a message of another chat or an unknown id is 404; an answer asked for without `include_replies=true` is 400; a malformed id is 400.
- Cursors are the signed `(created_at, id)` cursors of 5.7.0 (bad cursor: 400). Order and comparison always use both values, so no message is missing or comes twice at a page border, with equal times, or when new messages arrive between two calls.

A client opens a chat with `latest=true&include_replies=true`, reads back with `before=older_cursor` while `has_older`, jumps to a message with `around=`, and catches up with `after=newer_cursor`. A page needs the same number of database calls for 1 and for 100 messages, with answers, quotes, reactions, polls and files.

### Answers and quotes

`POST conversations/{id}/messages/` accepts `reply_to` of **any** message of the same chat, an answer too (another chat: 400; unknown id: 404). Every message projection (`serialize_message`: REST and the live frames `message` and `message_edited`) carries `quote`: null when the message answers nothing, else

```
{ "id", "deleted", "sender_id", "sender": {"id","display_name"} | null, "kind", "excerpt" }
```

`excerpt` is the beginning of the text, at most `CONVERSATION_EXCERPT_LENGTH` (140) characters; for a poll it is the question. Of a deleted answered message the quote says only that it is deleted: `{id, deleted: true, sender_id: null, sender: null, kind: null, excerpt: ""}` (no sender, no kind, no text, no poll question). The thread addresses (`messages/{root_id}/thread/`, `thread/read/`) and `reply_count` / `last_reply_at` keep their meaning: the direct answers of a message that answers nothing; an answer to an answer has `reply_count` 0 and no thread of its own, it stands in the course of the chat (`include_replies=true`).

### What is one's own

Every REST answer that carries a message (all list modes, thread, single `GET`, send, `PATCH`, attachments, the reaction answer) adds `reactions[i].reacted` (bool) and, for a poll, `poll.voted_option_ids` (list of strings), next to the existing `thread_last_read_at`. Poll answers (`polls/`, `vote/`, `close/`) keep `voted_option_ids`. **Live frames never carry any of them** (`serialize_message`, `serialize_reactions` and `serialize_poll` stay viewer-independent), so the consumer obligation of the Realtime section applies: merge a frame field-wise and keep `reacted`, `voted_option_ids` and `thread_last_read_at`.

### What a chat says about the person who asks

`GET conversations/{id}/` (readable by member, guest and reader; else 404) answers the conversation object of the list plus:

| Field | Meaning |
|---|---|
| `is_member` | the person has a live participant row |
| `member_count` | live participants |
| `can_post`, `can_announce`, `can_create_poll` | the person may write (member or guest) **and** `can_post` answers yes for kind `chat`, `announcement`, `poll` |
| `can_see_read_receipts` | not direct and `read_receipt_detail` in `moderation_rights` |
| `last_read_at` | the member's read mark, null for a non-member |
| `first_unread_message_id` | the oldest message after `last_read_at` (answers included), not deleted, not the person's own; null for a non-member or when nothing is unread |
| `latest_announcement` | `{id, title, excerpt, sender_id, sender, created_at}` of the newest announcement that is not deleted, or null |

Without a participant row `archived_at` is null, `muted` false, `email_enabled` and `push_enabled` null. **A person who may not read the chat** (the create and direct routes do not check reading) gets an answer with no content of it: `last_message`, `latest_announcement`, `first_unread_message_id` and `member_count` are null. `POST conversations/direct/` and `POST conversations/group|broadcast|managed|object-thread/` answer with this same object. **The client decides nothing about rights itself**: it shows what these fields say.

Every conversation object (list rows and the single one) also carries `other_user: {id, display_name}` for a direct chat (null otherwise; never an e-mail address or user name; `display_name` may be null) next to `other_user_id`. List rows still carry `last_message` and `external_key`.

`GET conversations/{id}/participants/` answers `{results: [{id, display_name}]}`: the live participants, ordered by display name then id, narrowed by the app's `visible_participants` (it can only narrow; the core intersects the answer with the live participants). Same read rule as the chat. `recipient_detail` entries of `GET messages/{id}/read-status/` also carry `display_name` (never an address), only for people the app lets this person see; who gets the detail is unchanged (`read_receipt_detail`, never in a direct chat, a guest is not a recipient).

### What a client without membership does itself

A guest (`is_member` false) has no read state and no live channel for the chat. The client therefore: does not call `read/`, `thread/read/`, `archive/` or `preferences/` for it (the first two store nothing, the others are 404); shows no unread number and no "new from here" line (`last_read_at` and `first_unread_message_id` are null); does not expect live frames for the chat and fetches new messages itself with `after=newer_cursor` (on focus, on reconnect, or on a timer), its own sends and reactions coming back in the REST answers; keeps the chat out of the list of "my chats" (the list holds only chats with a participant row) and reaches it by id or by the address the app gives; and does not show the person among the readers.

### Announcement by mail

The author chooses, when writing an announcement, whether it also goes out by mail; the app says whether this is offered and what is chosen at first.

- `GET conversations/{id}/announcement-mail/` answers `{offered, default, recipient_count}`. Only for a person who may announce (`can_announce`), else 403 (an unreadable chat: 404). `offered` false: `default` false, `recipient_count` 0. `recipient_count` is the number of people the mail would go to now, computed by the same function as the stored number. `default` is only reported; the client shows it as the first state of its choice.
- `POST conversations/{id}/messages/` takes `send_mail` (boolean, omitted = false, so clients of 5.7.0 send no mail). `send_mail: true` with a kind other than `announcement`, or where mail is not offered, is 400. Mail is not offered when the policy has no `announcement_mail`, answers None, names no usable level (a text of 1 to 32 characters that equals its own `.strip()`: blank or padded is not usable), or the app has not registered its messaging notification types.
- Every message projection carries `mail_requested` (bool or null) and `mail_recipient_count` (int or null). On an announcement they are set (`mail_requested` false gives count 0); on everything else and on messages written before 5.8.0 they are null.
- Recipients: live participants (muted ones included) whom `resolve_recipients(trigger="message")` returns, without the author, for whom the choice of the person allows e-mail under the level the app names (an address, and their own choice for `(level, email)` in the notification preferences). A participant whose row has `email_enabled` false (their own e-mail switch for this chat) gets no announcement mail; null and true behave as before. In a direct chat only its two people can be recipients, whatever the app names. A person who left gets nothing. The number before sending and the stored number are the same function; `send_message` computes the list once, stores its length as `mail_recipient_count` and sends the mail after commit to that list, without anybody who left or switched the chat's e-mail off in between.
- Delivery: each such person gets one mail under the type `<app_key>.messaging.announcement`; subject is the announcement title without line breaks (the sender's name if there is no title), text is the whole message text; both travel only as transient values, never in the stored content. The usual new-message notification goes to the usual unmuted recipients with push only, so nobody gets two mails. Without `send_mail` the announcement arrives like any message. Sending twice with the same `client_request_id` creates one message and sends one mail per person. Failure of delivery never rolls back the message.

### Links

The notification `link` of bell, push and mail (both types) is, per message, `message_link(conversation=, message=)` of the policy (`message` None means the chat). Only a path that starts with exactly one `/` is used (no `//`, no backslash, no control character); None, anything else or an exception falls back to `/messaging/conversations/<id>/`, which is also the answer of an app that has no `message_link`.

### Put away

- A person: `POST conversations/{id}/archive/` `{archived}` as before; the live frame `conversation_archived` carries `archived` (true: put away, false: brought back) to that person.
- An app: the service `set_conversations_archived(*, conversations, archived=True)` puts chats away for (or brings them back to) every live participant at once (`archived_at` is set for every live row), without a notification. The live frame goes only to the live people the app's policy names, muted ones included (`resolve_live_recipients(..., include_muted=True)`). A chat given twice counts once; an empty input returns 0 without a query. There is no HTTP route for it.
- A new message brings a chat back for everybody but its author, as before.
- `GET unread-count/?exclude_muted=true&exclude_archived=true` leaves muted and put-away chats out of `unread_count` and `by_conversation`; without the parameters the answer is unchanged. Unread are messages not deleted, not the person's own (system messages without a sender count), after `last_read_at`, in chats the person may read by the same rule as the chat list (a chat the app no longer lets them view is not counted).

### List of chats and speed

`GET conversations/?cursor=&limit=` (default and maximum 100) answers `{results, next_cursor}`; `next_cursor` is set when more follow and is a signed position of the last chat (bad cursor: 400). The order is explicit: `last_message_at` descending with chats without a message first, then `created_at` descending, then `id` descending; a chat already listed does not come twice when messages arrive between two pages, but a chat not yet listed that gets a message moves before the cursor and is not on the later pages, so a client refetches the first page when a live `conversation_upsert` arrives. The list, the unread numbers and a page of messages need the same number of database calls for 1 and for 60 (or 130) chats and for 1 and 100 messages: last message, sender, counterpart name and the person's own participant row are loaded for the whole page at once. The app's `viewable_conversation_ids` makes the right check one call per app instead of one per chat; without it the app is asked chat by chat as before, and the direct-chat rule stays in the core in both cases.

### App checklist: what an app answers or registers

All methods are optional and read with `getattr`; an app that has none behaves exactly as with 5.7.0.

| Method / call | Answer | Used for |
|---|---|---|
| `has_access_without_membership(*, actor, conversation) -> bool` | true: `actor` may read and write without belonging | guests; never asked for a direct chat |
| `visible_participants(*, actor, conversation, participants: list) -> Iterable[user]` | the people `actor` may see | `participants/` and `recipient_detail`; can only narrow |
| `announcement_mail(*, actor, conversation) -> AnnouncementMail \| None` | `AnnouncementMail(level: str, default: bool = False)` from `django_core_micha.messaging.policy`; None: not offered | the choice of mail for an announcement; `level` is the notification category whose choice per person decides about e-mail |
| `message_link(*, conversation, message) -> str \| None` | a path of the app (`message` None: the chat) | links of bell, push and mail |
| `viewable_conversation_ids(*, actor, conversations: list) -> Iterable` | the ids of those `conversations` `actor` may read | the list of chats in one call |
| `register_messaging_notification_type(app_key)` in `ready()` | registers `<app_key>.messaging.new_message` and `<app_key>.messaging.announcement` | required for any mail of an announcement |

Also to answer as before: `can_post` for kind `chat`, `announcement`, `poll` (it decides `can_post`, `can_announce` and `can_create_poll` of the chat for members and guests) and `moderation_rights` (`read_receipt_detail` decides `can_see_read_receipts`). An app that wants an announcement level mailed by default declares the pair with `notifications.prefs.declare_channel_default(level, "email", settings_url=...)` (an e-mail pair must name the settings page); a person's own choice always wins. `set_conversations_archived(*, conversations, archived=True)` is a service of the core the app calls.

## Realtime

Every frame is `{envelope:'messaging',type,event_id,app_key,conversation_id,occurred_at,...}` and is emitted only to live policy-resolved users. `conversation_archived` carries `{archived: bool}` (true: put away, false: brought back) and goes to the one person who did it, or to every live person of the chat when the app used `set_conversations_archived`. Frames go only to live participants: a person without a participant row gets none and has to ask REST (see [What a client without membership does itself](#what-a-client-without-membership-does-itself)). Frames: `conversation_upsert`, `conversation_archived`, `message`, `message_edited`, `message_deleted`, `attachment_ready`, `reaction`, `poll_updated`, `delivered`, `read_state`, `thread_read_state`, `participant_changed`. **`attachment_ready` is reserved and deliberately unemitted (2026-07-31):** v1 has no scanner and the attachment pipeline validates, re-encodes and persists synchronously, so there is no asynchronous "ready" moment to signal. It stays in the frame vocabulary for the day a scan hook is installed; until then a client must not wait for it. Message frames carry safe serialization/API attachment URLs; receipt frames carry only aggregate unless permitted, never direct detail. **Consumer obligation — the other half of viewer-independence (added 2026-08-01).** Because a frame
carries no viewer-specific field *by construction*, a client that merges a frame by **replacing** the
cached object silently destroys the viewer-specific state it had learned from REST: `voted_option_ids`,
a reaction's own-`reacted` flags, `thread_last_read_at`. The rule that keeps one viewer's state off
another viewer's wire also guarantees the field is missing from the payload the first viewer receives.
**A frame must therefore be merged field-wise, preserving viewer-specific keys the frame does not
carry — never as a wholesale object replacement.** The same applies to any REST response that is itself
viewer-independent: confirming an optimistic mutation from it must not clear the viewer state the
mutation just established. MSG-3c found three separate live bugs of exactly this shape in ucm
(`poll_updated`, the `reaction` frame, and `toggleReaction`'s REST confirm), which is what promoted this
from an implementation note to a contract obligation on every consumer. All mutations commit before
fan-out; handlers deduplicate `event_id`. Reconnect refetches REST state/cursors. ucm must destructure `const { subscribe } = useRealtime()` and depend on `subscribe`, never the recreated context object.

## Notification contract

Per-app event type registration is `mode='event'`, messaging category, `resolution='user-done'`, eligible/default `[email,push]`, no chip, `feed_visible=False`. `notify()` occurs inside the message transaction/on-commit boundary after live resolution; sender/muted users are excluded. `content` has i18n keys, stable link and non-sensitive IDs only; sender/title/body excerpt/poll text/filename live exclusively in `transient=`. Existing dedup is `(type,notifiable)`: notifiable is message/poll, never recipient/plaintext.

| Event | channels | persistent | feed | safe contract |
|---|---|---|---|---|
| New chat/announcement/poll/attachment message | email,push | yes: one `Notification` + recipient/delivery rows | no | message dedup, sensitive preview transient |
| Announcement written with `send_mail` (5.8.0) | email under the type `<app_key>.messaging.announcement`; the usual notification above carries push only | yes | no | title and text transient only; see [Announcement by mail](#announcement-by-mail) |
| edit/delete; reaction; poll vote/close; delivery/read; archive/membership | none | no | n/a | realtime only; later alert needs a new type/design |

Delivery failure cannot roll back the durable message. The `link` of a notification (bell, push and mail) is the address the app names with `message_link`, or `/messaging/conversations/<id>/` when it names none (see [Links](#links)). A person without a participant row (access without belonging) never gets a notification of any kind.

## Attachments

Use `validators.upload.validate_upload` magic-byte validation. Accept PDF, OOXML (`docx/xlsx/pptx`), ODF (`odt/ods/odp`), legacy Office only with reliable signature, PNG/JPEG/GIF/WebP; reject MIME mismatch, archives, executables, HTML/SVG and unknown bytes. Limit is 25 MiB/file (policy may lower only). Images decode, EXIF-strip, safe re-encode and thumbnail before encryption. Other files are `attachment` download-only with `nosniff`; no foreign inline rendering.

**Container-format caveat (MSG-2 pre-check):** OOXML and ODF files are themselves ZIP containers — the same leading magic bytes as a generic ZIP archive that this allowlist must reject. `validators.upload.validate_upload` currently ships only an `IMAGE_DEFAULT_MIMES` default; an Office/PDF allowlist is new caller-supplied config, not an existing capability. Before MSG-2 relies on `filetype`-based detection for OOXML/ODF, confirm it actually distinguishes them from a bare ZIP (e.g. via internal member inspection — `word/`/`xl/`/`ppt/` entries for OOXML, the `mimetype` entry for ODF), not just the outer container signature. If `filetype`'s built-in detectors do not cover this reliably, `validate_upload` needs an explicit content-aware check for these types before archives can be safely rejected without also rejecting legitimate Office files.

Define, but do not install, `MessagingScanHook.scan(*, app_key, attachment_id, plaintext_path, declared_type) -> ScanResult`. It runs after validation before persistence when present; v1 has no scanner/queue and accepted files are `unscanned`.

**Legacy Office (MSG-2 chunk-4 implementation note, 2026-07-31):** the shipped `ALLOWED_MIMES` allowlist omits legacy binary Office (`.doc`/`.xls`/`.ppt`) entirely — only PDF, OOXML, ODF and the four raster image types are accepted. The chunk-0 pre-check only verified `filetype`'s content-aware detection for OOXML/ODF-vs-ZIP; it never established a "reliable signature" path for the legacy binary formats this section's first paragraph names as in-scope ("legacy Office only with reliable signature"). Rather than add unverified detection under the wire, the implementation narrowed to the formats with confirmed reliable detection — the security-conservative direction, and probably the right call, but an undocumented deviation until this note. If legacy Office support is wanted, it needs its own signature-verification pass before being added to the allowlist.

## Volume, retention and operations

NOTIF-20/21's no-schedule decision was valid at low volume but no longer holds: 100 active users × 10 posts/day × 12 recipients = **12,000 recipient rows/day** (360k/month) and up to 720k delivery rows/month; a stress-case 500 active users × 50 posts/day × 50 recipients is **1,250,000/day** (37.5m/month). MSG-2 adds `notify(expires_at=...)`; `messaging.new_message` uses 30-day TTL for notification/delivery/recipient projections, never messages. Production janitor scheduling is a deploy gate for the **first production consumer** (MSG-5/jg after the 2026-07-31 re-ordering; formerly MSG-4), not dcm code. **CI-5 closed 2026-07-31:** `scheduled_commands` now covers `main-prod` and the nightly cron is verified executing there, so the scheduler prerequisite for the first consumer adoption is met — what remains is declaring `prune_notifications` in the consuming app's `project.yaml infra.scheduled_commands`, which no app does today. Monitor created/expired rows and >48h janitor lag.

## ucm surface

MSG-3 provides `MessagingProvider`, API adapter, normalized cache and `ConversationList`, `Thread`, `Composer`, `ReadTicks`, `ReactionBar`, `PollCard`, `AttachmentList`, config/preferences and conversation launchers. Host apps supply routing/display/scope pickers, not a forked state machine. The composer writes optimistic `client_request_id` rows, reconciles REST/WS confirmation and shows retry/error without duplicates. Thread history uses opaque cursors with infinite reverse scroll; reconnect refetches current list/thread/unread. Offline drafts may persist locally but send requires REST. Labels/status/validation ship de/en/fr.

## Paper tests

### jg shape

Event maps to container scope; event-scoped direct remains a direct pair under that scope. Group/broadcast map directly. `event_all`/`event_team` map to managed external keys and signal-triggered provider reconciliation. Event-manager rights map to moderation/config capabilities. Chat/announcement/poll/system, replies, reactions, votes/close, mute/unread, aggregate read and moderator detail all map directly; DM detail remains prohibited. Images keep normalize/EXIF-strip/encrypt/auth-stream. Sending resolves current recipients, excludes sender/muted users and uses the exact email/push, no-chip, feed-hidden `notify(transient=...)` recipe. No jg feature is lost.

### spesix shape

Expense claim `EC-42` is an object scope; its provider derives claimant, approver and finance reviewer and reconciles on assignment/status changes. Its object thread permits only policy-authorized viewing/posting; an encrypted receipt attachment is validated/streamed and alerts eligible unmuted non-senders. The same app opens a global DM (no scope) and an authorised global broadcast. All three ride identical REST and `messaging` frames. This is an assumption pending confirmation.

## Go / no-go

Before Gate #1 the operator must confirm: concrete expense-claim model/content type; participant rule and update triggers; moderation/broadcast roles; that MSG-4 ships object threads, global DMs and broadcast; timeline and volume. Any change returns to the operator. No confirmation: shelf/block MSG-1 and leave MSG-2–4 planned (or drop only by operator decision).

**Update (operator, 2026-07-31):** this gate no longer blocks MSG-2/3 — the platform is built consumer-agnostic; jg-ferien is the first intended beneficiary (MSG-5). The confirmations above become the entry gate of MSG-4 whenever spesix adoption is picked up.

## Phase C and release plan

Phase C maps Event→container, pairs→scoped direct, group/broadcast→same kinds, event_all/team→managed keys. Preserve IDs/times/deletes/replies/receipts/reactions/polls; decrypt under retained jg ring and re-encrypt text/blobs under jg's dcm ring; cut over only after parity/count/decrypt reconciliation. Sketch only.

Phase B needs 10–14 chunks: MSG-2 4–5 (registry/keyrings/models; hooks/services; REST/WS; attachments/TTL); MSG-3 3–5 (provider/cache; list/thread pagination; composer/attachments; reactions/polls/ticks/preferences; i18n/PWA); MSG-4 3–4 (spesix provider/object scope; surfaces/notify; rollout scheduler). Staged commits and small sibling contract fixes are in-scope. For each release chunk: publish from main, independently live-check registry, then bump exact consumer pin and redeploy. Per-chunk scoped tests; assembled WO affected-area test gate plus one independent review, or explicitly staged independent reviews NOTIF-7-style. The first consumer adoption (MSG-5/jg per the 2026-07-31 re-ordering; MSG-4/spesix when demand materialises) requires published MSG-2 then MSG-3, its entry gate, and production janitor resolution.
