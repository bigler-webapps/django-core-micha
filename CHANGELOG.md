# Changelog

## 5.20.0 - 2027-01-01

- DCM-BILL-47 (online payment, shipping and VAT for shop orders). Added: the opt-in module `django_core_micha.shop` (app label `dcm_shop`, works without the billing app). An app starts the payment of its own order through BCO, is told once when it is paid, ended, refunded or disputed, and can calculate shipping and included VAT. New public endpoints `GET shop/payments/<reference>/` and `POST shop/payments/<reference>/cancel/` (only with the module, limited per visitor), the command `shop_sync_payments` (every five minutes), the system checks `dcm_shop.E001` to `E003` and the settings `DCM_SHOP_REACTIONS`, `DCM_SHOP_RETURN_CONTEXT` and `DCM_SHOP_TEST_TRANSPORT`. New migration `dcm_shop.0001_initial` in the apps that switch the module on; apps that do not notice nothing. The connection settings are those of the existing connection to BCO; BCO needs BCO-BILL-16. No new dependency. See `docs/design/shop.md`.

## 5.19.1 - 2026-12-31

- DCM-CHAT-31 (chat tools with optional fields on OpenAI models). Fixed: the `openai_api` route sent every tool as a strict function, so a tool with an optional field was refused. A tool is now sent as strict only when its `input_schema` meets the strict rules (the root is an object, every object at every depth has `additionalProperties: false` and lists all its properties in `required`, and only constructs the check knows are used); every other tool is sent with `strict: false` and its schema unchanged. The decision is made per tool. Note: a closed schema that uses a keyword the check does not know (for example `default` or `oneOf`) is now sent as not strict. `response_schema` stays strict; the Anthropic and subscription routes are unchanged. An app may drop a workaround for optional tool fields with this pin.
- DCM-CHAT-36 (failed actions of external assistants in the log). Changed: every failed MCP `tools/call` writes exactly one warning with the action name and the internal error code (`MCP action failed name=... code=...`); for a JSON-RPC error the existing request-error line is that one line and now ends with `name=...`. No arguments, answer, exception text, person or token; a name or code that is not a plain identifier is logged as `<invalid>`. The answer to the client is unchanged.
- DCM-CHAT-18 (chat title when the first answer failed). Fixed: the first turn that completes gives a chat its automatic title, whatever its number; an existing chat that still has the default title gets one with its next completed turn. Later turns do not change it, a chosen title is never replaced, and turns with protected content get no generated title, as before. No migration, no new setting, no new dependency in this release.

## 5.19.0 - 2026-12-31

- DCM-DX-28 (health check on a loaded host). Changed: `healthz` reads the migration files once per process and keeps them; which migrations the database has applied is still read in every check, so a missing migration is reported as before, also when it goes missing while the process runs. A first reading that takes longer than the limit fails only that check and is used by the next one; a failed reading is not kept. What counts as healthy, the answers, the 3 s limit and the 10 s result cache are unchanged. No migration, no new setting, no new dependency.
- DCM-NOTIF-37 (a reminder can say when something takes place). Added: the optional content key `due_kind` next to `due`, in reminder content, message content and the items of `content["email"]["items"]`. With `"event"` the mail shows only the date, with the time if there is one (for example "29. Dezember 2026 um 14:05 Uhr"), in de, en and fr. Without it, and with any other value, "Fällig am", "Due on" and "Échéance le" stay as before. The text of push messages is unchanged. No migration, no new setting, no new dependency.
- DCM-AUTH-16 (errors of fields named `message`, `code`, `params` or `i18nKey`). Fixed: the shared exception handler reports a refused field with one of these names (a list of errors, or the errors of a sub-form) with this name in `field` and its own code and message, instead of taking the whole form for one error object. A finished error object with plain `code`, `message`, `i18nKey` and an object as `params` gives the same answer as before; answers for 401, 403 and 429 are unchanged. Apps that carry their own copy of the handler for this can drop it with this pin.

## 5.18.0 - 2026-12-31

- DCM-CHAT-32 (continuing a chat after an excerpt release ends). Changed: API and subscription chats silently keep earlier questions and masked answers in context when the app refuses an earlier excerpt. The new turn drops that release and its name restoration. A fresh disclosure still needs permission throughout the turn. Failed checks, changed masking profiles and unverifiable protected inputs still stop the turn. No migration, no new setting, no new dependency.

## 5.17.0 - 2026-12-29

- DCM-AUTH-26 (security mails in the look of the account mails). Changed: every app's security mails change with this version. The twelve notices of a change (password changed, set, reset; e-mail address changed, removed; Google or Microsoft connected, disconnected; authenticator app switched on, switched off; passkey added, removed; new recovery codes) are written by the core, in de (du, Swiss spelling), fr (tu) and en, in the language of the account (another language gets English, as the other account mails). They go out in the coloured layout of the account mails with a plain-text part that says the same. Subject, head and text name the app (`PROJECT_NAME`) and carry no bracket prefix; each says what changed, when (date and time in `TIME_ZONE`) and what to do if it was not the person. The provider is named (Google, Microsoft), a changed address shows the old and the new one, a removed address the removed one. No IP address, no browser string, no link. `PROJECT_NAME`, `NOTIFICATION_EMAIL_ACCENT` and `NOTIFICATION_EMAIL_LOGO_URL` decide how they look. Also: every other library mail sent through `CoreAccountAdapter` (and a notice of a later library version that the core has no text for) keeps the library's text but names the app instead of the site record (`current_site.name`, the prefix of the subject, and the domain from `PUBLIC_ORIGIN` when set; an explicit `ACCOUNT_EMAIL_SUBJECT_PREFIX` still wins); `CoreMFAAdapter` uses the app name as name of a new passkey and as issuer of a new authenticator app (the domain of a passkey is unchanged; entries already saved are not renamed). Unchanged: which events send a notice and to which address (a changed address still goes to the old one), `ACCOUNT_EMAIL_NOTIFICATIONS`, the sender, a failing notice never stops the change and logs no address, the confirmation code mail, overrides of the adapter in apps. No migration, no new setting, no new dependency.

## 5.16.0 - 2026-12-28

- Confirming again before a change that can take over an account. Changed: adding, removing and choosing an e-mail address, setting a first password, and connecting and disconnecting Google or Microsoft need a confirmation that is at most five minutes old (`ACCOUNT_REAUTHENTICATION_REQUIRED = True`, timeout 300 s, in the shared settings, so every app has it). Without it nothing changes and the answer is the `401` of allauth with the ways this account can confirm in `data.flows` (an empty list for an account with none); a fresh sign-in is not a confirmation. One confirmation counts for all of these and for passkeys and two-step settings, which needed it before. Ways to confirm: the password; a code by mail to a confirmed address of the account; a passkey, the authenticator app or a recovery code; an account without a password uses the code, a passkey or the app. A refused change is never run later: the classic pages under `/api/accounts/` no longer keep a refused POST or a pending provider connection in the session to run it after the next confirmation (the core drops the stored entry before the library's `resume_request`); the person does the change again after confirming. The code has six digits, is valid for 10 minutes, takes five wrong tries, also for requests at the same moment (every comparison takes one try first, atomically, in the cache and outside the session; action `reauthentication_code_try`, a keyed hash of the account and the code as key, `LOGIN_BY_CODE_MAX_ATTEMPTS` per `LOGIN_BY_CODE_TIMEOUT`; beyond it the code is refused without being compared, the right one too; one place for the headless route and the classic form; within one cache, a per-process cache counts per process), and ends with the address (removed or unconfirmed); at most five codes per hour go to an address and five per account, counted once per code for every route that sends one, resending included (action `reauthentication_code`, `5/h/key`, consumed with the address and with a key of the account; the limit is part of the core in `auth/reauthentication.py`, always on, also in local environments and when an app sets its own `ACCOUNT_RATE_LIMITS` or `False`, and not an entry of `ACCOUNT_RATE_LIMITS`; `429` beyond; the library's own `request_login_code` is unchanged). The mail is written like the other account mails of the core, in de, en and fr, names the app, has no link and says what to do if the person did not ask for it. Added: `GET /api/users/reauthentication/` for the signed-in person: `204` with a confirmation that still counts, otherwise the same `401`; it changes nothing and does not extend a confirmation. The `401` of removing a passkey now lists the real ways of the account instead of the password only. Unchanged: deleting the own account, changing an existing password, the links for invitation, password reset and recovery, signing in (also a first sign-in with Google), what administrators do with other accounts, the own address is not changeable through `users/<id>/` or `users/current/`, signing in with a code by mail (stays off). Note: lowest frontend version for this release is `@micha.bigler/ui-core-micha` 5.22.0; with an older one an account without a password can no longer set one and connecting Google or Microsoft fails. An account without a password, without a confirmed address and without a second step cannot confirm; it keeps its sign-in and support helps. Apps with sessions in signed cookies must not use the code by mail (the library keeps the code readable in the session; no app does). See `docs/design/reauthentication.md`. No migration, no new dependency.

## 5.15.4 - 2026-12-28

- DCM-PERF-6 (the signed-in start waits less for the server). Changed: `preferences/channel-matrix/` reads the choices of the person once (three queries, at most five in the view, whether an app declares two pairs or fifty) instead of asking again for every row; every row has the same fields and values. The five levels of precedence are written once (`notifications/prefs.py`, used by `is_channel_enabled` and by the settings page), so the page and the sending of messages cannot differ; the signature of `is_channel_enabled` is unchanged. The user list (`list` of `BaseUserViewSet`) reads the second factors of all listed people with one query; every row has the same `security_state`. The preload is added in `filter_queryset` for the `list` action only, so apps receive it without a change, also when their `get_queryset` ignores the core queryset; an object without preloaded factors is read from the database as before. The own account (`current`), a single person (`retrieve`, `update`), the sign-in and every permission check read the factors fresh; nothing is kept from one request to the next. Fixed: the static file rule also treats a file directly below the static prefix as unchangeable (permanent cache header) when the eight characters at the end of its name contain capital letters and digits but no lower-case letter, such as `index-271YRHRY.js`; before, these got the short cache time. Names without a capital letter in these eight characters, names of digits only and names of capital letters only keep the short cache time. Note: a file with an ordinary name of capital letters and digits directly below the static prefix, such as `Flyer-BERN2027.pdf`, would now get the permanent header and stay old in browsers after a change; no such file exists in the apps today. No migration, no new setting, no new dependency.

## 5.15.3 - 2026-12-28

- DCM-SEC-16 (a recovery request is decided once). Fixed: `approve` and `reject` (routes and the service functions `approve_recovery_request` and `reject_recovery_request`) work only while the request is pending. In every other state (approved, rejected, completed, expired) the answer is `409 {"code": "Auth.RECOVERY_REQUEST_ALREADY_DECIDED", "detail": "..."}`; nothing of the request changes (state, note, who decided, times) and no mail is sent. The decision is one conditional update on the pending state, so of two decisions at the same moment exactly one counts and the other gets the `409`; the mail with the link goes out after the commit, at most once per request. A pending request can still be approved however old it is; the link is valid from the approval. Unchanged: the `403` for missing rights and for the own request comes first; a link that did not arrive is not sent again (the person makes a new request on the sign-in page); the sign-in with the link. No migration, no new setting, no new dependency.

## 5.15.2 - 2026-12-27

- DCM-AUTH-25 (one rule for who sees and decides recovery requests). Changed: the flag `ui_permissions.can_view_support`, reading (`list`, `retrieve`) and deciding (`approve`, `reject`) recovery requests now follow one rule, `permissions.can_view_support(user, request)`: support agents (`profile.is_support_agent`), people at `SUPPORT_ASSIGN_ROLE_LEVEL` (default 3) and superusers. Everybody else gets `403` and a false flag. An administrator whose session does not reach the level of the admin policy gets `403` and a false flag, also as a support agent. Administrators who are no support agents may now read and decide requests. Nobody decides the own request, superusers included: `403 {"code": "Auth.OWN_RECOVERY_REQUEST", "detail": "..."}`; seeing it in the list stays possible. The recovery routes use `IsSupportAgent`; `IsAssignedSupportOrAdmin` stays importable and unchanged (who may manage support agents). A support agent without an administrator role is not bound to the second factor of the admin policy and may now decide requests (before, only read them). Unchanged: who appoints support agents, `recovery-login`, the fields of a request (no token), the link goes only to the mailbox of the locked-out person. No migration, no new setting, no new dependency.

## 5.15.1 - 2026-12-27

- DCM-AUTH-24 (nobody sets the own account inactive). Changed: `PATCH` and `PUT users/{id}/` on the own row are refused with `403 {"code": "Auth.OWN_ACCOUNT_DEACTIVATION", "detail": "..."}` when the value that would be saved makes the account inactive, for every role and for superusers; nothing of the refused request is saved. The decision is taken before the saving step, so an app that replaces `perform_update` is covered. Unchanged: people without user administration keep the `400` with `disallowed_fields`; administrators edit the other fields of their own row, also with `is_active` true; deactivating and reactivating others follows the rank rule. An app may notice: `bigler-consult` answers the own deactivation of the last owner with its own `400`, and `backend/users/test_last_owner.py` expects that; it adapts with its next pin bump. No migration, no new setting, no new dependency.

## 5.15.0 - 2026-12-27

- DCM-BILL-46 (a failed renewal is visible to the app). Added: every entry of `purchases` in `me/` (and the answers of `cancel/` and `resume/`) carries `renewal_failed_at` (ISO timestamp or null, stored from `GET /v1/purchases/` and from the cancel and resume answers, null again when BCO reports null, always null for a token package and for a pending, ended or refunded purchase; a missing or unusable value is null and never invalidates the item, so an older BCO keeps working) and `access_until` (until when the subscription gives access by `services.access_end`, else null; it may lie in the past). Changed: the answer `ended` to the cancellation of a failed renewal is taken over at once (access ends, a new subscription can start, the account deletion is no longer held up). Unchanged: the two days of grace, the state `active` during a failed renewal, access, tokens, team and refund rules. One additive migration: `dcm_billing.0034` (nullable column `renewal_failed_at` on `CentralPurchase`; no data change); apps run `migrate` when they take the version. No new dependency.

## 5.14.0 - 2026-12-26

- DCM-CHAT-53 (a chat on the Claude subscription stays usable after an answer that read protected data). Changed: a chat turn on `claude_cli` now replays earlier turns that are protected only by a tool result or the turn context (they carry release records and no protected input), written on the subscription route or on a paid route; before, the follow-up was refused with `protected_history_unverified`. This reverses, by operator decision of 2026-12-26, the earlier rule that such history is never replayed to the subscription route. The releases of each replayed turn are checked again before anything reaches the CLI, as on the paid routes: a release the app no longer allows, or a changed masking profile, refuses the call with `protected_content_unavailable`. The replayed text is the stored, prepared text, so names stay masked. Unchanged: who may use the route, the per-call evidence, no resumed CLI session, and turns with a protected input stay bound by their selection digest (history with a protected input is still refused where the app no longer declares one). No migration, no new setting, no new dependency.

## 5.13.0 - 2026-12-26

- DCM-AUTH-22 (a person without a running subscription and without an unfinished payment deletes the own account in an app with billing). Changed: the start check `dcm_auth.E002` no longer refuses billing; it is removed. New setting `ACCOUNT_DELETION_SUBSCRIPTION_PATH` (default `None`): the address of the app's subscription page; an app with billing and paid AI (`DCM_AI_PAID`) that switches the function on without a valid one fails the new check `dcm_auth.E005`, a free app without it sends the person to `/`. The core adds the open matters `active_subscription` (a personal or team subscription that is not cancelled, also with an unpaid renewal) and `unfinished_payment` (a purchase the payment service holds as pending, a started checkout that can still be paid) to the app's own, and the texts in de, en and fr to `deleted` and `kept` only where they apply (the date a cancelled subscription would have run, that the people with a seat lose it, how many bought tokens lapse, the own seat, the invoices that stay). A cancelled subscription, left tokens, a trial and a seat do not stand in the way. Before a deletion the payment state of a person who ever started a purchase is asked fresh (once per person in 10 seconds, never while the account row is locked); if the service cannot answer, nothing is deleted (`503 Auth.ACCOUNT_DELETION_CHECK_FAILED`); a person who never bought causes no call. `delete_account(user, *, state_fresh=False)` takes the new keyword. The AI cost records stay without the person and with a new `reference` and `operation_reference` of their own (on every deletion of an account). The seats of a deleted payer's team end with a recorded end of access; invitations to the person's addresses are removed. A purchase state for an account deleted meanwhile is ignored (`AccountGone`, counted `ignored`), and a cancel or resume of such an account answers `purchase_not_found`. A resume stores `CentralPurchase.resume_requested_at` before it calls the payment service; a deletion refuses with `503 Auth.ACCOUNT_DELETION_CHECK_FAILED` while any purchase of the person has such a mark younger than 60 seconds. A successful fresh read is remembered for 10 seconds, so a corrected password or code is not refused. A running AI call of the core (assistant `ModelCall`, dictation, turn settlement, extraction) that is settled or released after the deletion ends quietly (info log, nothing charged); `ai_guard.settle` and `release` still raise `unknown_reservation`. One additive migration: `dcm_billing.0033` (nullable column `resume_requested_at` on `CentralPurchase`; no data change); apps run `migrate` when they take the version. No new dependency. Rollback: an app that switched the function on has to switch it off first, because the old start check refuses it.

## 5.12.3 - 2026-12-25

- DCM-CHAT-52 (a masked chat answer shows the reply, not the raw JSON). Fixed: in a protected turn the text of the after-turn hook was taken only when it was a literal part of the raw answer, so a reply taken out of a JSON answer was dropped as soon as it held a quote, a backslash, a line break or an escaped character, and the raw JSON was stored and shown. The hook text is now also taken when it equals, whole, one top-level string value of the answer parsed as one JSON object. A hook text that is neither a literal part of the answer nor such a value is still dropped, as is a value holding a NUL character or a lone surrogate; known names are masked as before and a protected turn still sends no app frames. No migration, no new setting, no new dependency.

## 5.12.2 - 2026-12-25

- DCM-AUTH-21 (a removed password stays removed). Fixed: the `pre_save` receiver `prevent_password_wipe` restored the old password whenever an account was saved without a usable password, so `set_unusable_password()` followed by `save()` had no effect, also when the sign-in library removed the password of an unconfirmed address. The receiver is removed without replacement; saving an account without a usable password now removes the password. A person with a confirmed address and a password who signs in with Google or Microsoft keeps the password and can use both ways. Matching and connecting of provider sign-ins, settings, existing accounts and data are unchanged. No migration, no new setting, no new dependency.

## 5.12.1 - 2026-12-25

- DCM-CHAT-51 (the Claude subscription route works with the lazy user of the chat socket). Fixed: the route rule read the stored account through the class of the object it was given; the user that channels `AuthMiddlewareStack` puts into `scope["user"]` is a `UserLazyObject`, so every chat turn on `claude_cli` was refused with `protected_content_unavailable`, also for an active superuser. The account is now read through the account class the object reports. Who may use the route is unchanged: an anonymous user, a removed account and a demoted or deactivated one stay refused. No migration, no new setting, no new dependency.

## 5.12.0 - 2026-12-25

- DCM-RCPT-6 (read receipts with Claude again, and keep the consent per provider). One additive migration: `dcm_receipts.0002` (nullable column `providers` on `ReceiptConsent`; no data change, older code runs on the new schema). No new dependency. Contract in `docs/design/receipts.md` (Consent).
- Changed, in every app with receipts: **everyone is asked once more for the consent.** A consent now records the providers it was given for (the ones in `DCM_RECEIPTS_DISCLOSED_PROVIDERS`, or the single `DCM_RECEIPTS_PROVIDER`, at that moment) and counts only while it is active and covers every provider disclosed now. Consents of before carry no provider and cover none: the row and its times stay, `GET consent/` answers `granted: false` and a reading answers `consent_required` (403) before the file is read, until the person turns the switch on again. Background reading that depends on the consent pauses until the person agrees again. If an app later discloses one more provider the person is asked again; with fewer providers the consent stays valid; an invalid list counts as no consent, and granting while it is invalid stores nothing; an unenrolled reader refuses with `provider_unavailable` when `DCM_RECEIPTS_PROVIDER` is not listed. Routes, codes and the fields `granted`, `granted_at`, `revoked_at` are unchanged; a request cannot name providers.
- Changed: `consent.import_consents(pairs, *, source="import", providers=())` takes the providers the imported consents were given for; **an app that replaces or seeds consents in tests or imports passes the providers**, otherwise the consent covers none. Its other rules stay (idempotent, never against a later revocation, never lowers a grant); a call with nothing to import makes no database query; anything but known provider names raises `ValueError`. The audit record of a consent change carries the providers.
- Changed: the Anthropic extraction driver sends `thinking` only when the request carries a non-empty value; an empty one is left out and the model follows its own default (every caller that passes an empty value, not only the receipt reader). A non-empty value is passed on unchanged; `None` is still refused by `ExtractionRequest`. The OpenAI request is unchanged.
- Changed: the default of `DCM_RECEIPTS_MAX_OUTPUT_TOKENS` rises from 4000 to 8000, because thinking counts against the limit. An app that sets the value keeps its own.

## 5.11.0 - 2026-12-25

- DCM-CHAT-50 (dictation in the shared chat: the person speaks, the server returns the text, the person decides what to send). No migration, no new dependency. Off by default: an app that sets nothing sees no change in any answer or behaviour. Contract in `docs/design/assistant-chat.md` (Dictation).
- New: setting `DCM_ASSISTANT_DICTATION = {"provider": "elevenlabs", "api_key_setting": "<NAME OF THE KEY SETTING>", "model": "scribe_v2"}` (`model` optional). A wrong or incomplete value fails the system check `dcm_assistant.E010`; an empty key (`W010`) or missing `ffmpeg`/`ffprobe` (`W011`) are warnings and make dictation unavailable. The image of an app that uses it needs ffmpeg.
- New: `GET /assistant/status/` carries `dictation: {"available", "provider", "max_seconds": 60}` when the app switched it on (otherwise the key is absent). New route `POST /assistant/chats/{chat_id}/dictation/` (multipart, field `audio`) answers `200 {"text"}`, allowed for the people who may send a message in the chat (404 or 409 `archived` otherwise). At most 60 seconds (+2 tolerance) and 4 MiB, measured from the decoded audio and not from a header; WebM/Ogg with Opus and fragmented MP4 with AAC are accepted. Refusals `dictation_unavailable`, `unsupported_audio`, `audio_too_long`, `audio_too_large`, `no_speech`, `dictation_failed`, `dictation_timeout`, `throttled` (429) and the codes of the guard unchanged.
- Billing: `ai_guard` reserves the measured length on the route `elevenlabs` (purpose `dictation`, the project of the chat as payer) before the one provider call and settles or releases it once; the central configuration must serve and price the route `elevenlabs` per audio second. ElevenLabs receives the recording, the model and fixed recognition parameters, nothing else; no retry. Nothing of the recording or the text is stored, logged or reported.
- New: rate `assistant_dictation` (`120/hour` per person, in `DEFAULT_THROTTLE_RATES` and as fallback when an app's own rates lack it).

## 5.10.0 - 2026-12-25

- DCM-AUTH-19 (a person deletes the own account). One migration: `django_core_micha_messaging.0004` (drops the check `msg_direct_has_canonical_pair`, makes `Conversation.user_low`/`user_high` `SET_NULL`; no data changes, `msg_direct_app_scope_pair_uniq` is unchanged). **Rollback is forward-only (recover with compatible code) as soon as the first account with a private chat has been deleted**, because older code expects two people in a private chat; before that the migration can be reversed. The function itself is off by default; two changes hold in every app, also with it off: the list of accounts refuses one's own row, and a private chat of a deleted account now stays (both below). Contract in `docs/design/account-deletion.md`.
- New: `ACCOUNT_DELETION_ENABLED` (default `False`) and `ACCOUNT_DELETION_POLICY` (dotted path to the app's subclass of `django_core_micha.auth.account_deletion.AccountDeletionPolicy`: `open_matters`, `describe`, `is_impersonating`, optional `delete_own_data`). Switching it on without the part, with a part that does not implement the three methods, in an app with billing (`django_core_micha.billing` installed) or without `django_core_micha.auditlog` fails the system checks `dcm_auth.E001`, `dcm_auth.E002`, `dcm_auth.E003`, `dcm_auth.E004` at the start.
- New routes of `BaseUserViewSet`: `GET users/current/account-deletion/` (what is open, what is deleted and what stays, how this account is confirmed, `available_from` after a new address), `POST users/current/account-deletion/prepare/` (an account without a password asks to confirm by signing in again), `POST users/current/account-deletion/code/` (sends the code by mail) and `POST users/current/account-deletion/` (deletes). `GET`/`PATCH users/current/` carry `account_deletion_offered` (false while off and in a session that may not delete).
- Rules: open matters first (asked when looking and again inside the deleting transaction; a failing check of the app deletes nothing); confirmed at that moment with the password (counted with the library's `reauthenticate` limit) or, for an account without a password, by a new sign-in with a Google or Microsoft account that was already connected or by a passkey, requested with `prepare` and not older than five minutes, for the same account and session, spent by the deletion; in addition, for every deletion, a one-time code by mail (10 minutes, 5 tries, rate limited per account; an account without an address cannot delete itself), because with a live Google or Microsoft session an open device alone would otherwise confirm; refused for 7 days after an address was added to the account (`Auth.ACCOUNT_DELETION_NEW_ADDRESS`); not while somebody looks as another person (`is_impersonating`) nor in a session opened through the help of the support; everything of the person in the core goes in one transaction (or nothing), the audit record `users.user.self_deleted` carries neither name nor address and the model audit writes nothing about the rows that go with the account, the person's other sessions end, and a mail in de, en or fr confirms to the address (its failure changes nothing and logs no address).
- Changed, in every app: nobody deletes the own account through `DELETE users/<id>/` any more, administrators neither (403 `Auth.ACCOUNT_DELETION_USE_OWN_ROUTE`, naming the new route; while the function is off `Auth.ACCOUNT_DELETION_BY_OTHER_ADMIN`). Deleting other people's accounts is unchanged.
- Changed: messaging after an account is deleted, by the person or by the administration. A private chat stays with the other person with its history as the chat of a deleted account: `other_user_deleted: true` on the conversation, `sender_deleted: true` on messages (also quotes, `last_message`, `latest_announcement`), `sender`/`other_user` empty as before; both keys are absent otherwise. Nobody can write in it any more (messages, answers, files, polls, votes, reactions, editing: 403 `Messaging.ACCOUNT_DELETED`); deleting one's own message, reading, read state, archive and preferences work. When both accounts of a private chat are deleted the chat is deleted and its attached files are removed from storage. In groups the messages stay without a name. A new account of the same address starts a new chat.

## 5.9.0 - 2026-12-24

- DCM-AUTH-18 (open an account with Google where registration is open, and say why a sign-in with Google or Microsoft fails). No migration, no new setting. Where an app's registration rules allow open registration, a person can open the account with Google. One change to signing in with Google or Microsoft is listed below. Contract in `docs/design/registration-extension.md`.
- New: opening with Google. Google confirms the address and there is no account: the sign-in returns with `error=signup_available`, until the confirmation no account and no record about the person is created (what Google sent, without the access token unless the project stores tokens, waits in the session; with database sessions that is the session row), and the person confirms on a page of the app (`GET`/`POST /api/auth/browser/v1/auth/provider/signup`, which now answers from the core: CSRF is checked, the body is not used, the rules and the existence of an account are checked again, the number of registrations is limited by the allauth rate `signup`). The account is created with the address Google confirmed (confirmed), first and last name from Google if given and no password; it is connected to Google, gets the new-person mark, the language of the page and the app's `apply_registration_context(user, {})`, and the person is signed in. The rules and hooks are those of the one `BaseUserViewSet` the app mounts; with none, several, or one that overrides `get_registration_request_serializer`, no account is opened (`no_account`). Microsoft opens no account. The started registration counts for 15 minutes and is removed by the confirmation, by any sign-in, by a later provider sign-in, or by the first read after it has expired; otherwise it goes when the session itself expires. A request that is already signed in cannot confirm. It is offered to the browser client only; the provider's access token is not kept in the session unless `SOCIALACCOUNT_STORE_TOKENS` is set.
- New: reasons. A sign-in with a provider that does not end signed in returns with `error=signup_available`, `no_account` (Google confirmed the address, no account, registration not open), `invitation_pending` (the account was invited and never used: the link in the invitation leads in) or `not_connected` (the provider does not confirm the address, or the account's own address is not confirmed). With Microsoft the answer is the same with and without an account. The codes are given for Google and Microsoft only; other providers behave as before. All other failures keep their codes; an older screen shows its general message for any `error`.
- Changed: signing in with Google or Microsoft now reaches an account by its address only if the account has a confirmed `EmailAddress` for that address. This includes accounts that have no `EmailAddress` row at all (for example created with `createsuperuser`, seeds or imports): they are no longer reached by address and need a confirmed address first. It holds for every way of signing in (headless and the classic routes under `/api/accounts/`, login and connect): `InvitationOnlySocialAdapter.authenticate_by_email` returns only the account with the confirmed address (there is at most one, `ACCOUNT_UNIQUE_EMAIL`), and the core's own automatic connection by address connects only when exactly one account carries the address and that address is confirmed. Connections that already exist keep working. A headless sign-in gets `invitation_pending` or `not_connected`; a classic one is not connected. The started registration is kept under a session key of the core, which no allauth page reads.
- New: `has_password` (bool) in `GET`/`PATCH` `users/current/`, in the person's own data only. An account without a password sets its first through «Passwort vergessen» or, signed in, through `account/password/change` without a former password; `account/providers` lists and removes connections and refuses the last one of an account without a password (`no_password`). `django_core_micha.auth.account_password.has_password(user)` is the one rule for "has a password".

## 5.8.0 - 2026-12-24

- DCM-MSG-14 (one calm chat per occasion: the messaging part opens at the end, knows what is one's own, lets the app's people in without belonging, mails an announcement and leads notifications to the app's own addresses). One additive migration: `django_core_micha_messaging.0003` (two nullable columns on `Message`: `mail_requested`, `mail_recipient_count`). Opt-in: a policy without the new methods behaves as before, calls and answers of 5.7.0 keep their meaning, new behaviour comes on request or as additional fields; the frontend 5.8.0 and 5.10.0 works unchanged. Older code runs on the new schema and ignores the new columns. Contract in `docs/design/messaging-platform.md`.
- New: the end first. `GET conversations/{id}/messages/` takes `latest=true`, `before=`, `after=` or `around=<message id>` (at most one) and answers `{results, older_cursor, newer_cursor, has_older, has_newer}`, each page oldest first, with signed `(created_at, id)` cursors: no message is missing or comes twice, also with equal times or new messages in between. `include_replies=true` adds answers at their time; every message gets `quote` (who wrote the answered message, its kind and the beginning of its text; of a deleted one only that it is deleted: no sender, kind or text). Any message of the same chat can be answered, an answer too; `thread/` and `reply_count` keep their meaning (direct answers of a message that answers nothing).
- New: what is one's own. Every REST answer with messages carries `reactions[i].reacted` and, for a poll, `poll.voted_option_ids`; live frames never do.
- New: what one may. `GET conversations/{id}/` answers the conversation with `is_member`, `member_count`, `can_post`, `can_announce`, `can_create_poll`, `can_see_read_receipts`, `last_read_at`, `first_unread_message_id` and `latest_announcement`. Every conversation object carries `other_user: {id, display_name}` for a direct chat (never an address); `other_user_id` stays. `GET conversations/{id}/participants/` answers the names of the people of a chat, narrowed by the app; `recipient_detail` of the read status carries `display_name`.
- New: access without belonging. The app's optional `has_access_without_membership(*, actor, conversation)` lets a person read, write, answer, react, vote, announce and add files in a chat they do not belong to, without a participant row, notification, unread number or place among the readers; their `read/` calls succeed and store nothing. A chat between two people is never opened this way, whatever the app answers. Every route and service asks one rule (`messaging/access.py`). The app's optional `visible_participants` can narrow the list of people.
- New: announcement by mail. The app's optional `announcement_mail(*, actor, conversation)` answers `AnnouncementMail(level, default=False)` (not offered when it answers nothing or the app has not called `register_messaging_notification_type`, which now registers `<app_key>.messaging.announcement` as well; that type sets the new `NotificationType.settings_listed=False` (default True), so it is not a row of the notification settings). `POST conversations/{id}/messages/` takes `send_mail` (default false; true with another kind or where mail is not offered is 400). Each other member the app names gets the announcement once by mail with title and text under `level`, also if the chat is muted for them; their own choice against mails of that level, or against e-mail for the chat (`email_enabled` false), counts; a chat between two people goes to those two alone; the usual notification then carries push only, so nobody gets two mails. A message sent twice with the same `client_request_id` sends one mail. The message keeps `mail_requested` and `mail_recipient_count`; `GET conversations/{id}/announcement-mail/` answers `{offered, default, recipient_count}` before sending (403 for a person who may not announce).
- New: links. The app's optional `message_link(*, conversation, message)` (`message` None means the chat) names the path of a chat or message in its own address space; bell, push and mail use it. Anything that is not a path starting with exactly one `/`, an error or no method keeps `/messaging/conversations/<id>/`.
- New: put away. `set_conversations_archived(*, conversations, archived=True)` puts chats away for (or brings them back to) all their people at once, without a notice; the live people the app names (muted ones included) get the live frame `conversation_archived` with `archived`. `GET unread-count/` takes `exclude_muted=true` and `exclude_archived=true` and counts only chats the person may read.
- New: speed and pages. The list of chats, its unread numbers and a page of messages need the same number of database calls however many chats and messages there are. `GET conversations/` takes `cursor` and `limit` (default and maximum 100) and answers `next_cursor` when more follow; the order is explicit (`last_message_at` descending with empty chats first, then `created_at` descending, then `id`). The app's optional `viewable_conversation_ids(*, actor, conversations)` answers the list in one call instead of one per chat.

## 5.7.0 - 2026-12-24

- DCM-PWA-1 (the server side of apps that work without a network). One additive migration: `django_core_micha_offline.0001` (two new tables). Opt-in: an app that changes nothing delivers the worker it has today. Older code runs on the new schema; the new tables are then not used. Contract in `docs/design/offline.md`.
- New: the worker. An app includes `path("", include("django_core_micha.offline.urls"))` before its catch-all; the core then answers `/sw.js` with `Content-Type: text/javascript`, `Cache-Control: no-cache, no-store, must-revalidate` and `Service-Worker-Allowed: /`, without sign-in and without a cookie. A missing file is a plain-text 404, never the page of the app.
- New: setting `DCM_OFFLINE_SAVING`: not set delivers `sw.js`, `True` delivers `sw-offline.js`, `False` delivers `sw-offline-off.js` (removes what was saved, keeps push messages; works on devices whose saved app is broken). To switch off, set it to `False`; never remove it. Any other value (for example the string `"false"` from the environment) fails the system check `dcm_offline.E001` and delivers `sw-offline-off.js`, so a mistyped switch-off never leaves saving on.
- New: `django_core_micha.offline.actions.run_action(request, *, target, check, apply)` and `note_change(target)`. A call with `X-Action-Id`, `X-Action-Time` and `X-Device-Time` is applied once (a repeated id changes nothing and gets the same answer, also when two arrive at the same moment) and in order (an older action on a target that changed later is `overtaken`). The app's `check` always runs first; the answer is HTTP 200 with `{"answer": "applied" | "overtaken" | "refused" | "gone", "repeated": bool}`. An `overtaken` action and an ordinary call whose `apply` returns status 400 or higher keep nothing `check` or `apply` wrote. An id repeated for another target is a `400` keyed `X-Action-Id`. Actions older than 30 days are refused without running `check`; device actions are limited per person (scope `device_action`, `600/hour`). `X-Action-Id`, `X-Action-Time` and `X-Device-Time` are added to `CORS_ALLOW_HEADERS`.
- New: command `cleanup_device_actions` (add it to `SCHEDULED_COMMANDS`) deletes rows older than 30 days; safe to run twice. A deleted account takes its rows along. Nothing about an action is written to a log. The check of repeated messages in `messaging` is unchanged.

## 5.6.0 - 2026-12-24

- DCM-ACT-2 (the activity counts people per area and forgets who they were). One additive migration: `activity.0002` (four new tables). Opt-in: a policy without the new methods keeps working for `ping/` and `query/` and is refused by everything new. Older code runs on the new schema; the new tables are then not used. Contract in `docs/design/activity.md`.
- New: an app reports that a signed-in person opened an area (`POST activity/visits/`): person, day, scope and area, once per day, no time of day, duration or address. The app declares its areas and the scopes a visit counts for in its policy (`visit_areas`, `can_record_visit`, `visit_scopes`, `is_impersonating`); anything else is refused and not stored. Calls per person are limited (rate `activity_visit`, `600/hour`).
- New: numbers only, never who. `GET activity/visits/numbers/` (people in the last 7 or 30 days per day, the span before, twelve months with their average, the first day counted), `areas/` (people per area, the most used first), `compare/` (opened and never-opened people for many objects with a fixed number of queries) and `object/` (one object and its areas). Reading needs a right of its own (`can_read_visits`, `readable_visit_objects`, `expected_people`), off unless the policy declares it; a refusal answers 404. Days and months follow `TIME_ZONE`. The core does not hide small numbers.
- New: command `forget_activity_visits` (add it to `SCHEDULED_COMMANDS`). Rows with a person are deleted after three months at the latest (`visit_retention_days` can choose less) once their sums per day and per month are stored; the opening of an object is kept until the policy says it has ended (`ended_objects`), then its two numbers are fixed. Safe to run twice and after missed nights. A deleted account takes its rows along; sums and fixed numbers stay.
- New: `django_core_micha.activity.takeover` (`take_over_openings`, `take_over_final_numbers`) hands over what an app knew before; it does not start the counting over time earlier.
- Outgoing: the former activity is kept in this version and goes with the next major version: table `ActivityBucket`, `POST activity/ping/` and `GET activity/query/` with their answers, the policy methods `can_record_activity` and `can_read_activity`, the command `cleanup_activity_buckets` and the settings `ACTIVITY_RETENTION_DAYS` and `ACTIVITY_HEARTBEAT_MAX_CREDIT_SECONDS`. New code uses `activity/visits/`.

## 5.5.1 - 2026-12-24

- DCM-BILL-45 (the apps fetch their AI configuration once a minute). No migration, no new setting, no step in the app.
- Changed: `sync_ai_policy --watch` waits 60 seconds after every fetch, also after a failed one, instead of 10 seconds; it still fetches at once at its start. An app sees a change of its AI configuration at most about a minute later instead of ten seconds later. The cost report to BCO is unchanged (at the start, then every 55 minutes), as is the sync that a purchase triggers.

## 5.5.0 - 2026-12-23

- DCM-BILL-43 (a subscription for several persons where projects belong to one person). No migration. Opt-in: an app that sets nothing keeps its behaviour.
- New: setting `DCM_BILLING_PROJECTS`, an object of the app (or its dotted path) with `owners(project_refs)` and `people(payer)`; contract in `docs/design/billing.md`. `owners` reads the database only, without external calls or writes. A setting that cannot be loaded fails the new system check `dcm_billing.E007`.
- With the setting: the pool pays exactly in the projects the team's payer owns; stored bindings are kept without effect and binding is refused `projects_follow_owner`. When the app cannot name the owner, the call is refused `project_owner_unavailable` without a charge and `team/sources/` answers 503. A failed protected call passes this code on like the other refusal reasons.
- With the setting: new routes `GET team/people/` and `POST team/seats/` (a seat that is valid at once), `projects_by_owner` in `GET team/`, member names from the app, and seat mails that speak of a seat in a subscription, at most one per payer and person in 24 hours.
- New for every app: `team_service.invite(..., app_sends_message=True)` sends no mail of the core; `team_service.withdraw_by_address(payer, email)` ends a pending invitation by its address. `team_service.source_balances(user, project_refs)` answers several projects at once.
- DCM-BILL-44. Deleting a member preserves settled shared-balance costs in the payer's monthly reports.
  Apply AI policy migration 0012. Calls already deleted cannot be recovered. Older code runs on the new
  schema; the migration itself cannot be reversed once anonymised calls exist.

## 5.4.1 - 2026-12-23

- DCM-PRIV-16 (waiting under load). No migration, no new setting.
- Fixed: a question that waited in the detector's queue behind another one failed after 5 seconds in total, although the detector lets it wait up to 4 seconds and needs 2 to 3 seconds for the search. `DCM_ASSISTANT_MASKING_DETECTOR_TIMEOUT` (default 5) now counts for the search alone, the 4 seconds of the queue come on top; the total limit of 30 seconds stays. A detector that does not answer at all therefore fails after 9 seconds instead of 5.

## 5.4.0 - 2026-12-23

- An app that sells has to declare it with `DCM_AI_PAID = True`; without the declaration it is free, also when BCO serves a catalogue for it.
- DCM-BILL-41 (whether people pay for AI is the app's decision). No migration. `DCM_AI_PAID` is `True` or `False` (default), the same in staging and production, not read from the environment.
- Changed: in a paid app a person of the group `user` pays every AI call with tokens, also while the catalogue is empty (`insufficient_tokens`, never free).
- Changed: in a free app everybody has `access` `active` with source `free` and every declared feature, AI runs up to the group's monthly cap, `me/` lists an empty `catalogue`, `purchase_allowed` is false, `checkout/` and `trial/` are refused, `team/sources/` answers `own_account` and the operator's overview counts every account as `free`. Up to now an app with an empty catalogue left a plain user `read_only` and without features.
- Changed: after a change from paid to free a running subscription is still listed, synchronised and can be cancelled; tokens stay on the account and are not used.
- Changed: in a free app a scheduled cancellation cannot be taken back; `purchases/<id>/resume/` answers 403 `purchase_not_allowed`.
- Changed: the system check `dcm_ai_policy.E002` now refuses a paid app without the billing app (no longer a non-empty catalogue); the new `dcm_ai_policy.E003` refuses a value that is neither true nor false.
- Removed: `ai_policy.app_config.sells()` and `AppConfig.sells()`; `ai_policy.paid_declaration.ai_paid()` answers who sells.
- Tests of an app that rely on paying or buying set `DCM_AI_PAID = True`; `billing.tests.purchase_support.setup_central` sets it.
- DCM-CHAT-49 (AI calls without tools, first answer after a start). No migration.
- Fixed: a chat answer, completion or chat title that offers no tools is no longer refused by Anthropic (400 `tools: Input should be a valid list`). The requests to Anthropic and OpenAI have no `tools` field without tools.
- Changed: a server process (gunicorn, daphne, uvicorn) loads the provider packages of the configured API routes in the background after its start, so that the first answer does not wait for the import. Management commands, among them `runserver`, and tests do not load them.
- Changed: the log line of a failed protected call also names the HTTP status and the exception class.
- DCM-PRIV-16 (remembered masking results, waiting under load). No migration, no new setting.
- Changed: a text that the detector has searched is not sent to it again, for all people, chats and server processes of an app, until the text or the searched types change. The shared cache (`CACHES["default"]`) holds for 7 days the positions and types found, under a fingerprint keyed with `SECRET_KEY`, never the text. A long text is searched and kept in parts. Without the cache the text is searched as before. After a new detector model or core rule, `RESULT_GENERATION` in `assistant/masking_reuse.py` voids all entries. A test of an app that fakes `MaskingDetector.detect` has to clear the cache between tests.
- Changed: when the detector is busy (429), masking waits and asks again within the total limit of 30 seconds instead of failing at once. Other refusals still fail at once.
- Changed: where a text over 1200 characters is split now follows its content, so that unchanged later parts are usually recognised again after a change. Parts can be shorter than before (800 to 1200 characters), so the first search of a long text can take a few more requests.
- DCM-BILL-42 (every app reports its AI costs to BCO). No migration, no new setting, no step in the app.
- New: `sync_ai_policy --watch` of an app with BCO configured sends BCO, at its start and then every 55 minutes, for the current and the previous month the sum in USD per paying account and the part that was free of charge (`PUT /api/app-config/ai-usage/`), with or without the billing app. No names, texts or single calls. A failed report is logged with its status and code and made good by the next one.

## 5.3.1 - 2026-12-22

- DCM-BILL-40 (grace at renewal, restart of a checkout, stuck token holds). No migration.
- Changed: a subscription with status `active` keeps giving access for two days after its `period_end` (access state, plan, features, team, the project's token source, the operator's overview). `cancel_scheduled`, `ended`, `refunded` and trials get no grace. Dates in responses stay the real ones, so `access.ends_at` can lie in the past during the grace.
- Changed: the monthly tokens of an `active` subscription period, personal and team, expire two days after its end.
- Fixed: a subscription checkout in another currency, language or product ends the open one first (`POST /v1/checkouts/expire` of the central service) instead of answering `already_subscribed`. While that end is not confirmed, the answer is `payments_unavailable`; so it is for a pending purchase that no own checkout explains.
- Fixed: a model call reservation left open by a crashed worker is released without a charge, a text call after one hour and a speech call after 24 hours. A late `settle` of such a call charges nothing and returns the released row.

## 5.3.0 - 2026-12-22

- DCM-AUTH-17 (a new account gets the language of the page or the app). No migration.
- Changed: a registration takes the language of the page that asked for the mail (`Accept-Language`: German, French or English). The mail is in it and the account created by its link has it, also when the link is opened elsewhere. The signed link carries it in a new optional field; links already sent stay valid.
- Changed: an account created by an invitation, and its mail, use the app's `LANGUAGE_CODE` instead of the profile default `en`. The core's base settings set `en-us`; an app that wants another language sets `LANGUAGE_CODE`.
- Changed: setting the first password of an account that has never signed in (accepting an invitation) stores the language of that page. Accounts in use keep theirs.
- Without a usable language in the request, a new account gets `LANGUAGE_CODE`, else English. Users without a profile, or with a profile without `language`, are unaffected. A profile that an app creates only after the registration or invitation request is not reached.
- `send_pending_registration_email` and `create_pending_registration_token` take an optional `language`; `get_pending_registration_language` now answers an unknown language with the app's language instead of English. Code that replaces the sender (a test mail capture with `*, email, url`) has to accept `language`.
- Fixed: accepting an invitation sends the "password set" notice, not "password reset".
- Fixed: two uploads of the same file name within one clock tick no longer get the same stored name.

## 5.2.0 - 2026-12-22

- Every app changes its mail look with this version (notification and account mails); set `NOTIFICATION_EMAIL_ACCENT` (colour) and `NOTIFICATION_EMAIL_LOGO_URL` (logo).
- DCM-NOTIF-36 (important and normal messages with one daily mail). One additive migration: `notifications.0013` (nullable `NotificationDelivery.level`).
- Changed: the four account mails say du in German and tu in French, have new subjects and texts, and carry an HTML part. `django_core_micha.emails` re-exports `emails.email_texts`, so both give the same texts. Code that formats the templates itself (`PENDING_REGISTRATION_*`, `INVITE_*`, `RESET_*`, `RECOVERY_*`, also through the package-level names) now has to pass `{project_name}` for every subject and body, `{url}` for every body, `{name}` for the invite, reset and recovery bodies and `{ttl_days}` for the invite body.
- Changed: the daily mail of `send_todo_digests` has a list layout in the recipient's language, and follows the person's choice for the pair and the channel default, not `email_opt_in` alone.
- New, opt-in: declared channel defaults (`prefs.declare_channel_default`), a level per message and reminder (`notify(level=...)`, `TodoSeed.level`), `notify(daily=True)`, push for the important level (`prefs.register_important_level`), delivery hooks on `TodoTypeConfig`, mail parts in `content["email"]`, and `due` / `context` in the feed. See `docs/design/notifications-platform.md`.

## 5.1.4 - 2026-12-22

- DCM-BILL-39 (payment requests to BCO name their client). No migration.
- Fixed: checkout, purchases, cancel and resume are sent with `User-Agent: django-core-micha/billing`. They went out with Python's default client name, which the Cloudflare zone in front of BCO refuses with 403 before the request reaches BCO.

## 5.1.3 - 2026-12-22

- DCM-CHAT-48 (OpenAI requests of the core are not stored). No migration.
- Changed: every OpenAI Responses request of the assistant (chat turns, tool rounds, titles, summaries, completions) and of the document and receipt extraction is sent with `store: false`. It is not a setting; an extraction passthrough that sets `store`, directly or through `extra_body`, is refused. OpenAI's abuse-monitoring logs (up to 30 days) are not affected, and responses stored earlier stay as they are.
- New: `usage_state` (and `usage_state` of the billing `me/` answer) carries `resets_on`, the first day of the next cap month as `YYYY-MM-DD` in the server's `TIME_ZONE`.

## 5.1.2 - 2026-12-22

- DCM-BILL-38 (the shipped test helpers can be imported by an app). Test code only: no product code, no migration.
- Fixed: `assistant.tests.release_support` and `subscription_support` (`FakeCli`) and `billing.tests.central_fakes` and `purchase_support` imported `tests.ai_config_support`, which was not part of the package, so an app got `ModuleNotFoundError`. The module now ships as `django_core_micha.ai_policy.tests.ai_config_support`.

## 5.1.1 - 2026-12-22

- DCM-BILL-37 (three gaps of the 5.x billing core). No migration.
- Fixed: `ai_guard.reserve` with `max_audio_seconds` admits a speech route that has an audio price in the app configuration. Such routes are served under `prices` only and were all refused with `model_not_released`. The cost record of a speech call carries the cost of the pinned price card, or follows the app's own duration tariff where one is configured for the route. A speech route without a price is `unpriced_route`; a language model that is not released stays `model_not_released`.
- Fixed: a protected completion or chat turn that could not be admitted or paid reports the reason (`not_served`, `model_not_released`, `monthly_cap_reached`, `insufficient_tokens`, `unpriced_route`, `accounting_unavailable`, `quota_exceeded`) instead of `protected_content_unavailable`. Every other failure is reported as before.
- New optional setting `DCM_ASSISTANT_SUBSCRIPTION_ALLOWED`, a hook `(user, chat) -> bool` that narrows the Claude subscription route per chat, its turns, title and summary; a refused chat runs on the API route. Without the hook the route behaves as with 5.1.0.

## 5.1.0 - 2026-12-22

- DCM-BILL-36 (the team pool pays the core's own model calls): `complete`, `acomplete` and `extract_document` take an optional `team` (the app's project reference). The new optional setting `DCM_ASSISTANT_BILLING_PROJECT`, a hook `(user, chat) -> str | None`, names the project of a chat for its turns, titles and summaries; a hook that raises or returns another type ends the request with `accounting_unavailable` and no provider call. The turn JSON, `CompletionResult` and `ExtractionResult` carry `pool_fallback` (own tokens paid because the pool could not cover the call). `billing.team_service.source_balance(user, project_ref)` answers like `GET team/sources/`. An app that passes no `team` and sets no hook is charged as with 5.0.0. No migration.

## 5.0.0 - 2026-12-22

Breaking release for app developers. It belongs together with `ui-core-micha` 5.0.0; there is no 4.x release. Pin both together and adapt the app in one step.

- Gone: the revisioned AI policy, the app model catalogue, the direct Stripe path and the delivery protocol, shared chats, in-app code execution, the legacy masking contracts and Context mode. Details below.
- Removed settings: a removed setting that is still set fails a system check that names it (mostly `dcm_ai_policy.E001`). Run `manage.py check` in the deploy pipeline. The names are in the entries below.
- Migrations are forward-only and several delete data: `dcm_ai_policy` 0006 to 0011, `dcm_assistant` 0023 and 0024, `dcm_billing` 0026 to 0032. Back up before upgrading; recover with compatible code, not by migrating back.
- Before upgrading an app: export or purge other users' turns in formerly shared chats, set `privileged` group assignments again, and settle live legacy Stripe subscriptions (the core no longer processes their renewals, cancellations or refunds).

- DCM-CHAT-46 (proposals are the only write path for AI clients): every registered tool declares `ToolSpec.effect`, `read` or `propose`; any other or missing value is refused when the registry loads. The group catalogue fields `kind` and `confirmation` are refused. Grants per MCP connection and per chat hold a set of effects; existing ones behave as `{read}`. The chat grants field `reauthorize_group_ids` is removed. A propose tool refuses arguments that contain a masking placeholder. Migration `dcm_assistant.0023`; contract in `docs/design/assistant-mcp.md` and `assistant-chat.md`.
- DCM-BILL-29 (team billing with one payer): a `team_monthly` purchase makes its buyer the payer; members join by e-mail invitation; one team per person; one token pool per paid period; projects are bound to the team by opaque reference. API under `billing/team/`; the legacy seat routes are gone. Migrations `dcm_billing.0028` and `dcm_ai_policy.0009`.
- DCM-BILL-32 (masking profiles and workloads): the masking profiles are built into the core and `dcm_ai_policy.0008` drops the stored publication. Model calls of app workloads go through `ai_guard`. `extract_document` no longer takes `source_id` and raises `ExtractionDenied` with the guard's code (`monthly_cap_reached`, `insufficient_tokens`) where it used to report `spend_cap_reached`. Removed setting `DCM_RECEIPTS_AI_POLICY_CATALOGUE`.
- DCM-BILL-27 (removals, part of the joint major): the revisioned AI policy path is gone. Removed: `ai_policy.group_authority`, `group_selection`, `access_upgrade` and `access`; the revisioned, applied and acknowledgement parts of `ai_policy.policy` and of `EnrollmentTransport` (only `get_config` remains, see the app configuration sync); `assistant.group_chat_selection` and `group_chat_completion` with the group branches of the assistant views, catalogue, completion, title and turns. The assistant runs its app-owned catalogue; the provider account id still maps to the app's credential setting through `DCM_AI_POLICY_SOURCES` (`ai_policy.resolver.source_config`, `credential_setting`).
- Removed: `billing.central_token_prices` and the `sync_ai_prices` command, `billing.fx.accept_fx_snapshot`, `billing.effective.store_billing_snapshot`, `BillingRuleSnapshot`, `billing.offer_catalogue.accept_validated_catalogue_snapshot`, `billing.services.settle_ai_usage` and `require_ai_usage_adapter`. `ai_prices` reads the price card of the current app configuration state (`ai_policy.ai_guard.price_card`). Migration `dcm_billing.0026` drops `CentralTokenPricePolicy` and `BillingRuleSnapshot`; forward-only.
- Behaviour: `billing.effective` and `billing.effective_usage` stay; `resolve_effective_billing`, `require_purchase_permission` and `managed_policy` keep their signatures but no longer read central snapshots. The group comes from `ai_policy.groups.group_for` (an active superuser is `operator`; otherwise the stored assignment, else `user`), there are no per-group token or CHF limits, and `purchase_allowed` is true for every non-operator (purchases: see DCM-BILL-28). `BillingRuleSnapshot` and its stored group assignments are dropped by migration `dcm_billing.0026`; existing `privileged` assignments are NOT migrated and must be set again through `PUT api/ai-policy/groups/<user_id>/`. Masking profiles are no longer delivered by the policy path.
- Removed: code execution in the policy (the `code_execution` capability and family block, `verified_execution`). Migration `dcm_ai_policy.0007` drops the `verified_execution` column; forward-only.
- Removed settings `DCM_ASSISTANT_USAGE_HOOK`, `DCM_AI_USAGE_SETTLEMENT_HOOK`, `DCM_BILLING_OPERATOR_ATTESTATION`, `DCM_AI_POLICY_GROUP_ONLY` and `DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT` (their readers went with the revisioned policy path); each one still set fails the system check `dcm_ai_policy.E001`. `extract_document` no longer takes `managed_selection` or `receipt_disclosure`; `acomplete` no longer takes `project`, `policy_revision`, `dispatch_check`, `provider` or `family`; `resolve_workload` no longer takes `provider`, `family`, `workload` or `refresh`, and `local_rows` no longer takes `refresh`, `workload` or `_state`.
- DCM-BILL-31 (removals, part of the joint major): the assistant runs on the central model release and `ai_policy.ai_guard`. Models, efforts and the default model come from the released models of the stored configuration state; an unreleased model is refused with `model_not_released` and an unreleased effort with `invalid_selection`, before any provider call. Every provider request of a turn, a title, a summary or a completion reserves on the guard first and settles (measured usage, or an estimate flagged `usage_estimated`) or releases (nothing reached the provider) after it, under the reference `chat-turn:<turn_id>:<n>` (completions: `<reference>:<n>`); a guard denial reaches the user as its code. A claude-family model runs on the subscription route (`claude_cli`) while the caller is an active superuser, `operator_subscription` is on and `CLAUDE_CODE_OAUTH_TOKEN` is set, otherwise on the API driver of its provider account.
- Removed: the app model catalogue and its readers (`assistant.catalogue`, `assistant.availability`, `assistant.limit`), the endpoints `assistant/limit/` and `assistant/admin/{limit,models}/`, `selection` and `source_id` in the chat JSON, `driver` and `billing_source` in the turn JSON (chat and turn requests accept only `model` and `effort`), `acomplete(entry=, source=, driver=)`, `resolve_workload(rows=, entry=, source=, driver=)` and `ai_policy.resolver.local_rows`, `source_available`, `effective_entry_id`. Removed settings, each one still set fails a system check naming it: `DCM_ASSISTANT_CATALOGUE`, `DCM_ASSISTANT_ENTRY_ALLOWED`, `DCM_ASSISTANT_AVAILABILITY`, `DCM_ASSISTANT_DEFAULT_LEVEL`, `DCM_ASSISTANT_MODEL_LEVELS`, `DCM_ASSISTANT_COST_TO_TOKENS`, `DCM_ASSISTANT_COST_LIMIT`, `DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE`. `DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS` stays as the estimate for a call of unknown usage. The `AssistantConfig` table and `DCM_ASSISTANT_SETTINGS_ADMIN` are no longer read; no migration here. The startup check `dcm_assistant.E003` went with the catalogue. Consumers (ucm chat UI, maana, cockpit) adapt at the joint major.
- DCM-CHAT-47 (removals, part of the joint major): the assistant loses four features and several knobs. Migration `dcm_assistant.0024` is hand-written and forward-only: it drops `AssistantTurn.sender`, `AssistantTurn.operator_route_required`, `AssistantTurn.execution_results` and deletes the `AssistantConfig` table (the `AssistantConfig` app config class in `apps.py` and migration 0006 stay).
- Removed, shared chats: `DCM_ASSISTANT_SHARED_SCOPE` and `hooks.is_shared_scope`. Every chat is private to its owner: another user gets 404 on the REST views, no access on the socket, `PermissionDenied` on the group-grants views and an ended grant on the MCP and subscription paths. Chats that were shared before stay in the database, owned by their creator, and are visible only to that owner. `sender_id` is gone from the turn JSON. The WebSocket group channel only carries the owner's own title frames. Before migrating, apps should export or purge the other users' turns in formerly shared chats: migration 0024 drops `AssistantTurn.sender` irrecoverably, so afterwards no turn can be attributed to its author.
- Removed, masking contracts and Context mode: `assistant.masking_contract`, `DCM_ASSISTANT_MASKING_CONTRACT`, the `legacy` and `field_selection` contracts, the `context` mode (and `route_modes` entries naming it), the `contract` key of `masking_capability_report` and the contract comparison of stored protected turns. Standard masking (`masking_selected`, the detector, `FieldSelection`, `ProtectedCategory`) is the only behaviour; the former default contract `legacy` no longer exists, so an app that relied on it gets Standard masking (a category declared only through legacy markers masks nothing; declare `ProtectedCategory` rules). A workload that still declares the mode `context` is refused (`mode_unsupported`; chat and completion fail closed with `protected_content_unavailable`), never run unmasked. `WorkloadMasking.exclusions_reviewed` stays as an ignored field. `ToolSpec.static_text` and the legacy field markers have no effect. A chat needs a resolved masking capability when protected categories are configured, the protected-input hook returns an input, an offered tool declares `ToolSpec.masking` rules, protected content is present, or the app declares a capability; a completion needs one when protected categories are configured, its prompt carries protected content, or the app declares a capability (a missing capability refuses the call, it never runs unmasked); an app that does none of this keeps its ordinary chats and completions, and protected content on the Claude subscription route without a capability is refused.
- Removed, in-app code execution: `assistant.execution`, `DCM_ASSISTANT_EXECUTION_POLICY`, `DCM_ASSISTANT_EXECUTION_PRICING`, the driver tool, the turn's `execution_results` and the `execution_usd_micros` usage key.
- Removed, operator route hook: `assistant.operator_route`, `DCM_ASSISTANT_OPERATOR_ROUTE` and `AssistantTurn.operator_route_required`. The Claude subscription route (`claude_cli`, `subscription_route`) stays, with its per-call evidence. A superuser who loses the flag during a running turn gets no further provider call: the route decision reads the user from the database on every provider call.
- Removed, dead or merged settings and files: `DCM_ASSISTANT_PROTECTED_TOOL_POLICY`, `assistant.rotation_confirmation` with `DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE` and its start hook, `assistant.protected_context`, `AssistantConfig` and `DCM_ASSISTANT_SETTINGS_ADMIN`. `DCM_ASSISTANT_PROTECTED_DERIVED_TEXT`, `DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS` and `DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT` are not read any more; the values are the constants `DETECTOR_CHUNK_CHARS = 1200` and `DETECTOR_TOTAL_TIMEOUT = 30` in `assistant.masking`.
- Each removed setting still set fails the system check `dcm_ai_policy.E001` (`REMOVED_SETTINGS`); it is enforced only where `manage.py check` runs (put `check` into the deploy pipeline before an app drops its operator-route or settings-admin hook). MCP tools always require a resolved masking capability per workload (breaking for an app that exposed MCP tools without declaring one). Docs `assistant-chat.md`, `assistant-masking.md` and `assistant-mcp.md` describe the remaining behaviour only.

- DCM-BILL-28 (part of the joint major): the central BCO payment path reads purchase state instead of an ordered delivery protocol. It knows `personal_monthly`, `token_package` and a free `trial` (`team_monthly`: see DCM-BILL-29). The catalogue is the `catalogue` field of the app configuration state; entries of other kinds are ignored.
- New: `billing_sync_purchases` (put it into `SCHEDULED_COMMANDS`) fetches `GET /v1/purchases/` and applies each purchase idempotently: a `personal_monthly` purchase grants its tokens once per `period_start` and they expire at `period_end`, a `token_package` grants once and never expires, `refunded` removes the remaining tokens of that purchase, `cancel_scheduled` keeps access until `period_end`, `ended` ends access. Every run also sends the feature declaration with `PUT /api/app-config/features/`. New models `CentralPurchase` and `TrialActivation`; migration `dcm_billing.0027` (hand-written, forward-only) also drops `PaymentDelivery` and `Declaration.central_withdrawal`.
- New setting `DCM_BILLING_FEATURES`: the app's features as a list of `{key, label}`. An entry's `features` replace the plan-to-feature mapping: an active subscription or trial gives the entry's keys that the app still declares; groups `privileged` and `operator` get all declared keys. `effective_usage.managed_policy` and the `effective` block of `billing/me/` act only when a declaration exists; a set but unusable declaration fails the system check `dcm_billing.E006`. A purchase state older than the stored one (`updated_at`) is ignored and a refund is final. `billing_sync_purchases` exits with an error also when the feature declaration did not arrive or an item had an invalid shape.
- App API: `billing/me/` adds `usage_state`, `balance`, `purchases`, `trial`, `catalogue` and `price_card` next to the existing keys; `checkout/` with `product_id` and `currency` (`chf`, `usd`, `eur`) and an optional `locale` (`de`, `en`, `fr`; without it the active language, else `de`: BCO accepts only these three and the core always sends one) answers `{"url", "attempt"}` with the reference of the attempt, as the legacy checkout does (UCM-BILL-15 and MAANA-AI-23 read it; `checkout/attempts/<reference>/` stays the way to see a payment before the next sync run); `expires_at` of the BCO answer may be null (BCO sends null), an attempt without it counts as lapsed 24 hours after its start. A checkout the user left unpaid is repeated with the same `purchase_ref` when product, currency and locale match (BCO holds the purchase `pending` until its session ends and refuses a second reference meanwhile); once BCO refuses that repeat the old attempt is `expired` and a new reference follows; a running `personal_monthly` answers `409 already_subscribed` without a BCO call; the core sends `return_context` `app`, which must be registered in BCO under Verbindungen for each app and environment; `trial/`; `purchases/<id>/cancel/` and `purchases/<id>/resume/` (another user's purchase answers 404, a BCO `409` code passes through). The routes `contracts/`, `withdrawal/` and `portal/` answer 404.
- Removed: `central_sync`, `payment_delivery`, `payment_delivery_refunds`, `central_withdrawal`, `central_object_checkout`, `central_object_delivery`, `central_reconcile`, `published_checkout`, the commands `billing_pull_payments` and `billing_resubmit_withdrawal`, `config.central_payments_enabled`, `object_portal.cancel_object_at_term_end`, the Django views `portal`, `contract_cancel`, `contract_withdraw`, `contracts_list`, `withdrawal_list`, `withdrawal_preview` and `withdrawal_execute`, and the client methods `portal`, `cancel_at_term_end`, `withdraw`, `pull`, `acknowledge`, `expire_checkout`, `checkout_status`. The payment client authenticates with `DCM_AI_POLICY_ENROLLMENT_CREDENTIAL`; the settings `BCO_PAYMENTS_TOKEN` and `DCM_BILLING_PLAN_FEATURES` are removed and, still set, fail the system check `dcm_ai_policy.E001`. For the legacy Stripe path see the DCM-BILL-30 entry below.

- DCM-BILL-30 (removals, part of the joint major): the legacy payment path and the dropped product kinds are gone. The core keeps the configuration state, `ai_guard`, purchase state, `personal_monthly`, `team_monthly`, `token_package`, the free trial and the team with one payer. `docs/design/billing.md` describes the remaining behaviour. Operators and privileged users, who replace the removed operator free access, get `access` = `{status: "active", source: "free", ends_at: null}` from `services.access_state`, `billing/me/` and `operator/accounts/` (counted under `by_source.free` in `operator/overview/`); everybody else follows the purchase rules. The `catalogue` of `billing/me/` carries `max_members` (the team size of a `team_monthly` entry, else null), an addition to DCM-BILL-28.
- BREAKING, removed: the direct Stripe path with its webhook and customer portal, `billing.yaml`, annual plans, installments, subscription schedules, contracts, the published catalogue, team packages and the old team flow (binding request/confirm and revision, per-member ceilings, `billing.team_billing`), object subscriptions, operator free access (with its `operator/accounts/<user_id>/free-access/` route), and declarations, withdrawal, annual term reminders and termination (with the public and operator declaration routes). Removed commands: `billing_check`, `billing_check_catalogue`, `billing_sync_plans`, `billing_reconcile`, `billing_grant_free_access`, `billing_revoke_free_access`, `billing_issue_installments`, `billing_process_declarations` and `billing_resolve_declaration`. Removed helper: `services.tokens_for(rate_name, units)` with the token rates of `billing.yaml`.
- BREAKING, app API: `me/` no longer returns `plans`, `subscription`, `team`, `seat`, `tokens.pool`, `team_billing`, `team_subscription` or `contract`; it carries `access`, `tokens`, `usage_state`, `balance`, `purchases`, `trial`, `catalogue`, `price_card` and, when features are declared, `effective`. `checkout/` reads only `product_id`, `currency` and `locale`: `plan_key` answers `400 plan_key_not_supported`, a missing product `400 product_id_required`, and contextual checkout is gone. `operator/overview/` returns `app`, `month`, `accounts` (`active` and `by_source` with `subscription` per product id, `team` and `trial`), `tokens` and `ai_cost`; its subscription, team package, token package, refund and declaration figures are gone. `operator/accounts/` rows are `user_id`, `email`, `name`, `access`, `plan_key` (the product id), `term_ends_at` and `token_balance`, without `free_access`.
- Behaviour: `access_state` knows the sources `subscription`, `team` and `trial` for everybody but operators and privileged users, who always get `free` (no seat). `effective.plan` no longer falls back to a legacy plan: it is the product id of the subscription, team purchase or trial, else `free`. `ai_guard.reserve(team=...)` accepts only a project reference (`str`) or `None`; the `TeamContext` route is gone.
- Migrations, forward-only: `dcm_billing.0029` DELETES every token account owned by a team package, with its ledger entries, reservations and settlements; `dcm_billing.0030` DROPS the tables and columns of the removed parts with their data; `dcm_ai_policy.0010` releases every guard reservation still open on the removed team route and `dcm_ai_policy.0011` removes the guard mode `team` and `team_reservation_id`; a call in flight on the team route at the upgrade is charged to nobody.
- Removed settings, each one still set fails the system check `dcm_ai_policy.E001`: `DCM_BILLING_FILE`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `DCM_BILLING_AUTOMATIC_TAX`, `DCM_BILLING_SUCCESS_URL`, `DCM_BILLING_CANCEL_URL`, `DCM_BILLING_CHECKOUT_CONTEXTS`, `DCM_BILLING_TEAM_CONTEXT`, `DCM_BILLING_PORTAL_RETURN_URL`, `DCM_BILLING_WITHDRAWAL_ENABLED`, `DCM_BILLING_DECLARATION_CONFIRM_URL`, `DCM_BILLING_CANCELLATION_URL`, `DCM_BILLING_REMINDER_ENABLED` and `DCM_BILLING_REMINDER_LANGUAGE_FALLBACK`.
- DCM-BILL-33 (corrections to the purchase and team code, part of the joint major):
  - After a refund no token of the purchase is spendable, also none a reversed debit or a reversed AI settlement gave back before or after it; portions `reverse_debit` cannot make spendable (refunded, expired, pool of a dissolved team) get an `expiry` ledger row.
  - A purchase item without a valid `updated_at` is invalid. A sync run writes nothing for unchanged purchases, and its queries do not grow with them.
  - The full syncs that `checkout/` and `checkout/attempts/<reference>/` trigger are limited (see DCM-BILL-34).
  - Accepting a team invitation closes the person's other pending invitations of that team; received invitations in `GET team/` carry `period_end`.
  - `access.ends_at` names the end of team access for former members and payers, kept in the new model `TeamAccessEnd` (migration `dcm_billing.0031`).
  - App API, additive only: `purchases[]` rows carry `currency`, `amount_minor` (both null when BCO sends none) and `refunded_at`; `me/` adds `price_card_audio`; `team` of `GET team/` carries `period_end` and, for the payer, `own_name`.
  - New: `POST team/name/` lets the payer name the team; every `name` and `team_name` of the team API shows that name, else the product name. Migration `dcm_billing.0032` adds the nullable price and name columns.
- DCM-BILL-34 (corrections before the joint major, no migration):
  - A credit restored by an AI settlement reversal that holds refunded and kept tokens can be spent and reversed again without losing kept tokens.
  - The repeat of an ended checkout no longer waits for the sync limit of the attempt polls: it syncs under its own limit (once per user and five times per app in 10 seconds; while the cache fails, each process counts for itself). A subscription found paid answers `409 already_subscribed`.
  - A subscription repeat starts no new checkout when the state could not be refreshed (list unavailable or refused, an item of the user not applied, limit reached): `502 payments_unavailable`, the attempt stays `open`. A token package repeat then keeps the old attempt `open`, so polling it still syncs.
  - `POST team/name/` refuses format characters (bidirectional overrides, zero-width characters), line or paragraph separators and other blank characters with `400 invalid_name`.

## 3.87.0

- DCM-DX-32: `run-dev --release` without a tag now resolves the real release tag scheme. With `release_contract: v1` the release build tags the backend image `release-<run id>-<attempt>-<full commit sha>`; bare-SHA tags and `:latest` do not exist, and develop release images are kept 7 days. 3.86.0 resolved bare-SHA tags that the release build does not publish; 3.87.0 corrects it.
- Without a tag run-dev reads `owner/name` from `git remote get-url origin` (https or ssh form; failure: "could not read the origin repository") and makes one call `gh run list -R <owner/name> --workflow release-build.yml --branch develop --event push --limit 10 --json databaseId,attempt,headSha,conclusion` (failure or `gh` missing / not logged in: "could not list the develop release builds (is `gh` installed and logged in?)"). Only runs with conclusion `success` count, newest first. For each run it tries `docker pull` of `release-<run id>-<attempt>-<sha>` for the attempt from the reported value down to 1, prints which run and commit was used, and uses the first that pulls. An unknown tag moves on; any other failure (access, network) stops at once with its named reason. No pullable image fails with "no release image found for the newest develop release builds (develop release images are kept 7 days; the image may have expired, or this Docker login has no read access to the package)"; no successful run at all fails with "no successful develop release build found".
- `--release <tag>` is unchanged: exactly that tag (any full tag such as `release-...`), no search, no `gh` call. The 3.86.0 walk over `git fetch` / `git rev-list` is removed.
- `run-dev --release` publishes the backend on `WEB_PORT` (a generated ports-only compose override after the base file), so the stack is reachable and the readiness check finds the port.
- No migration, no new dependency.

## 3.86.0

- S302: `SafeFileField` / `SafeImageField` store a new upload with the canonical extension of its detected content type (`detect_mime`), never a disagreeing client extension (a PNG named `evil.html` is stored as `evil-<hash>.png`). A matching extension is kept; validation is unchanged and an undetectable type leaves the name as it was. The extension is set before the file is committed to storage. Forward only: existing stored files are not renamed.
- S282: soft-deleting a message (`soft_delete_message`) deletes its attachment rows in the same transaction and its blobs, thumbnails included, on commit (the storage backend is not transactional, so a rollback keeps rows and blobs). The message serializer returns no attachments for a deleted message and the attachment/thumbnail download answers `404`.
- S435 (dcm part): `generate_env.write_env_file` creates the env file with mode `0600` through a temp file in the same directory (`O_EXCL`, explicit mode) and swaps it in with `os.replace`, so the secrets file is never world-readable or half-written. Messages and the exit-on-error behaviour are unchanged.
- DCM-DX-32: `run-dev --release [<tag>]` is an additive opt-in mode that pulls the app's backend image from `ghcr.io/bigler-webapps/<app>-backend` (no tag: the newest develop release; with a tag: exactly that one, no search) and starts the stack from it with the base compose file only: no source mount, no image build, `docker-compose up --no-build`. Release images are tagged with the full commit SHA, so without a tag run-dev runs `git fetch origin develop` (failure: "could not read origin/develop"), walks the newest 10 first-parent commits of `origin/develop` newest first and uses the first SHA that pulls, printing which one; an unknown tag moves on to the next SHA, any other failure (access, network) stops at once with its named reason, and no image among the 10 fails with "no release image found for the newest 10 develop commits". It pulls first, then prints mode, image reference and the pulled digest once. A failed pull stops with a named reason and starts nothing, never falling back to a source build. Optional `--seed COMMAND` (only with `--release`) runs `manage.py COMMAND` in the backend once the stack is up; a failing seed prints a named error and exits 1 without substituting other data. Without `--seed` one INFO line says that no seed was requested and the data is whatever the image/database holds. Needs an existing local Docker login; the normal source mode and the isolated test mode are unchanged.
- No migration, no new dependency.

## 3.85.0

- DCM-CHAT-45: `EnrollmentTransport` now requests Access contract v2 (`X-DCM-Access-Contract-Versions: 1,2` on the policy GET, next to `X-DCM-Operator-Route-Versions: 1,2`), so a BCO that serves Claude-Abo operator grants delivers them to the consumer.
- A stored BCO-UI-26 policy (Access v1, possibly with an `operator_route`) is upgraded in place when the same revision arrives as Access v2: once, only when every other policy field is identical and the stored route matches the v2 operator chat grant (same source and model). The upgrade stores the v2 access, clears `operator_route` and the acknowledgement binding and acknowledges the revision again. There is no downgrade: a v1 state at the same revision after v2 is refused with `conflicting_revision`; any other equal-revision difference still is. A consumer that stored a route no longer stops with `invalid_operator_contract` or `conflicting_revision` on its first v2 refresh.
- No migration, no new dependency.

## 3.84.0

- BREAKING for apps that record activity (S285): `POST activity/ping/` is refused (`404`, nothing written) unless the app registered an `ActivityPolicy` for its `app_key` and that policy implements the new `can_record_activity(*, actor, app_key, content_type, object_id) -> bool` and returns `True` for the user. An unregistered scope, a denying policy and a policy that only has `can_read_activity` all fail closed, and a denial does not confirm whether the scope exists. An app that does not register keeps working but loses presence data until it does. Known consumer: jg-ferien (`app_key` `jg-ferien`, `JgActivityPolicy` has only `can_read_activity`); it must add `can_record_activity` in the same pin bump. No other app in the estate calls the ping.
- Three changes make a call fail that used to succeed (refusal direction): the activity ping (S285, `404`), the passkey delete without recent re-authentication (S278, `401`) and `register_confirm` after a mode switch or with an invalid access code (S300, `400`). No export is removed and no success response changes shape.
- S278 (BREAKING for callers that delete a passkey without a recent re-authentication): `DELETE passkeys/<id>/` removes the authenticator through allauth's `remove_authenticator` flow: it needs a recent re-authentication, sends the `authenticator_removed` signal, cleans up recovery codes when the last factor goes and sends the existing removal mail (once). Without a recent re-authentication the answer is `401` with `{"status": 401, "data": {"flows": [{"id": "reauthenticate"}]}}` (the shape the ui-core-micha `apiClient` reacts to) and nothing is removed.
- S300 (BREAKING for confirmations of tokens issued before a mode switch or with a code that is no longer valid): `register_confirm` re-checks at confirm time that the token's signup mode is still allowed (`400` `Auth.SELF_SIGNUP_DISABLED` otherwise) and, in access-code mode, that the access code is still valid, whether or not `access_code_single_use` is set; single-use codes are consumed there as before. A code is no longer consumed at confirm in a mode that does not use one.
- S298: `assert_all_consumers_secure` reports a `BaseSecureConsumer` subclass whose `connect` (or a base placed ahead of the mixin in the MRO) never delegates to `BaseSecureConsumer.connect`. For such a subclass only an exemption declared on the class itself counts, not an inherited one. The check is static: it flags overrides that never delegate, it cannot prove a delegation is unconditional.
- No migration, no new dependency.

## 3.83.0

- DCM-BILL-24: a team project can bill a duration-priced workload (per audio second, DCM-BILL-23) to its team package. New `billing.team_billing.reserve_team_duration(actor, context, *, reference, purpose, model, max_audio_seconds, ...)` reserves through the same authorisation, team-operation key, `team_operation_conflict` check, member ceiling (`member_limit`) and package-then-account lock order as `reserve_team_cost`; both entry points now share one private body, so token results are unchanged.
- `reserve_team_cost` keeps its token-only contract: a request that carries `max_audio_seconds` or a non-token `unit` is refused with `MeteringError("team_duration_entry_required")` before any access check or ledger effect. A token and a duration reservation cannot reuse one reference (`ai_reservation_reference_reused`, `team_operation_conflict` for another member). Member ceilings count duration and token spend together in CHF.
- Settlement, release and reversal use the existing trusted path (`original_payer(row)` with `settle_ai_duration`, `release_ai_reservation`, `reverse_ai_settlement`) and keep the pinned tariff on retry. A direct `reserve_ai_duration` on a team package is still refused with `team_context_required`. No migration, no new dependency.

## 3.82.0

- S487: team seats become invitations the holder accepts. `POST team/seats/` no longer attaches an account: it creates a pending `TeamSeat` (new field `state`: `pending` or `active`, default `active`; additive migration `0025_team_seat_invitations` that keeps every existing seat active; a pending row always has `active=False`, one pending row per package and user). The owner gets the same `202 {"status":"invited"}` for a registered, an unknown and an unrelated address; an unknown address creates no row and sends no mail, and a malformed address is still `400`. `DELETE team/seats/` answers `200 {"status":"removed"}` in every case (it cancels a pending invitation or deactivates an active seat; the `removed` flag is gone), and `GET team/seats/` lists active seats only. A fixed bilingual notification mail goes to registered holders only, after commit; a delivery failure is logged and never changes the answer.
- New holder endpoints under the billing prefix: `GET team/invitations/` (own pending invitations: `id`, plan, `ends_at`, `payer_name`), `POST team/invitations/<id>/accept/` and `POST team/invitations/<id>/decline/`. Only the invited account can use its invitation (another account gets `404`). Pending invitations do not count against the seat limit; accept checks the running package and the seat limit under a lock (`409 team_ended` / `409 seat_limit`). A declined or cancelled invitation is deleted, so a later invite is not blocked.
- BREAKING for callers of `POST team/seats/` (now `202 {"status":"invited"}` instead of `201 {"user_id"}`) and `DELETE team/seats/` (now `{"status":"removed"}` instead of `{"removed": bool}`); the maana consumer shadows the dcm route with its own endpoint and adopts the invitation flow in MAANA-SEC-4.
- The seat invitation mail is sent detached from the request with a 24 h cooldown per package and address.
- Access state and the operator account list ignore pending invitations (neither an active nor an ended seat); billing and charge paths keep reading active seats only. Consumers that create `TeamSeat(active=True)` rows directly keep working: the new field defaults to `active`.

## 3.81.0

- S497: the declaration acknowledgement mail no longer repeats submitted text. It carries only fixed text, the declaration kind (and the cancellation type) from the fixed mapping, the reference and the receipt time; name, e-mail, contract hint, reason, message and requested end date are gone from the body. Recipient, subject, status and attempt bookkeeping are unchanged.
- S499: `debit_tokens` records which `TokenEntry` rows a debit took and how much from each (new model `TokenDebitSource`, additive migration `0024_token_debit_sources`). `reverse_debit` restores each portion with the expiry of its source; a portion whose source has already expired is recorded with `remaining=0` and never counts in `token_balance`. One source keeps the reference `reversal:{reference}`, several use `reversal-part:{reference}:{source pk}`. A debit without recorded sources still reverses as one permanent adjustment.
- S500: `checkout_attempt` no longer pulls central payments for a `paid`, `failed` or `expired` attempt, and pulls at most once per attempt in 10 seconds for any other (Django cache `add`); when the cache fails it does not pull and answers from the stored state.

## 3.80.0

- A central withdrawal now takes the purchase's remaining grant and purchase tokens out of use in the same transaction that fixes the refund amount, so tokens cannot be spent after the request. A refusal gives exactly those tokens back once on the same entries (original expiry); a confirmed withdrawal finds nothing left to zero and changes no balance twice. The ledger rows are `expiry` rows `whold:...` and `adjustment` rows `wrel:...`; no migration.
- A refused central withdrawal no longer leaves the declaration `accepted` (it becomes `rejected`) and no longer counts as the prior request, so a later withdrawal call makes a new request. `resubmit_refused` re-holds the tokens, returns the declaration to `accepted` and refuses with `withdrawal_already_requested` while another withdrawal request of the contract is open or confirmed. A confirmation prefers an open request over a refused one.

## 3.79.0

- The enrollment transport raises `CostPolicyMissing` (a `RuntimeError`) when BCO answers 404 with the code `cost_policy_missing`, i.e. the Owner has not created a cost policy yet.
- `sync_ai_prices` then exits 0 with an info line and keeps the last snapshot. Every other transport or validation failure is unchanged.

## 3.78.0

- Import central BCO USD token tariffs with `sync_ai_prices`, retaining the last snapshot on invalid or regressed publications. Token pricing and metering prefer central model rates and preserve built-in fallback and application speech tariffs.
- Usage records retain the pricing basis; central metering pins include policy and tariff revisions. Apply the additive billing migration `0023_central_token_prices`.

## 3.77.0

- Reserve and settle duration-priced AI workloads by audio seconds through the existing CHF ledger, with pinned tariffs, bounded charges and observational provider duration. See [billing design](docs/design/billing.md#duration-priced-workloads).
- Cost records and reports include audio seconds; apply the additive migrations through billing 0022.

## 3.76.0

- Apps can opt into managed API chat and completion choices with `DCM_AI_POLICY_GROUP_ONLY` independently of billing activation. The setting defaults to off. Choices expire when the relevant group authority changes. Existing usage limits and purchase permissions still apply.
- Managed API completion rechecks authorization before provider requests. Group-only completion requires a current consent callback and matching workload protection.

## 3.75.0

- Notification types can declare complete email presentation variants selected by the event body key.

## 3.74.0

- Notification types can opt into localized structured email presentation with safe links and an accessible accent, while other notification channels retain their existing payloads.

## 3.73.0

- Apps without project-based chat or billing can opt into managed receipt and bank statement extraction under Access v1 and v2. User, Privileged, Operator and the app must explicitly agree on one OpenAI or Anthropic API source and model. Conflicts stop extraction before dispatch. The option defaults to off. See the [managed AI contract](docs/design/assistant-chat.md#managed-document-extraction).

## 3.72.0

- Published offers use central BCO checkout and verified payment delivery for personal, team and project purchases. Fixed EUR and CHF prices, annual installments, reconciliation, refunds and withdrawal handling keep each effect on the original payer. Legacy checkout stays available for apps outside central mode.
- Managed billing combines group benefits, paid plans and individual allowances. Operator usage is accounted for separately. Purchased tokens stay in the original app after cancellation.
- Managed chat and completion bind model choices to the authorized group and funding route. Subscription grants are checked separately for chat and completion. App masking decisions remain independent. Chats can receive generated titles after the first reply.
- Apply the additive migrations for installed apps through billing 0020, ai_policy 0005 and assistant 0022. Existing team packages start unbound. See [billing](docs/design/billing.md) and [assistant chat](docs/design/assistant-chat.md) for integration and recovery guidance.

- Add an app-attested team billing context, per-member term ceilings, isolated reservations and revisioned package bindings. Central team checkout uses the authorized team UUID. Existing consumers retain their legacy checkout and account views.

## 3.71.0

- Additive, two changes. No major release, no billing activation and no consumer pin bump.
- **Claude subscription route under `modes` (DCM-PRIV-14).** Chat and one-shot completion can carry protected content on `claude_cli` under `DCM_ASSISTANT_MASKING_CONTRACT = "modes"`, in Standard or Context, each workload opting in on its own and off by default. A workload names `claude_cli` in `WorkloadMasking.routes` and sets the new `subscription_support=1`; `route_modes` gives one route a mode other than the workload default. Declarations made before 3.71.0 keep exactly their earlier routes, so upgrading adopts nothing. Each call needs current evidence from `DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE(user, workload, chat)` (a `SubscriptionEvidence` for the authenticated Operator and a personal workspace the user owns; team, shared, delegated or foreign chats are refused), rechecked before every disclosure, bridge tool call, repair round and returned answer; the chat's owner and scope are read fresh at each check, the grant is checked once more immediately before the prompt is written, protected inputs are bound to the evidence `revision` and turns made protected only by a tool result or context are not replayed to this route. Context completion requires the whole prompt to be one `ProtectedPayload`. A CLI session is never resumed or kept on this route, repair rebuilds the prepared prompt, stderr is logged by size only, and history written under another mode or route is refused. No paid retry, reroute, extra usage or credit debit. Rollback: remove `claude_cli` from `routes`. See docs/design/assistant-masking.md.
- **Billing delta since 3.70.0 (DCM-BILL-18, now on main).** Migration `billing/0010_ai_metering` (additive; no down migration): `TokenAccount.fractional_carry_pico`, immutable `FxRateSnapshot`, `AIReservation`, `AISettlement`, `AISettlementReversal`. New services for exact CHF metering (`reserve_ai_cost`, `settle_ai_reservation`, `release_ai_reservation`, `reconcile_ai_reservations`, `reverse_ai_settlement`, `ai_balance`, `accept_fx_snapshot`, `audit_ai_metering`, `repair_ai_carry`); inert until an app calls them. Upgrade: run `migrate` for the billing app (apps that install `django_core_micha.billing`); abort adoption before the first dependent write by not calling the new functions; afterwards correct forward, never rewrite history. Behaviour change in existing code: `debit_tokens` now also respects open AI holds and the fractional carry (visible only for accounts that have either) and `reverse_debit` refuses an AI settlement debit (`use_reverse_ai_settlement`). `record_ai_call` and the app settlement hook are unchanged. See docs/design/billing.md.

## 3.70.0

- Additive: opt-in `modes` masking contract (`DCM_ASSISTANT_MASKING_CONTRACT = "modes"`) with Standard (opt-in, default) and Context (opt-out) modes per workload (chat, MCP; one-shot completion supports Standard only). Trusted server code declares a `MaskingCapability` (`DCM_ASSISTANT_MASKING_CAPABILITY`, `WorkloadMasking`) and (optionally per route via `WorkloadMasking.routes`) and can inspect it with `masking_capability_report`; revocation is checked on every dispatch and continuation. Standard keeps the field selection semantics: an empty selection needs no profile and makes no detector call, typed rules replace values directly, mandatory `free_text` reaches the detector. Context additionally detects all other eligible text (chat messages, plain context, tool output, MCP content and sources) unless app code excludes a reviewed path (`ProtectedCategory.exclusions`, `ProtectedPayload.exclusions`, `ProtectedInputSpec.exclude_message/exclude_context`, `FieldSelection.exclude_content/exclude_sources`); an exclusion overlapping a mandatory rule is invalid. Protected history is bound to mode, schema and exclusions, so a rollback or a changed declaration refuses old history. `legacy` and `field_selection` are unchanged, so upgrading the pin alone adopts nothing and old clients keep their behaviour. No migrations. See docs/design/assistant-masking.md and assistant-mcp.md.

## 3.69.0

- Additive: opt-in field selection contract for assistant masking (`DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"`). Apps declare which fields are replaced directly (no detector call) and which free-text strings go to the detector, for chat payloads, the protected input message and MCP content and citations (`ProtectedInputSpec.message_kind`, `ProtectedPayload.rules`, `ToolSpec.masking` with `FieldSelection`). Undeclared data passes unchanged with zero detector calls; protected-input replay is bound to the selection. The legacy contract stays the default and is unchanged, so upgrading the pin alone keeps existing protection. No migrations. See docs/design/assistant-masking.md and assistant-mcp.md.

## 3.68.0

- Batch structured masking detector input, skip canonical UUIDs and mask MCP JSON results as structured values with tool-declared static text. No migrations.

## 3.67.0

- Bound image attachment dimensions, pixel count and size before decoding.
- Answer password reset requests alike for known and unknown addresses, send mail in the background and apply the `password_reset` throttle scope.
- Hide missing configuration key names from anonymous `healthz` responses and cache the result for 10 seconds while retaining the version.
- Extend `redact_pii` coverage to the `django_core_micha` logger tree and `uvicorn.access`. No migrations.

## 3.66.2

- Preserve declared static text across both protected-context masking passes while masking the remaining context. No migrations.

## 3.66.1

- The MCP consent payload carries each read group's `object_scope`, so the consent page can place scoped groups under their scope. No migrations.

## 3.66.0

- Add app-declared static text and bounded overlapping detector requests for long protected strings. No migrations.

## 3.65.0

- Additive: retain ops delivery result lines containing the rendered commit identifier, while continuing to accept the previous format. No migrations.

## 3.63.0

- Additive: MCP client compatibility. The transport answers with and without the trailing slash; protected-resource and authorization-server metadata are served at the root, resource/issuer-suffixed and issuer-relative well-known paths (other well-known paths stay 404); the `resource` parameter is accepted with or without the slash and the token audience stays canonical; static clients may declare `redirect_uri_patterns` (https origin and `/`-terminated prefix plus exactly one `[A-Za-z0-9_-]{1,128}` segment, at most 10) for per-connector callbacks such as ChatGPT's, and the code stays bound to the exact callback; MCP views answer JSON only. No migrations. See docs/design/assistant-mcp.md.

## 3.62.0

- Additive: object scopes for assistant group grants. A group catalogue may declare app-owned object scopes (up to 10, each with up to 500 objects) and reference one from a read group; chats and MCP connections store per scope `all` or an explicit object list. Chat tools, the turn context (`allowed_objects`) and MCP actions receive the effective selection, resolved fail-closed. Adds migrations `0019` and `0020`; catalogues without scopes behave as before. See docs/design/assistant-chat.md and assistant-mcp.md.

## 3.61.0

- Add an optional reusable text prefix to structured extraction requests, with provider cache usage accounting and conservative budget reservations. Existing calls remain compatible; see docs/design/structured-extraction.md.

## 3.60.1

- Require Stripe secrets outside local and test only when billing has an available plan or its configuration cannot be loaded.

## 3.60.0

- Additive: in-stack scheduler, started as its own service with `python -m django_core_micha.scheduler` (no `INSTALLED_APPS` entry, no migration, inert until a stack runs it). It runs only the commands the app lists in its Django setting `SCHEDULED_COMMANDS`, e.g. `["send_digest", "poll_mailbox@15m"]` (`name` daily at 04:00 UTC, `name@<N>m` every N minutes, N at least 5 and dividing 1440); a malformed setting runs nothing and reports `config_invalid`. One PostgreSQL advisory lock per `SCHEDULER_APP_NAME` keeps replicas and overlapping redeploys from running a command twice, and a slot is recorded as started before its command runs, so a slot runs at most once even if the holder dies mid-run (the heartbeat then stays failed until the next slot succeeds). After an outage only the current slot runs, once, late; a new command waits for its next slot. It writes one heartbeat `scheduled-<app>.json` (result_version 1) to `SCHEDULER_STATE_DIR`, worst latest result over the commands, refreshed every 30 seconds.

## 3.59.0

- Add shared spreadsheet-safe CSV values and literal XLSX cell writing.

## 3.58.0

- Billing webhooks reject requests when the Stripe webhook secret is missing. Billing system checks require both Stripe secrets outside local and test environments, including when `ENV_TYPE` is unset.

## 3.57.0

- Additive: managed AI policy accepts operator route contract v2 next to v1. A v2 route is `{source_id, model_id, provider, family}` and may name a configured source that is not the ordinary row of that provider and family; the ordinary policy and default stay separate. The enrollment GET advertises `X-DCM-Operator-Route-Versions: 1,2`, a v2 revision is acknowledged with `operator_contract_version: 2` only after commit, and `operator_chat_route()` also returns `model_id`. v1 behaviour is unchanged. Recovery: to remove an active override, publish `route: null` and verify the disabled revision is applied in every replica before reintroducing consumers that only know v1.
- Additive: opt-in shared Assistant dispatch hook `DCM_ASSISTANT_OPERATOR_ROUTE(chat, user)` returning `None` or `OperatorRouteGrant(revision, required=True)`. A granted turn runs on the applied operator route, is rechecked before each provider round, and a required route that is missing, stale, revoked or unavailable fails with `operator_route_unavailable` instead of using any other provider. Summaries of a routed chat run on the same route. Apps without the hook keep the existing behaviour. Migration `0018_operator_route_grant` adds one boolean to `AssistantTurn` and is backward compatible.

## 3.56.0

- Behaviour change for consumers: DRF throttles that use the stock `BaseThrottle.get_ident` (`AnonRateThrottle`, `UserRateThrottle` for anonymous requests, `ScopedRateThrottle`, own `SimpleRateThrottle` subclasses) now identify the client by `resolve_client_ip` (`CF-Connecting-IP`, else `REMOTE_ADDR`) instead of the sender-controlled `X-Forwarded-For`. `CoreAuthConfig.ready()` applies this process-wide, so apps need only the pin bump: no settings, middleware or throttle-class edits. Throttles that override `get_ident` keep their own identity; rates and scopes are unchanged.

## 3.55.0

- Confirm detector credential rotations from serving processes using the optional runtime challenge.

## 3.54.1

- Mount MCP and discovery routes only when MCP is enabled.

## 3.54.0

- Revalidate app-owned tool result references before provider replay and CLI session resume.

## 3.53.0

- Add server-required protected chat input with authenticated masked replay and fail-closed legacy history handling.

## 3.52.0

- Add an opt-in HTTPS MCP adapter with OAuth discovery, browser consent, scoped read-action grants and protected output masking. See `docs/design/assistant-mcp.md` for app and browser integration.
- Close single-use isolated test-management instances: closing revokes adapter-owned access and reports the instance as pending disposal; disposal provides separate completion evidence.

## 3.51.0

- Apply versioned operator chat routes and acknowledge the exact applied route policy revision.

## 3.50.0

- Apply versioned masking profiles before protected OpenAI and Anthropic assistant requests. Applications can bind structured or plain-text payloads to an existing release and display eligible names to currently authorised chat recipients.

## 3.49.1

- Restore lookup-time authorization for ordinary assistant tools and Claude CLI sessions.

## 3.49.0

- Add opt-in provider-boundary reauthorization for protected assistant tool results.

## 3.48.3

- DCM-CHAT-25: AI policy enrollment requests identify the shared-core client with a fixed User-Agent.

## 3.48.2

- DCM-NOTIF-33 fix: `NotificationPushActionToken` now names its (expires_at, consumed_at) index `notif_action_expiry_idx` in the model, matching migration 0012. 3.47.0 and later declared it unnamed, so `makemigrations --check` in consumer apps wanted a `0013_rename_...` migration. No migration is added or needed; a test guards model/migration sync. Intended as 3.47.1, but main was already at 3.48.1, so it ships as 3.48.2.

## 3.48.1

- DCM-DX-18 fix: the persistent relay loop is now shipped from the host as `python -c` and runs on top of the container's own `relay()`, so isolated instances whose app pins an older dcm (no `--persistent` mode) work again; the container-side allow list and size limits stay the enforcing code. Update both global run-dev installations (Python313 and Python314).

## 3.48.0

- DCM-DX-18: the loopback relay of the isolated local test-management instance serves large single-page apps. Up to six long-lived relay processes (`http_relay --persistent`, one framed request at a time each) replace one `docker compose exec` per request; a request waits for a free process, and a process that exits, answers malformed data or exceeds the 150 s bound is replaced with 502 for that request. The per-request validation result is reused for at most 2 s and re-checked right before a request reaches a relay process; a failed validation is never reused. The relay validates the runtime with the bundled snapshot inspection before `READY <port>`, and the launcher waits up to 60 s (was 15 s) for that line. Both global `run-dev` installations (Python313 and Python314) must be updated to take effect, because the relay runs with the interpreter of the `run-dev` process.

## 3.47.0

- DCM-NOTIF-32 adds optional browser-push icon, badge, tag, renotify and localized open/done actions. Done actions carry a one-use, 14-day, recipient- and delivery-bound opaque token and complete through same-origin, session-authenticated CSRF-protected endpoints. The push CSRF endpoint is `GET /api/notifications/push/csrf/`; completion is `POST /api/notifications/push/done/`. Consumers must update their service worker before enabling done actions.

## 3.46.0

- DCM-RCPT-4: the shared receipt reader follows the AI policy route across every provider an app declares as disclosed. The new list setting `DCM_RECEIPTS_DISCLOSED_PROVIDERS` (`openai`, `anthropic`) defaults to the single `DCM_RECEIPTS_PROVIDER`, so existing consumers behave exactly as before. A resolved route outside the declared set, an invalid list or no eligible route is refused with `provider_unavailable` before any provider receives the document; there is no fallback to another provider.

## 3.45.0

- Simplify assistant chat group grants (DCM-CHAT-24) to a live intersection of the chat's enabled groups and the members the app currently declares available; no saved choice enables every read group. Removes capability generations, catalogue activation, the baseline and authorization-snapshot hook, reauthorization and the provider-continuation revocation added in 3.44.0. Apps need no activation or rollout step; the settings `DCM_ASSISTANT_GROUP_DEPLOYMENT`, `DCM_ASSISTANT_GROUP_GRANT_BASELINE`, `DCM_ASSISTANT_GROUP_AUTHORITATIVE_CATALOGUE` and `DCM_ASSISTANT_LOCK_AUTHORIZATION_SNAPSHOT` are ignored. The grant API stays compatible with ui-core-micha 4.41.0. Migration 0013 converts saved grants to the enabled-group list and drops the activation tables.

## [3.44.0] — 2026-11-26

- DCM-CHAT-23 adds per-chat permission groups with durable catalogue and authorization generations, explicit reauthorization, and conservative provider-context reuse after access changes. Apps must synchronize authorization changes with chat grant saves and activate their catalogue and baseline during rollout.

## [3.43.0] — 2026-11-26

- DCM-BILL-15 adds object-scoped subscriptions, isolated checkout and billing details, contract cancellation and withdrawal, independent token accounting, object access and operator grants. Object plan changes are unavailable; future-period and other-plan invoices are logged for operator resolution and Stripe Sandbox acceptance on Cinevia staging is pending.
- Correct PostgreSQL row locking for billing declarations and AI usage settlement when related records are optional.

## [3.41.4] — 2026-11-22

- DCM-DX-15 reports fixed, redacted categories for isolated container startup and migration failures while preserving generic diagnostics for unknown output.

## [3.41.3] — 2026-11-22

- DCM-DX-17: the isolated local test-management proxy now listens with a backlog of 128 instead of the socketserver default of 5, so a browser's burst of parallel asset requests is no longer refused.

## [3.41.2] — 2026-11-21

- DCM-DX-16 adds the `pgvector` database flavour for isolated local acceptance, using `pgvector/pgvector:pg18` and the PostgreSQL backend with the existing isolation proof checks.
- DCM-CI-3 aligns CI and publish test dependencies by including the `reimbursements` extra.

## [3.41.1] — 2026-11-21

- DCM-NOTIF-30 follow-up: `resolve_channels` now drops an enabled email or push channel the recipient cannot receive on (push without a `PushSubscription`, email without an address), also when the opt-in is on. Before, such a delivery was recorded as sent although nothing was transmitted. In-app channels are unchanged. Apps whose tests opt a user into push without a subscription must create one.

## [3.41.0] — 2026-11-21

- DCM-NOTIF-30 makes notification delivery outcomes real. Email delivery reports `accepted`, `failed`, `not_attempted` or `uncertain` per recipient; `notify` stores that outcome instead of marking every send as sent, and `dispatch_result` exposes it (`dispatch` still returns a boolean). Todo digest claims carry a `claim_token` (migration `0011`) and move through claimed, sending, sent, failed, not_attempted and uncertain; only failed or not-attempted rows retry, `recover_digest_claim` settles a confirmed-dead worker, and the digest body lists only occurrences still eligible after claiming. The canonical inbox pages by a signed keyset cursor, `POST /api/notifications/feed/mark-all-seen/` marks everything seen and returns the reconciled `unread_count` (`capabilities.mark_all_seen` in the feed), and a `notification.inbox_changed` realtime message invalidates open inboxes. `GET`/`PATCH /api/notifications/preferences/channel-matrix/` expose per-category channel choices (inherit, enabled, disabled) for pairs an app declares with `register_editable_channel_pair`. Apps overriding `_send_email` or patching `api.dispatch` must adopt the new return types.

## [3.40.0] — 2026-11-19

- DCM-DX-14 lets the isolated test center's per-request activation check accept `django.contrib.gis.db.backends.postgis` for an instance that declared the `postgis` flavour (DCM-DX-12). The starter writes the flavour into the HMAC-signed per-boot isolation proof after verifying the running database image; the check selects exactly one allowed engine from that proven flavour, never from settings or environment. Plain instances still require `django.db.backends.postgresql`, mismatches fail closed, and proofs and containers from earlier versions stay valid and mean plain.

## [3.39.0] — 2026-11-19

- DCM-DX-13 lets an app's `test-management.consumer.json` declare an optional `build_args` object (at most 8 literal string entries, strict name and value patterns; credential-shaped, `TEST_MANAGEMENT_`, `DOCKER_`, `COMPOSE_` and proxy names are rejected) for the isolated test image build. The Compose backend `build` must carry exactly these literal `args`; with the field, the image name additionally depends on a hash of the arguments. Start, resume, stop and relay verify the declaration against the manifest and the image name. Innoservice and the synthetic fixture cannot declare the field; consumers without it are unchanged.

## [3.38.0] — 2026-11-19

- DCM-DX-12 lets an app's `test-management.consumer.json` declare an optional `database` flavour for the isolated local test center: `postgresql` (default, image `postgres:18`) or `postgis` (image `postgis/postgis:18-3.6`). The declaration, the Compose manifest and the running containers must agree for start, resume, stop and relay. Innoservice and the synthetic fixture stay plain PostgreSQL and cannot declare the field; no other value or image string is accepted. Existing consumers need no change.

## [3.37.0] — 2026-11-19

- DCM-BILL-14 lets an app's `billing.yaml` declare `currency: chf` besides `usd` (anything else is still rejected). The catalogue currency applies to every plan: plan sync, checkout, stored prices, contract summaries, reminders and the public catalogue use it, and a changed catalogue currency creates new price versions in Stripe. `stripe_fingerprint(plan, currency)` now requires the currency (no `usd` default). An invoice that names no currency is recorded in the currency the contract was paid in, else the catalogue currency. dcm never converts amounts; AI cost accounting stays in USD.

## [3.36.0] — 2026-11-19

- DCM-SEC-5 enables allauth security notification emails for account changes by default. Apps start sending these after their next core bump; working mail delivery (`EMAIL_PROVIDER` and its key) is required. Set `ACCOUNT_EMAIL_NOTIFICATIONS = False` to opt out. Delivery failures do not block the account change.

## [3.35.0] — 2026-11-19

- DCM-CHAT-22 refreshes authorized execution datasets after app-tool calls within the same assistant turn for the OpenAI and Anthropic hosted execution adapters, failing closed when access, authorization or the dataset snapshot changes. Supported CSV, JSON and text execution outputs are returned in a bounded, valid form with additive machine-readable truncation metadata (`truncated`, `omitted_bytes`, `truncation_reason`; per execution record `truncation`). An oversized JSON output is reported with `data: null` and truncation metadata. Output CSV is now parsed strictly. Consumers must display the truncation metadata.
- DCM-PERF-5 reduces repeated Docker CLI inspection in the isolated local test relay while keeping per-request validation fail-closed.

## [3.34.0] — 2026-11-19

- DCM-DX-11 adds private, one-time capture and claim of real local password-reset links for owned accounts in active isolated test-management runs. The normal application confirmation flow, password policy, MFA and non-test delivery remain in use.

## [3.32.0] — 2026-11-17

- DCM-CHAT-21 adds stable managed provider/family selections, private source and version resolution, revisioned execution capability evidence, and source-attributed usage with retryable settlement. Managed consumers need a family-aware central policy and app tariff adapter; unmanaged catalogue paths remain available.

## [3.31.0] — 2026-11-17

- DCM-RCPT-3 applies the central standard to enrolled receipt readers. Each deployment publishes the locally eligible document models and selects credentials by source while retaining its existing disclosed provider and receipt safeguards.

## [3.30.0] — 2026-11-17

- DCM-CHAT-20 adds an opt-in managed AI policy app with durable revisions, scoped enrolment, a refresh command and source-aware routing. Managed assistant catalogue, chat, completion and direct workload callers can distinguish accounts that offer the same model. Existing unenrolled applications keep their local catalogue and credentials.

## [3.25.0] — 2026-11-14

### Added

Two changes of `sync-secrets` ship together (the operator must upgrade the globally installed package BEFORE any bare sync:
an older release ignores `only_environments` and would push a restricted secret to every environment).

WM-SEC-10: a per-secret `only_environments: [<GitHub environment names>]` in `secrets.yaml` restricts a secret to the named
GitHub Environments when `sync-secrets` pushes. A secret without the key is pushed everywhere as before; a value that is not a
non-empty list of non-empty strings, or the combination with `target_scope: repo`, is a fatal error before any write.

WM-SEC-30: `sync-secrets` delivers the runtime environment of an app to the servers that ops deploys. An environment is
ops-managed when `webapp-management/ansible/credentials.yml` names the app and the environment (the app checkout sits beside
a `webapp-management` checkout; `WEBAPP_MANAGEMENT_DIR` overrides). For such an environment `sync-secrets` no longer pushes
the runtime secrets to its GitHub Environment (only secrets marked `exclude_from_env` and repository-scoped ones, which CI
still needs, are pushed) and instead runs `webapp-management/ansible/deliver_secrets.py deliver` once per call for all
ops-managed environments of that call: the controller reads Proton, runs `generate-env` with the real values and writes the
file on the server through Ansible (WSL). No restart: the file takes effect when the next deploy recreates the containers.
Environments without an entry in `credentials.yml` behave exactly as before. An ops-managed environment refuses a
`--secret-source` other than Proton, and when the controller configuration cannot be read nothing is pushed.
Migration: none for apps; the operator upgrades the globally installed `django-core-micha` to get the new `sync-secrets`.

## [3.23.1] — 2026-11-08

### Added

Reimbursement workbook rows may include an exact template account category. Existing callers that
omit it retain blank category cells; invalid values are rejected before workbook generation.

## [3.22.1] — 2026-11-06

### Fixed

The privacy choice API's first write now answers with the receipt it just stored (`receipt_state: "present"`, `seq`, the stored
choices). Before, the response was built from the request cookie, which does not exist yet on a browser's first write, so it
reported `unset` and clients that trust the POST response (ui-core-micha 4.32.0+) showed a save failure although the choice was
stored. No API shape or migration change.

## [3.22.0] — 2026-11-06

### Added

An opt-in, app-scoped privacy manifest, browser choice API, server-side purpose grant guard, and bounded evidence pruning command.
Hosts must install `django_core_micha.privacy`, define `DCM_PRIVACY`, and mount its URLs to adopt the module; apps that do not
adopt it keep their existing behavior. Migration: `dcm_privacy 0001`. The new `prune_privacy_evidence` command is not scheduled
by this release.

## [3.21.1] — 2026-11-05

### Fixed

DCM-BILL-9 (the DCM-BILL-8 closing-review follow-ups). No behaviour change for apps without a `contract:` block, except the
Stripe webhook fixes below. No migration, no new setting.

- The `refund.failed` webhook stored `refund.failed` as the error code while the fresh-key retry looks for `refund_failed`, so a
  provider-failed refund was never retried with a fresh row and key. The webhook now writes `refund_failed`; rows written by 3.21.0
  with the old code are retried the same way. A replayed failed event no longer revives a row that was already replaced.
- When `billing_process_declarations` ended a scheduled cancellation before Stripe's `customer.subscription.deleted` webhook, the local
  subscription stayed active. It now ends with the cancellation (`status=canceled`, `ended_at` = the period end); the late webhook
  is idempotent. That webhook also crashed with a `NameError` (missing `Declaration` import) for a contract in
  `cancellation_scheduled`; fixed.
- Refunds made directly in Stripe (no `dcm_refund` metadata) are reconciled into `ContractPayment.refunded_cents` from the
  `charge.refunded` event (`amount_refunded`, minus what our own open refund rows still carry, never lowering the value), so the
  withdrawal preview and the next refund amount follow.
- Resuming a withdrawal (`resume_withdrawals`, and the operator-accepted termination refund) retries a failed refund row with a fresh
  key instead of replaying it.
- The public declaration intake does the same work before the response for every submission: the contract match, the owner link, the
  confirmation token and its mail now run after the response in `finish_public_declaration`. A declaration still `received` after five
  minutes (thread lost to a restart) is finished by `billing_process_declarations`.

## [3.21.0] — 2026-11-04

### Added

DCM-BILL-8 (shared core of maana MAANA-APP-40): contracts, cancellation and withdrawal declarations, a full-refund withdrawal policy
and an annual-to-monthly continuation, all opt-in through a new `contract:` block in `billing.yaml`. Apps without the block answer
exactly as before (`me/` carries no `contract` key; the new endpoints answer 404).

- Models `Contract`, `ContractPayment`, `Declaration`, `Refund` (migration `0004`, which backfills one legacy contract and payment per
  existing purchase).
- Plan kind `continuation`, `continuation:` on annual subscription plans, `available: false` on purchasable plans. A Stripe
  subscription schedule moves the annual subscription to the continuation price (verified in Stripe test mode with Managed Payments);
  a transition guard ends the subscription at the period end instead of renewing annually when no schedule exists.
- Endpoints `contracts/`, `contracts/<reference>/cancel|withdraw/`, `public/declarations/` (anonymous, CSRF, throttled per IP and
  address, no account disclosure), `public/declarations/confirm/`, `operator/declarations/`; overview counts
  `declarations_needing_review` and `refunds_overdue`.
- Commands `billing_process_declarations` (mail retries, schedules, refunds, due cancellations, transition guard, overdue report) and
  `billing_resolve_declaration` (operator decision, including an extraordinary termination with an earlier end and a refund).
- New setting `DCM_BILLING_DECLARATION_CONFIRM_URL` (frontend URL with `{token}` for the owner's confirmation link).

### Fixed

- Subscription purchases stored an empty payment intent with current Stripe API versions (invoices no longer carry
  `payment_intent`), so a subscription withdrawal failed with `payment_reference_missing`; the intent is now read from the invoice's
  `InvoicePayment`.
- A cancelled subscription's end time preferred Stripe's `canceled_at` (the request time) over `ended_at`.
- The legacy withdrawal confirmation mail is marked sent only after the mail backend accepted it.

## [3.20.1] — 2026-11-04

### Fixed

DCM-BILL-7: the shared checkout no longer sends `automatic_tax` by default. Stripe lists `automatic_tax` among the Checkout Session
parameters that are not available with Managed Payments (which computes, collects and remits the tax itself), and the checkout always
sends `managed_payments[enabled]=true`, so the combination may have been rejected by Stripe. `checkout_session_params` now omits the
key; the new setting `DCM_BILLING_AUTOMATIC_TAX` (default `False`) adds `automatic_tax: {"enabled": true}` back for a deployment
without Managed Payments. Managed Payments itself stays always on in this contract. Every other parameter is unchanged.

**Adoption:** a pin bump; no configuration change is needed. An app that relied on automatic tax being requested gets none now, which is
correct with Managed Payments.

## [3.20.0] — 2026-11-03

### Changed (behaviour change for consumers)

DCM-SEC-4: rate limits identify the client by Cloudflare's address, never by a header the sender controls. One resolver,
`django_core_micha.auth.client_ip.resolve_client_ip(request)`, returns the validated, normalised `CF-Connecting-IP`, else the
connection's own `REMOTE_ADDR`, else `None`. `X-Forwarded-For` and `X-Real-IP` are never read.

- **DRF.** New `CoreAnonRateThrottle`, `CoreUserRateThrottle`, `CoreScopedRateThrottle` (`auth/throttles.py`, mixin
  `ClientAddressThrottleMixin`) take the throttle identity from the resolver. `DEFAULT_THROTTLE_CLASSES` in `settings_base.py` and
  dcm's own views (`mfa/support-help`, `recovery-login`, password-reset confirm) use them. Rates are unchanged.
- **allauth.** `CoreAccountAdapter.get_client_ip` returns the same address, so `/ip` rate limits and DRF agree for one request. As in
  allauth's default, an unresolvable address raises `PermissionDenied`.
- **Audit log.** `_client_ip` resolves through the shared resolver and keeps its /24 (IPv4) and /48 (IPv6) truncation. It no longer
  consults `X-Real-IP`.

**Adoption:** a pin bump. An app that overrides `REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"]` or names DRF's stock throttles in its own
views, or has its own webhook throttle, keeps DRF's `X-Forwarded-For` identity until it switches to the `Core*` classes or adds
`ClientAddressThrottleMixin` first in the MRO. Behind Cloudflare nothing else changes; without `CF-Connecting-IP` (local development)
the identity is `REMOTE_ADDR`. The identity is only unforgeable where the origin is reachable through Cloudflare alone; the origins
that answer directly are tracked as S260 (webapp-management, fix WM-SEC-9).

### Fixed

DCM-AUTH-13: the admin MFA gate (`ADMIN_MFA_REQUIRED=True`) works with django-allauth 65.21. allauth 65.21 binds authentication
records to the user and `get_authentication_records(request)` without the user returns nothing, so `session_used_mfa` refused every
staff member and superuser, MFA login or not (a lockout, not a bypass). `session_used_mfa` now passes `request.user` when the reader
accepts a `user` parameter and keeps the request-only call for older allauth; an anonymous or unsaved user counts as no MFA. The
acceptance rule is unchanged (a TOTP or WebAuthn record only). 3.20.0 is the first published release with this fix: the 3.20.0 publish
failed on allauth 65.21.1 before this fix.

## [3.19.1] — 2026-10-25

### Fixed

DCM-CHAT-17: the Claude CLI tool bridge (`assistant/cli_bridge.py`) reads a tool answer until its terminating newline (or the
connection closes) instead of a single socket read, so large tool answers (hundreds of KB) reach the model intact instead of
ending as `tool_unavailable`. Answers above `MAX_ANSWER_BYTES` (1,000,000 bytes, today's cap made explicit) return the distinct
error `tool_answer_too_large`; a truncated answer stays `tool_unavailable`; the 30 s socket timeout is unchanged.

## [3.19.0] — 2026-10-25

### Added

DCM-CHAT-16, four assistant capabilities, all additive. Contract: `docs/design/assistant-chat.md`, section "Period cost limit, model
enablement, estimates, tool steps (DCM-CHAT-16)".

- **Per-user period cost limit.** `DCM_ASSISTANT_COST_LIMIT = {"period": "day"|"month", "usd_micros": n}` (system check
  `dcm_assistant.E002`). Usage is the user's turn costs plus their chats' summary costs in the current period; a turn without reported
  usage counts at its entry's average or `DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS` (default 50000). At the limit a new turn is
  `quota_exceeded`. One-shot completions do not count. `GET /assistant/limit/` for the user; `GET|PATCH /assistant/admin/limit/` for
  admins (stored override).
- **Runtime model enablement.** `GET|PATCH /assistant/admin/models/` switches settings catalogue entries on and off and sets the default.
  Users see only enabled entries; a chat on a disabled entry continues on the default; nothing enabled → status `unavailable` /
  `no_model_enabled`. Admins are decided by `DCM_ASSISTANT_SETTINGS_ADMIN` (default staff or superuser).
- **Estimate.** Catalogue entries carry `average_cost_usd_micros` (30-day mean per answer, null below 10 answers).
- **Tool steps.** Turn JSON carries `tool_steps: [{name, label}]`.

**Adoption:** a pin bump and `migrate dcm_assistant` (`0006_assistant_config`, one new table). Without settings and admin changes the
only visible differences are the two added response fields.

## [3.18.0] — 2026-10-22

### Added

DCM-CHAT-15: structured one-shot completion. `assistant.completion.complete()`/`acomplete()` accept `response_schema`; the result
gains `data` (default `None`, so results without a schema are unchanged). The schema must pass `extraction`'s
`validate_schema` and the completion subset (object root; `type`, `properties`, `required`, `additionalProperties`, `items`,
`enum`, `const`, `anyOf`, `description`, `title`; every object lists all properties in `required`), otherwise
`DriverError("invalid_schema")` before any provider call. `openai_api` and `anthropic_api` use native structured output,
`claude_cli` uses `--json-schema` when the installed CLI offers it and the prompt otherwise; the core validates every answer and
makes up to `max_repair_rounds` repair calls before `invalid_output`. Each call goes through the driver's cost guard; usage is
summed over all calls and recorded once. Contract: `docs/design/assistant-chat.md`. **Adoption:** a pin bump; move schema-typed
one-shot calls from `extraction` to `complete(..., response_schema=...)` where the assistant catalogue fits.

## [3.17.0] — 2026-10-22

3.16.1 was never published (its CI gate stopped on the declared-dependency test, fixed here); this release carries
DCM-PERF-3 together with DCM-PERF-4.

### Added

DCM-PERF-4: `GET /api/bootstrap/` (in `django_core_micha.api_urls`, URL name `dcm-bootstrap`) returns `user`,
`auth_methods`, `notifications` (`feed`, `unread_count`) and `extensions` in one response and sets the CSRF cookie. Each
part comes from the app's own existing endpoint, resolved by URL name (`user-current`, `auth-methods`,
`canonical-notification-feed`, `canonical-notification-unread-count`) and called with the caller's session, so it is
exactly what that endpoint returns, including an app's own override, with that endpoint's own permission and throttle
checks. Anonymous callers (also an inactive account or a login waiting for its second factor) get only `auth_methods`.
A failing part fails the response with its status (`bootstrap_part_failed`, `Retry-After` passed on); a missing route
gives 501 `bootstrap_unavailable`; responses are `no-store`. Apps register start data with
`django_core_micha.bootstrap.register_bootstrap_provider(name, provider)`; a failing provider yields `null` under its
key. Nothing changes for an app that does not call the endpoint. Contract: `docs/design/bootstrap.md`.

### Changed

DCM-PERF-3: content-hashed Vite build outputs are served as immutable. Outside local development `settings_base` sets
`WHITENOISE_IMMUTABLE_FILE_TEST` to `django_core_micha.settings._static_files.immutable_file_test`: WhiteNoise's own
Django-manifest test is kept unchanged, and a file directly in `STATIC_ROOT` named `<name>-<8-character Rollup hash>.<ext>`
(for example `index-jQGc1USQ.js`, `dm-sans-latin-400-normal-CW0RaeGs.woff2`) now gets WhiteNoise's
`max-age=315360000, public, immutable` instead of `max-age=60`. The hash must contain an upper- and a lowercase letter and
must not read as capitalised words, so un-hashed names (`index.html`, `select2-dropdown.css`, `OpenSans-SemiBold.ttf`,
`pdf-template-boho-abstract.png`) and files in subdirectories keep the short lifetime; about one genuine hash in twenty
also keeps it (the safe direction). The local branch is unchanged. **Adoption:** a pin bump; an app that sets its own
`WHITENOISE_IMMUTABLE_FILE_TEST` keeps it. Expected layout: Vite `outDir: build`, `assetsDir: static`,
`STATIC_ROOT = <build>/static` (all apps today).

## [3.16.0] — 2026-10-21

### Added

DCM-AUTH-12: two opt-in backend capabilities for resumable setup flows. Nothing changes for an application that does not adopt them.

**Terms-of-use acceptance (`django_core_micha.terms`, new opt-in app, label `dcm_terms`).** Records that a signed-in person explicitly accepted one
version of the application's terms: app, version, document URL and server time, one row per person, app and version, never inferred from the
privacy statement, the cookie preference, a social login, a checkout or an admin edit. Configuration `DCM_TERMS_DOCUMENT = {"app", "version",
"url"}` (system checks `dcm_terms.W001` absent, `dcm_terms.E001` malformed). Session API `GET|POST <prefix>/` (CSRF-protected, strict body
`{"version", "accept": true}`, 201 new / 200 repeated with the original timestamp, 409 `version_mismatch` with the current document). Server-side
check `has_accepted_current_terms(user)` (fail closed) and the DRF permission `HasAcceptedCurrentTerms` (403 `terms_acceptance_required`);
installing the app adds no global gate. **Adoption:** add the app, set `DCM_TERMS_DOCUMENT`, run `migrate dcm_terms` (`0001_initial`, one new
table, no profile migration), mount `django_core_micha.terms.urls`, gate the app's own operations. Contract: `docs/design/terms.md`.

**Contextual checkout (billing).** `POST <prefix>/checkout/` accepts an optional `context` (a key of the new `DCM_BILLING_CHECKOUT_CONTEXTS`,
server-side destinations only, system check `dcm_billing.E002`) with a client `idempotency_key`; it creates an ownership-bound checkout attempt with
an opaque reference, binds one Stripe Checkout Session to it (Stripe idempotency key per attempt, replays never create a second session) and
answers `{"url", "attempt"}`. `GET <prefix>/checkout/attempts/<reference>/` resolves an attempt for its owner only. Attempt status (`open`,
`processing`, `paid`, `failed`, `expired`) changes only through verified Stripe events, forward only, in the same transaction as the existing
grant; the return URL is never evidence of payment. Newly handled events: `checkout.session.async_payment_failed` and `checkout.session.expired`.
A request without `context` keeps exactly the previous parameters and response. **Adoption:** run `migrate dcm_billing`
(`0003_checkoutattempt`, one new table; required on upgrade for every billing app, because the webhook looks attempts up), configure the
contexts, subscribe the webhook to the four `checkout.session.*` events. Contract: `docs/design/billing.md`, section "Contextual checkout and
attempt resolution (DCM-AUTH-12)".

## [3.15.0] — 2026-10-18

### Security

DCM-AUTH-11 (closes S246): the generic `POST /api/users/` on `BaseUserViewSet` creates an account only for superusers and users admins. A new overridable method
`BaseUserViewSet.can_create_user(request)` decides (default: `can_view_users_admin(user, request=request)`, request-aware, so the admin auth policy and its session
factor apply); a consumer may widen or narrow it. The check runs before the payload is read: every other authenticated user gets 403 and no row is written, for a valid,
empty or malformed body alike. A permitted create without username and e-mail (also a non-object JSON body) answers 400 with field errors and writes nothing, instead of the
former unhandled 500 on the unique username. Consumer guards that exist today (innoservice's `perform_create`, bigler-consult's `get_permissions`) keep working; a
consumer whose create actors are not users admins in dcm's sense (for example holders of a capability below `INVITE_MIN_ROLE_LEVEL`) must override `can_create_user`.

### Removed

DCM-AUTH-11 (closes the remainder of S251): `auth.permissions.RequireStrongSecurity` and `auth.security.require_security_level` are removed. Both did nothing unless
`SECURITY_ENFORCE_STRONG_AUTH` was set and had no call site in dcm or in any of the 19 consuming apps (measured 2026-10-18). `SECURITY_ENFORCE_STRONG_AUTH` stays (it
still decides the default factor count in `auth/policy.py`); the admin auth policy (`admin_required_auth_factor_count`) is unaffected and effective.

## [3.14.0] — 2026-10-17

### Security

Three authorization and authentication adjustments from the 2026-10-17 audit, shipped together (DCM-AUTH-8, -9, -10).

**DCM-AUTH-8 (closes S249): auth-policy write threshold without a role hierarchy.** The computed default of `AUTH_POLICY_WRITE_MIN_ROLE_LEVEL` now lies above the
level a user without an explicit role has (the level of `DEFAULT_ROLE_CODE`). When the role definitions offer no level above it (no `ROLE_DEFINITIONS`, a single level,
all levels equal) the default is `max(ROLE_LEVEL_3, default level + 1)`; a real hierarchy keeps its highest level; an unknown default role code is treated as level 0
for a genuine hierarchy and as the highest defined level for a flat setup (a misconfiguration never makes a flat setup look like a hierarchy); an explicit setting
still wins in both directions. **Consumer effect:** in an app without a role hierarchy only superusers (and an explicit setting) hold full auth-admin rights, hence
invite-admin, users-admin and the auth-policy write; the stopgap `AUTH_POLICY_WRITE_MIN_ROLE_LEVEL = 3` in Gustav, Cinevia and Photogallery becomes redundant.

**DCM-AUTH-9 (adjusts DCM-AUTH-5, S266, S276): the admin tier may act on equal rank.** `can_act_on_user(actor, target)`: a superuser acts on anyone, nobody else on a superuser;
otherwise the actor acts when its level is greater, or equal and the actor holds full auth-admin rights (the admin tier, base `has_full_auth_admin_rights`, after
DCM-AUTH-8). Invite admins below the tier (teachers, team, supervisors) keep the strict rule from 3.9.0. Invite links stay limited to accounts that never logged in.
**Consumer effect:** admin to admin is allowed again; teacher to teacher stays refused; nobody touches a higher rank.

**DCM-AUTH-10 (adjusts DCM-AUTH-7, S267, S19): the admin MFA gate is opt-in per app.** `ADMIN_MFA_REQUIRED` now defaults to `False` (`settings_base` and the middleware's
fallback for a missing setting). With `ADMIN_MFA_REQUIRED = True` the full 3.11.0/3.13.0 gate applies unchanged (enrolled TOTP/WebAuthn, an MFA-authenticated session,
superusers and staff, prefixed and custom admin sites, `IS_LOCAL` bypass). The allauth-routed admin login (`auth/admin_login.py`) stays on for every app. **Consumer
effect:** an app that wants admin MFA must set `ADMIN_MFA_REQUIRED = True`; without it neither the session requirement nor the older S19 enrolment requirement applies.

## [3.13.0] — 2026-10-17

### Added

DCM-BILL-6: the account view `me/` carries token origins, the team pool and the seat payer, additively (no existing key changes). `tokens.grants[].origin`
is `plan` (a subscription or team allowance, purpose `plan:<key>`), `package` (a purchased package), `trial` (purpose `trial`) or `credit` (every other
grant); `source` is unchanged. `tokens.pool` (the key is always present) is `null` or `{plan_key, plan_name, amount, remaining, expires_at}` for the payer
of an ACTIVE team package and for a seat holder of one (the payer's own package wins when a person is both): the sum of the package account's grant and
purchase entries that have not expired, `remaining` may be 0, `expires_at` is the package end; it is never part of `tokens.grants` or `tokens.balance`,
and after the package ended it is `null`. `seat.payer_name` (seat holders only) is the package owner's full name, else the e-mail, else the username,
never the database id. Contract: `docs/design/billing.md`.

### Security

DCM-AUTH-7 follow-up (post-hoc independent review of the admin gate): the admin MFA gate also covers an admin mounted at another URL prefix (for example
`path("backend/admin/", admin.site.urls)`) or a custom `AdminSite`: besides the default `/admin/` prefix every URL that resolves to an application
namespace `admin` is gated; an unexpected resolver error fails closed, an absent URL conf means nothing admin is reachable. Place
`AdminMfaRequiredMiddleware` after any middleware that selects `request.urlconf`. This closes a bypass that existed before 3.11.0 as well.

## [3.12.0] — 2026-10-17

### Security

DCM-CHAT-14 (closes S434 of the 2026-10-17 audit): aborted assistant turns are charged, not released. In the paid API drivers
(`anthropic_api`, `openai_api`) a cost reservation is released only when the provider call did not start or the provider definitively rejected it
as a client error (HTTP 400-499 except 408, 409, 429). Every other abort after the call started (a `stop` frame, task cancellation, generator
close, timeout, connection loss, 5xx, 408/409/429) is charged at the reserved estimate to the daily cap (`settle_reservation`) and, when
`django_core_micha.billing` is installed, written once as an `AICostRecord` with purpose `chat_aborted` (shielded from the cancellation in
flight; a failing write never replaces the original error). A turn that stops early every time can no longer dodge the daily cap. The
reservation now uses the real output ceiling: new `max_tokens` keyword of `AnthropicDriver.stream` (default `DEFAULT_MAX_OUTPUT_TOKENS` = 8192, the
value that was already sent); the OpenAI request stays uncapped and reserves the same ceiling. New helpers in `assistant/drivers/base.py`:
`estimate_tokens`, `release_unstarted`, `charge_aborted`. Normal completion and the caps themselves are unchanged. **Behaviour change for
consumers:** users are charged (conservatively, the reserved amount) for turns they stop or that fail after the provider call started.

## [3.11.0] — 2026-10-17

### Security

DCM-AUTH-7 (closes S267 of the 2026-10-17 audit): the Django admin needs an MFA login. `AdminMfaRequiredMiddleware` now admits superusers AND
staff users to `/admin/` only when the user has an enrolled authenticator (TOTP or WebAuthn, recovery codes alone do not count) AND the current
session recorded an MFA authentication (`auth.admin_mfa_middleware.session_used_mfa`, read from allauth's authentication records; only `totp`
and `webauthn` count, unknown types fail closed). The gate follows the script prefix (`request.path_info`). The default `admin.site` login is
routed through allauth (`auth.admin_login.secure_default_admin_site`, wired in `CoreAuthConfig.ready()` when `django.contrib.admin` and
`allauth.account` are installed; `secure_admin_site(site)` for custom admin sites): an anonymous visit to the admin login is redirected to
`LOGIN_URL`, Django's own password form and its unthrottled `authenticate()` call no longer serve the admin. **Behaviour change for consumers:**
a session without an MFA login is refused at `/admin/` and the person must log in again through the normal allauth login with the second factor
(staff users included); tests that enter the admin with `force_login` must add an MFA record to the session or set `ADMIN_MFA_REQUIRED=False`.
`IS_LOCAL` and `ADMIN_MFA_REQUIRED=False` still bypass the gate.

## [3.10.0] — 2026-10-17

### Security

DCM-AUTH-6 (closes S264 of the 2026-10-17 audit): social login links to an existing local account automatically only for provider-verified
addresses. The `pre_social_login` receiver `force_auto_connect_on_email_match` and `InvitationOnlySocialAdapter.is_open_for_signup` now use one
helper, `auth.social.provider_vouched_email`, which returns the first address the identity provider itself marked verified; a login connects
only if that address matches a local user whose address is verified too. A login with an address the provider did not verify (allauth's
Microsoft provider never does, and no tenant is pinned) neither links to an existing account nor opens signup for it: allauth ends in its normal
"signup closed" refusal, no second account is created. Google keeps auto-linking, already linked accounts log in unchanged. The skip log names
the provider and a reason code, not the e-mail address. **Behaviour change for consumers:** users who relied on Microsoft auto-linking at their
first social login must log in with their password (or an already linked provider) first.

## [3.9.0] — 2026-10-17

### Security

DCM-AUTH-5 (closes S266 and S276 of the 2026-10-17 audit): rank check for invite links, user edits and deletes. New helper
`auth.permissions.can_act_on_user(actor, target)`: a superuser may act on anyone, nobody else on a superuser, otherwise the actor's role level
must be strictly greater than the target's (equal is refused). `BaseUserViewSet.update`/`partial_update`/`destroy` (for a target that is not the
requester) and `InviteActionsMixin.invite_link` apply it to users/invite admins: they are refused with 403 (`Auth.RANK_INSUFFICIENT` on the invite
link) and nothing changes. Invite links are only issued for accounts that never logged in (`last_login` empty), for everyone including
superusers; for any other account the answer is 409 `Auth.USE_PASSWORD_RESET` (the owner uses the self-service reset). **Behaviour change for
consumers:** invite admins lose the ability to edit, deactivate, delete or get an invite link for accounts of equal or higher rank; apps whose
invite admins are the top role can no longer manage peers of that level (only superusers can). Actors who are not users admins and reach other
rows through a consumer's widened `get_queryset()` (jg-ferien org admins, DCM-AUTH-3) are not affected: their power stays governed by the
consumer's own object permissions. Self-edit rules, role changes (`RolePolicy`) and queryset scoping are unchanged.

## [3.8.0] — 2026-10-17

### Added

DCM-RCPT-2: receipt reading sees the request context, and the fallback currency is per app. An extension can define `validate_context` and
`prompt_for`: the app-validated context (never the raw one) adds text to the prompt of that reading only, a refused context ends the reading
with `invalid_request` before the count, the file preparation and any provider call, and an extension with `prompt_for` but no validation is
refused. New setting `DCM_RECEIPTS_FALLBACK_CURRENCY` (default `CHF`, `none` leaves an unreadable currency empty, system check
`dcm_receipts.E003`). Apps that set nothing behave as in 3.6.0 to 3.7.0. Contract: `docs/design/receipts.md`.

## [3.7.0] — 2026-10-17

### Added

DCM-BILL-5: operator billing data and a richer `me/`. Three operator endpoints guarded by the Users-tab permission (`can_view_users_admin`):
`GET operator/overview/` (monthly aggregates: accounts by access source, new and ended subscriptions, team packages and seats, token packages,
tokens granted/used/expired, AI cost by model and per used token), `GET operator/accounts/` (searchable, paginated, constant-query account list)
and `POST|DELETE operator/accounts/<user_id>/free-access/` (reason mandatory, audited, revoking deletes nothing). `me/` adds `subscription`,
`tokens.grants`, `team` (payer: seat holders) and `seat` (holder). Existing keys unchanged. Contract: `docs/design/billing.md`.

## [3.6.1] — 2026-10-17

### Fixed

DCM-BILL-4: a withdrawal is completed from Stripe's refund event. If the server crashed after Stripe accepted the withdrawal refund but
before the local commit, the purchase stayed active although the person was refunded. Ending the access, expiring the tokens, marking the
purchase withdrawn and the confirmation e-mail are now one routine under the purchase row lock, shared by the POST path, the webhook
(`refund.created`, `refund.updated`, `charge.refunded`) and `billing_reconcile`. Only refunds carrying the withdrawal key
`dcm-withdrawal:<app>:<purchase id>` count; manual refunds and disputes are unchanged. The Stripe webhook endpoint must subscribe
`refund.created` and `refund.updated`. Contract: `docs/design/billing.md`.

## [3.6.0] — 2026-10-16

### Added

DCM-RCPT-1: shared receipt recognition, the opt-in app `django_core_micha.receipts` (label `dcm_receipts`, extra `receipts` = pillow-heif,
together with the `ai` and `extraction` extras). One call reads a file with one or several receipts (core schema with app extension,
Swiss-focused multilingual prompt, normalisers, positions on the image, HEIC/PDF/upload preparation, account suggestion restricted to the
app's list, perceptual duplicate hash). It is refused without the user's standing, revocable and audited consent (`ReceiptConsent`,
migration `dcm_receipts` 0001, `import_consents` for consumer migrations). The spend cap of the extraction module applies to every
reading; an optional per-user daily count, the central default model `gpt-6-luna`, REST `consent/` and `read/` with stable error codes
and a deterministic fake reader for local and test environments complete it. Nothing but the consent is stored.
Contract: `docs/design/receipts.md`.

## [3.5.0] — 2026-10-16

### Added

DCM-CHAT-13 (assistant): usage and cost per reply for every driver (`claude_cli`, `openai_api`, `anthropic_api`) with normalised
usage (input, output, cache read, cache write); shared price table `django_core_micha.ai_prices` (`AI_MODEL_PRICES_USD_PER_MILLION`,
long-prompt tiers, incomplete rows fall back to the legacy rates); `AssistantTurn.cost_usd_micros` / `context_tokens`; optional
`DCM_ASSISTANT_USAGE_HOOK`; automatic summary of long chats above `context_limit_tokens` (`AssistantSummary`, the summary is treated as
untrusted data in the prompt, its cost is recorded, `summarised` notice, shown in history); model levels and picker data with
per-user filtering and cost estimates. Cache tokens are now priced in the billing cost record (closes the limit of 3.4.0).
Migrations `dcm_assistant` 0004, 0005.

DCM-BILL-3 (billing): EU/EEA withdrawal. `Purchase` record per first payment (subscription, team package, token package),
`eligibility()` (EU/EEA country, no business tax ID, 14 days), proportional `refund_amount()` (larger of time and token share),
`withdraw()` as one idempotent operation (access ends, remaining tokens zeroed, Stripe refund with idempotency key, confirmation e-mail
after commit), endpoints `GET withdrawal/`, `GET withdrawal/<id>/preview/`, `POST withdrawal/<id>/`, `reverse_debit()` for token
credit-back, `charge.refunded` recorded as a no-op, a withdrawn purchase is never reopened by later events. Setting
`DCM_BILLING_WITHDRAWAL_ENABLED`. Migration `dcm_billing` 0002. Contract: `docs/design/billing.md`.

## [3.4.0] — 2026-10-16

### Added

DCM-BILL-1: shared subscriptions and AI tokens with Stripe Managed Payments, as the opt-in app `django_core_micha.billing`
(label `dcm_billing`, extra `django-core-micha[billing]` = stripe + PyYAML; an app that does not install it gets no tables and no
routes). Contract: `docs/design/billing.md`.
- Plans, packages and token rates are declared in the app's `billing.yaml` (validated; system check and `billing_check`);
  `billing_sync_plans` creates Stripe Products and immutable, versioned Prices idempotently (a changed price opens `v2`, a changed
  tax code opens a new Product, existing subscriptions keep theirs). Every Stripe object carries `metadata.app`.
- Checkout (`POST checkout/`), customer portal (`POST portal/`), signed and idempotent webhook (`POST webhook/`: events of another
  app are ignored; subscription lifecycle, renewals, failed payments, team packages and token packages; entitlements are fixed at
  checkout), `billing_reconcile` repairs missed events.
- Access: `access_state(user)` is `active` through a subscription, a seat in a team package or an operator free access
  (`billing_grant_free_access` / `billing_revoke_free_access`); otherwise `read_only` with the date access ended. Per operator
  decision nothing is deleted automatically and there is no deletion date or notice.
- Token account per person or team: grants (per term, expiring), purchases, atomic debits that never go below zero and are idempotent per
  reference, expiry (`billing_expire_tokens`), `tokens_for(rate, units)`.
- AI costs: every chat turn, completion and extraction call records provider, model, tokens and cost in USD micros per app
  (`record_ai_call`); `GET cost-report/?month=YYYY-MM` (bearer token, SHA-256 digests in settings) returns only per-app sums.
- Endpoints for the UI: `GET me/` (access, token balance, plans) and `GET|POST|DELETE team/seats/`.
Known limits: the cache-token share of a call is stored but not yet priced (cache rates arrive with DCM-CHAT-13); a monthly
subscription's allowance follows the current `billing.yaml` at each renewal; whether the Stripe account is enabled for Managed Payments
is not verifiable from code.


## [3.3.0] — 2026-10-15

### Added

DCM-CHAT-12: shared chats in a scope. New optional hook `DCM_ASSISTANT_SHARED_SCOPE(scope) -> bool` (an empty scope is never
shared; a missing, failing or broken hook means not shared). In a shared scope every user who passes the scope permission can list
(`chats/?scope=`), read, send, rename, change model and effort, archive and restore the chats; only the creator can delete (others
get 403 `forbidden`). Owner-only stays the default and is unchanged. Each turn records its sender (`AssistantTurn.sender`, migration
`0003_turn_sender`); credentials, cost guard and the per-user turn limit use the sender, and turn payloads of shared scopes carry
`sender_id`. Running-turn frames reach every open socket of the chat through a Channels group; every delivery re-checks the
receiving user (session, scope permission, shared scope) at most once per `access_recheck_seconds` and closes with 4403 on a failure
(or on a failing re-check). The live access check of a running turn now uses the same visibility rule, and a second `send` during a running turn
gets `turn_active`. A `stop` frame only cancels the turn started on the same connection.

DCM-CHAT-11: chat core for a structured consumer. The `send` frame accepts an optional `context` object (bounded by the new limit
`max_client_context_bytes`, default 65536; an optional `DCM_ASSISTANT_CLIENT_CONTEXT(chat, user, context)` hook validates and may
normalise it; a rejected context ends the send with `invalid_frame` before any turn row or provider call). The context reaches
`DCM_ASSISTANT_TURN_CONTEXT` as `client_context=` when that hook declares it (hooks written for 3.1 are unchanged) and is never
stored. `DCM_ASSISTANT_STRUCTURED_TURNS = True` stops `delta` frames for an app's turns. `AfterTurnResult(repair="feedback")`
asks for a repair round inside the same turn (resume for the Claude Code driver, next message for the API drivers), bounded by the new limit
`max_repair_rounds` (default 2) and by `max_prompt_bytes`; after the last round the hook's own text and frames are the fallback.
New Python API `django_core_micha.assistant.completion.complete()` / `acomplete()`: one prompt to one catalogue entry, no chat, no
persistence and no tools, with the calling user's credentials, the cost guard, the provider timeout and the size bounds; the Claude
Code throwaway session directory is removed afterwards.


## [3.2.0] — 2026-10-15

### Added

DCM-CHAT-9: a scope-aware tool set for the chat core. New optional hook `DCM_ASSISTANT_TOOLS_FOR_CHAT(chat)` returning an
iterable of `ToolSpec` or `None`. Not configured: the global `DCM_ASSISTANT_TOOL_REGISTRY` applies to every chat, as before.
Configured: a returned list is exactly that chat's tool set (an empty list means no tools) and is validated like the global
registry; `None` means the global registry for an unscoped chat and no tools for a scoped chat. A hook that raises, returns an
invalid list or returns a scalar fails the turn with `provider_error` before any provider call. All drivers already refuse a tool
outside the chat's offered list (now tested per driver). Handlers receive the chat, so a handler can bind to `chat.scope`; a
different system prompt per scope comes from the existing `DCM_ASSISTANT_SYSTEM_PROMPT_BUILDER(chat)`.
For consumers' tests: `turns.run_turn` now resolves tools through `hooks.tools_for_chat(chat)`; a test that patched
`turns.tool_registry` patches `turns.tools_for_chat` instead (`lambda chat: [...]`).


## [3.1.0] — 2026-10-15

### Added

DCM-CHAT-10: optional hooks and behaviours of the chat core for a research consumer (maana). All are off or neutral when not
configured; apps that use none of them (cockpit) behave as before. Migration `0002_session_upkeep` adds `session_tokens` and
`session_prompt_version` to the chat.
- `DCM_ASSISTANT_TURN_CONTEXT(chat, user, message, turn)`: context text sent with that turn only (CLI: `context` key of the prompt;
  API drivers: prefix of the user message), never stored in the turn's `user_text` or the history. A raising hook fails the turn
  with `provider_error` before any provider call.
- `DCM_ASSISTANT_AFTER_TURN(chat, user, turn, text)`: may return a replacement text and app frames
  (`AfterTurnResult(text, frames)`), delivered as `{"type":"app","name":...,"payload":...}` before the final `turn` frame. A raising
  hook keeps the raw text and the turn completed.
- `DCM_ASSISTANT_AVAILABILITY(user, scope)` returns a reason code or None: `GET status/?scope=` reports
  `{"status":"unavailable","reason":...}` (a scope the user may not access answers 404), and a `send` in an unavailable scope is
  answered with the error `unavailable` (with `reason`) before any turn or provider call.
- Live access check: while a turn runs the scope permission, the optional `DCM_ASSISTANT_TURN_VALIDITY(chat, user, turn)` hook and
  the session are re-checked every `access_recheck_seconds` (default 1; also once right before the provider call). A failure cancels
  the turn and closes the socket with 4403.
- `GET chats/?scope=` returns only that scope's chats (forbidden scope: 404; cursors are bound to the scope).
- Claude Code session upkeep: a resumed session whose summed input tokens exceed the limit `session_rebuild_tokens` (default
  200000) or whose stored `DCM_ASSISTANT_PROMPT_VERSION` differs from the configured one is not resumed (history is rebuilt);
  a rebuilt history that exceeds `max_prompt_bytes` drops the oldest turns and sends `{"type":"notice","code":"history_trimmed","left_out":n}`.


## [3.0.2] — 2026-10-15

### Fixed

DCM-CHAT-7: a provider timeout before the Claude Code CLI's `init` event now also discards a resumed session. The turn runner
enforces its own provider timeout, which replaced the driver's signal; the CLI driver now yields an internal `init` marker
event (consumed by the turn runner, never sent to clients) and the runner clears the session reference when a resumed turn
times out without having seen `init`. A timeout after `init` keeps the session.

### Added

DCM-CHAT-8: failed provider calls in the OpenAI and Anthropic chat drivers are logged on the server with one warning entry
(logger `django_core_micha.assistant.drivers.base`): driver, model, HTTP status, the provider's error type, code, parameter
and message. API-key-like tokens (`sk-...`) are redacted and each field is capped at 1000 characters; request bodies, prompts
and tool content are never logged. Client-facing error codes and the 429 mapping are unchanged.


## [3.0.1] — 2026-10-15

### Fixed

DCM-CHAT-4: the chat core accepts synchronous tool handlers. A synchronous handler runs in a worker thread that permits ORM
access (before, it ran on the event loop and a database read failed with `SynchronousOnlyOperation`); an async handler is
awaited as before. A running synchronous handler is not interrupted when a turn is stopped, which is why tools stay read-only.

DCM-CHAT-5: a chat survives an interrupted Claude Code turn. Events of type `system` before the CLI's `init` event (for example
`ui_invalidate` after a resumed session) are ignored; any other event before `init` and a wrong `init` still fail closed. A resumed
session that fails or is stopped before `init` is discarded, so the next turn starts a fresh provider session and rebuilds the
history from the stored turns.

DCM-CHAT-6: the chat list archive filter was inverted. The default list now returns the owner's active chats and
`?archived=true` returns the archived ones.


## [3.0.0] — 2026-10-15

### Changed (breaking for consumers)

DCM-DEPS-3: `django-core-micha` now declares only what every consumer needs on app start. Optional features moved
behind extras, the Postgres driver is psycopg 3, and `redis` is declared.

| Extra | dcm features that need it | Packages it brings |
|---|---|---|
| `ai` | `assistant` (OpenAI and Anthropic drivers), `extraction` provider drivers | `openai>=2.54.0`, `anthropic` |
| `extraction` | `extraction` (PDF text, image resize); also image validation in `SafeImageField` and image attachments in `messaging` (without Pillow those reject image uploads) | `pypdf>=6.19.0`, `Pillow>=12.3.0` |
| `push` | web push delivery in `notifications` (delivery is disabled when the package is absent, as before) | `pywebpush` |
| `scripts` | the console scripts `generate-env`, `sync-secrets`, `run-dev`, `provision-app`, `provision-server-access` | `PyYAML` |

Core now also declares `psycopg[binary]` (psycopg 3) instead of `psycopg2-binary`, and `redis` (the cache backend and
`cached_db` sessions in `settings_base` use it). Using an `ai` or `extraction` feature without its extra raises an error
that names `django-core-micha[ai]` or `django-core-micha[extraction]`.

How to migrate an app: in `requirements.txt` pin `django-core-micha[<extras>]==3.0.0` with the extras from the table that
the app uses, or keep pinning the package itself (for example `Pillow==12.3.0`). An app that pins `psycopg2-binary` itself
should move to `psycopg[binary]`; the `DATABASES` OPTIONS that `settings_base` sets are libpq parameters and work unchanged.


## [2.45.1] — 2026-10-15

### Changed

DCM-DEPS-2: dependency floors and workflow pins from the Renovate bundle. Runtime floors: django-anymail >=15.2, Pillow >=12.3.0, pypdf >=6.19.0, openai >=2.54.0, cryptography >=42.0.8. Test floors: pytest >=9.1.1, pytest-django >=4.14.0, pytest-asyncio >=1.4.0. Publish workflow: actions/checkout v7.0.1, actions/setup-python v7.0.0, Python 3.14.8, pypi-publish v1.14.2. Not taken in: the Django >=6.1.2 floor, cryptography >=50.0.2 and openai >=3.26.1, because apps pin Django 6.1/6.1.1, cryptography 50.0.0 (cockpit) and openai 3.24.0 (cockpit, reimbursements, spesix) below those floors.


## [2.45.0] — 2026-10-15

### Added

DCM-CHAT-1: opt-in module `django_core_micha.assistant` (app label `dcm_assistant`, not part of `CORE_APPS`): persistent per-user AI chats with a durable turn lifecycle, an owner-only WebSocket stream and REST surface, three drivers (Claude Code CLI on a subscription token, OpenAI API, Anthropic API), a per-chat model and effort choice from an app-defined catalogue, and read-only tools the app registers (each handler receives the driver's trust class and returns sources). API drivers go through the extraction cost guard for every provider call. Credential resolution is one seam and every turn stores its billing source. The binding transport contract is `docs/design/assistant-chat.md`. Apps that do not install the module get no tables and no routes.


## [2.44.6] — 2026-10-14

### Fixed

DCM-NOTIF-29: notification email rendering falls back to `user.profile.language` when no contact
profile is available, while preserving contact-profile precedence and the German default for
missing or unsupported languages.
Push and feed rendering retain their existing contact-profile-only behavior.

## [2.44.5] — 2026-10-12

### Added

RMB-AI-7: the default AI cost rate table gains `gpt-6-luna` at 0.01 cents per 1k input tokens and
0.05 cents per 1k output tokens (OpenAI list price USD 0.10 / 0.50 per 1M). Before, that model was
accounted at the pessimistic unknown-model fallback (1.5 / 6.0). No other entry, rounding rule or
override semantics change; an operator-supplied `AI_MODEL_COST_TABLE_CENTS_PER_1K` still replaces
the whole table.

## [2.44.4] — 2026-10-12

### Fixed

RMB-AI-6 (second review pass on the 2.44.3 lock-free admission): admission now reads outstanding
reservations BEFORE settled spend, so a call settling between the two reads can be double-counted
(conservative) but never missed; the reservation window is recomputed after the add and spans a
concurrent request's reservation in the next 5-minute bucket; and the input-token estimate is more
pessimistic (about 2 characters per token instead of 4) so dense scripts such as CJK text are not
badly under-reserved. No API or setting changes.

## [2.44.3] — 2026-10-12

### Fixed

RMB-AI-6: `extract_document` now reserves budget BEFORE any provider call. The daily per-user cap
was only enforced after the provider answered, so every call made while over the cap still spent
money and its result was then discarded. Admission now adds a conservative, expiring reservation
(atomic cache `add`/`incr`, rolled back on denial, 30-minute bounded lifetime, keyed to the admission
UTC day) against settled spend plus outstanding reservations and raises `AICostLimitExceeded` before
the provider runs; concurrent callers can be denied conservatively but never over-admitted. Settlement
charges reported usage to the admission day without raising; billed truncation still counts;
definitively unbilled failures (pre-provider validation, provider 4xx other than 408/409/429) release
the reservation; ambiguous failures hold it until expiry. A cache failure during admission raises the
new `AICostAccountingUnavailable` instead of admitting unmetered work. `DocumentExtractionError` gains
the additive `provider_request_started` attribute. The settled counter key, cap
(`AI_DAILY_COST_LIMIT_CENTS`, default 500), `AI_COST_LIMIT_ENABLED`, the rate table, `charge_user*`
and `current_user_spend_cents` are unchanged; disabled/local behaviour and `user_id=None` are
unchanged. Optional new setting `AI_COST_RESERVATION_TTL_SECONDS` (default 1800).

## [2.44.2] — 2026-09-29

### Fixed

DCM-AUTH-3: `BaseUserViewSet`'s generic self-edit and self-delete restrictions now apply only
when the resolved object is the requesting user's own row. Non-admin writes to other users remain
available to consumers whose `get_queryset()` deliberately exposes those rows, as before 2.44.1.

## [2.44.1] — 2026-09-29

### Fixed

DCM-AUTH-2: `BaseUserViewSet`'s generic `update`/`partial_update`/`destroy` routes let a non-admin
bypass the `current()` action's field allowlist on their own account, because `get_queryset()`
already scopes a non-admin to their own row -- `PATCH`/`PUT /api/users/<own-id>/` could write
`is_active` and other unsafe fields, and `DELETE /api/users/<own-id>/` could delete the account
outright. The generic `update()` now enforces the same `current_patch_allowed_fields` allowlist for
a non-admin target (a full `PUT` is treated as partial for a non-admin, so it does not need to
supply every field); `destroy()` now refuses a non-admin's self-delete (403). Both checks resolve
the object first, so a non-admin targeting an id that isn't theirs still gets the pre-existing 404.
Admin behaviour and `current()` are unchanged. No frontend change; an estate-wide survey found no
consumer relying on generic self-delete, and jg-ferien's one generic self-PATCH use
(`ParticipantDetails.jsx`, `first_name`/`last_name`) stays within the allowlist.

## [2.44.0] — 2026-09-15

### Added

DCM-AUTH-1: an admin-issued invite link (`users/invite/`, `users/<pk>/invite-link/`) now stays
valid for 30 days instead of 3, via a new `InviteTokenGenerator` with its own key salt and
lifetime — the password-reset link keeps Django's default 3-day `PASSWORD_RESET_TIMEOUT`
unchanged, and `PasswordResetConfirmView` accepts a token valid under either generator. New
setting `INVITE_LINK_TIMEOUT_DAYS` (default 30, ENV-overridable). The invite email texts (en/de/fr)
now state the configured lifetime. No frontend change; consuming apps get the new lifetime by
bumping their `django-core-micha` pin.

## [2.43.2] — 2026-08-27

### Fixed

DCM-NOTIF-10: a `Notification` whose problem had already been resolved was never reused by a later
`notify()` for the same (type, target) — `dedup_key` carried a permanent `UniqueConstraint`, so a
monitor that went down, recovered, and went down again alerted exactly once, ever. `Notification`
gains a nullable `resolved_at`; the uniqueness is now partial (at most one OPEN row per `dedup_key`),
so an emit after resolution starts a fresh episode. New `django_core_micha.notifications.api.resolve()`
and `.has_open()` primitives; `get_or_create_by_dedup` and the dedup lookups now scope to the open
row. Migration `0009` backfills `resolved_at` for existing fully-resolved rows. No change for callers
that never resolve a notification (e.g. the todo channel), which keep their previous one-row-per-key
behaviour unchanged.

## [2.43.1] — 2026-08-27

### Added

`run-dev --refresh-deps` requests a uv dependency refresh explicitly and implies `--build`.
In `--no-log-stream` mode `run-dev` now waits for the backend to answer and closes with exactly
one parseable line — `READY <url>` or `TIMEOUT after <n>s` (60 s default) — leaving the containers
running either way. Agent sessions previously had nothing to wait on: `docker compose up -d`
returns at container *creation* and no consuming app declares a `backend` healthcheck, so the
detached mode returned into an app that was not yet serving, while every other mode blocks
forever by design. The readiness probe resolves its port through `docker compose port`, never by
reading `.env`.

### Changed

DCM-DX-5: `--build` no longer sets `UV_FLAGS=--refresh`. That flag defeats the
`--mount=type=cache,target=/root/.cache/uv` cache in the consuming apps' Dockerfiles, so a local
`--build` re-resolved dependencies from scratch on every invocation while CI, building with the
default `ARG UV_FLAGS=""`, hit the cache in full — the largest single contributor to the
local/staging build-time gap. The deprecated `--refresh` flag keeps its existing meaning as an
alias for `--build` and was deliberately not repurposed. `ensure_frontend_node_modules` now also
runs `pnpm install` when `pnpm-lock.yaml`/`package.json` is newer than `node_modules/.modules.yaml`,
not only when `node_modules` is absent — a changed lockfile previously left the host-side frontend
build running against stale dependencies with no error, which the container then served via
`FRONTEND_BUILD_DIR`. `--watch`'s help text now states that it runs a full `vite build` per change
rather than HMR (`--vite` is HMR), and the `--watch` + `--no-log-stream` message describes what
that combination does instead of reading as a usage error. Script output is unbuffered and the
frontend watch loop emits a heartbeat, so a long build no longer looks like a stalled process.

### Fixed

`docker rm -f traefik` ran unconditionally — and twice — from whichever app repo `run-dev` was
started in, removing a traefik container belonging to another Compose project, in practice
`webapp-management`'s. Removal is now scoped to the invocation's own project, whose name is
derived from `project.yaml` using `generate_env`'s own `{project_name}_{env_name}` formula. This
was caught in review: the first implementation reconstructed the project name from the directory
basename, which misclassified the invocation's own container as foreign in almost every case,
and reading the name back from `.env` is not an option.

## [2.43.0] — 2026-08-18

### Changed

DEPS-1 moves the supported Django range from `>=6.0.5,<6.1` to `>=6.1,<7.0`, unblocking
the Django 6.1 upgrades in kerzenziehen PR #50 and innoservice PR #55 once those apps
adopt django-core-micha 2.43.0. Email configuration now uses Django's `MAILERS`
setting exclusively and supports only the estate's live console and Resend paths;
the unused SMTP and Postmark branches were removed. `MAILERS` is a Django 6.1+-only
concept — on Django 6.0.x it is inert and Django silently falls back to its own SMTP
default, so the lower bound was raised to `>=6.1` (not left at `>=6.0.5`) specifically
to prevent that silent breakage in any consuming app still on Django 6.0.x: those apps
now simply cannot resolve 2.43.0 at all, rather than resolving it and losing mail
routing. This eliminates the `RemovedInDjango70Warning` and avoids Django 6.1's
settings-conflict boot failure, as verified against Django 6.1's deprecated-settings
inventory.

## [2.41.1] — 2026-08-06

### Fixed

SEC-3: a bare `sync-secrets` run resolved its GitHub-Environment target list from a
hand-maintained `config.bare_server_targets` override, which silently drifted from the
estate's real environments (root cause of OPS-2: the `monitoring` environment held 0
secrets against 32-38 elsewhere, `DOMAIN_KUMA` was never populated, `status.bigler-consult.ch`
404'd). Bare-mode target resolution now has an explicit precedence — `config.bare_server_targets`
if set, else `project.yaml infra.servers` keys in declaration order, else the built-in
`staging`/`production` default — and every bare run now verifies the resolved targets against the
repo's actual GitHub Environments (`gh api repos/{repo}/environments`), naming the difference in
both directions (an environment with no target, or a target with no environment) instead of
quietly covering a subset. A mismatch is **fatal** only when the target list was *derived* from
`infra.servers` — a derived registry can itself be incomplete, which is the exact bug class OPS-2
was. A mismatch on an explicit override or the built-in default is a **loud warning, not a
failure**: those reflect an existing consumer's current, already-working configuration (e.g. hram
has a real third GitHub Environment, `hram-webapp`, its default doesn't know about), and this fix
must not turn that kind of pre-existing, out-of-scope drift into a surprise hard failure for a repo
SEC-3 never touched. Unable to fetch the environment list at all (gh missing/unauthenticated/API
error) is always a warning — a transient tooling gap must not block the routine either way.

## [2.41.0] — 2026-08-06

### Added

NOTIF-26: notification types now declare *reach* (`active`/`passive` on `NotificationType`,
not a channel list) instead of enumerating `default_channels`/`eligible_channels` — an app
says whether a notification must reach the user (active: email/push, the user's own choice
of which) or may wait until they look (passive: chip), with all three states (active-only,
passive-only, both) expressible. `feed_visible` is now derived from `passive` instead of an
independently-settable flag. Adds `NotificationCategorySubscription` (a separate model from
`NotificationCategoryChannelPreference` — a different consent) and `notify_subscribers()` for
events with no natural recipient owner (a nightly job, a CLI-started run), resolved from
explicit opt-in only — never derived from `is_channel_enabled()`'s default-True passive tier.
Gated by a required `content_is_shareable=True` acknowledgement, since one `content` payload
is durable and visible to every subscriber. The `preferences/` endpoint now also reports the
app's registered event types (with reach + a computed `has_active_channel` flag) and its
subscribable categories (translated label + subscription state); a new `preferences/subscriptions/`
endpoint toggles a subscription. `NotificationType` gained an optional `label_key`, resolved
through the text registry, for a human-readable settings-surface label per type.

### Changed

`default_channels`/`eligible_channels` are removed from `NotificationType` — `eligible_channels`
is now a derived property computed from reach. Existing registrations must migrate to `active`/
`passive` (see `messaging/notifications.py`'s migration for the pattern). No change to `notify()`'s
signature.

### Fixed

Capped `Django<6.1` — Django 6.1 removed `django.utils.cache.cc_delim_re`, which the installed
`djangorestframework` (3.16.1) still imports, breaking every DRF-touching module at import time.
Unrelated to this release's own changes; discovered when this version's CI publish run was the
first to actually resolve Django 6.1 fresh. Operator-approved dependency-pin fix.

## [2.40.6] — 2026-08-05

### Fixed

`ActivityBucket`'s index name `activity_bucket_scope_range_idx` (31 characters) exceeded Django's
30-character `Index.name` limit (kept for Oracle compatibility), raising system check error E034 and
blocking `manage.py migrate` outright for every consumer before the table could even be created.
Renamed to `activity_bucket_scope_range_ix` (30 characters) directly in the `activity` app's
`0001_initial` migration rather than adding a `RenameIndex` migration, since no consumer's persistent
database had successfully applied it yet — the check always failed before the table was created.
Discovered via jg-ferien's staging deploy failing at the system-check stage.

## [2.40.5] — 2026-08-04

### Fixed

The new `activity` app (ACT-1, shipped 2.40.4) was never added to `CORE_APPS` in
`settings_base.py`, so no consuming app could actually load it — `ActivityBucket` raised
`RuntimeError: ... isn't in an application in INSTALLED_APPS` the moment anything imported it.
Discovered integrating jg-ferien (ACT-3). Follows the exact same unconditional-`CORE_APPS` pattern
as `messaging`/`notifications`/`onboarding`; no consumer-side settings change needed.

## [2.40.4] — 2026-08-04

### Added

New `activity` app: a shared, cross-app user-activity domain scoped generically to any consumer
model via `content_type`/`object_id` (mirroring `messaging.MessagingScope`'s pattern), replacing the
need for every app to build its own presence-tracking model. A ping endpoint upserts hourly
presence buckets with a capped, concurrency-safe accumulation rule (ported from jg-ferien's
reference implementation); a query endpoint aggregates server-side to a requested granularity
(hour/4hour/day/month, fixed to the requested range) rather than shipping raw rows; a
`cleanup_activity_buckets` management command enforces retention. Reading is gated by a new
per-app-registered `ActivityPolicy` hook (mirroring `MessagingPolicy`) — fails closed: no policy
registered for an app means every read is denied, never implicitly allowed (ACT-1).

## [2.40.2] — 2026-08-03

### Fixed

`serialize_attachment` never returned `filename`, even though `MessageAttachment` already stores the
real, sanitized upload name (distinct from `blob_key`, the obfuscated storage path) — every client
fell back to displaying the raw attachment id (MSG-12).

## [2.40.1] — 2026-08-03

### Fixed

Attachment uploads were rejected unconditionally: `client_request_id` from raw multipart body data
arrived as a `str`, compared with `!=` directly against the header's `uuid.UUID` — always `True` in
Python. `_idempotency_request_id` now coerces before comparing, unconditionally (not just when an
`Idempotency-Key` header is present), rejecting a malformed value with a clear 400 rather than either
a silent pass-through or an uncaught 500 (MSG-10).

`read_status` and `batch_read_status` both reported `all_read: True` for a message with zero
recipients (an empty-set vacuous truth) — a message nobody can receive no longer claims to be "read by
everyone" (MSG-10).

`vote_poll` never retracted a multi-select vote: only the single-choice branch cleared prior votes
before creating new ones, so a smaller `option_ids` set on a later call silently kept the omitted
option's vote. `option_ids` is now the caller's complete, authoritative set for both single- and
multi-select polls (MSG-11).

## [2.40.0] — 2026-08-03

### Added

`read_status` now includes `read_count` and `recipient_count` alongside `all_read`, inside the same
`read_receipt_detail`-gated block as `recipient_detail` — team-only, same as the existing gate, no new
permission logic. A new batch endpoint, `POST /messaging/messages/read-status/batch/`
(`{"message_ids": [...]}`, capped at 100), returns the same per-message aggregate for many messages in a
bounded number of queries (one per distinct conversation among the requested ids, not one per message) —
enforces the same per-message view permission as the single endpoint; a message the caller cannot view
is silently absent from the response, never a denied placeholder.

## [2.39.5] — 2026-08-03

### Testing

Added regression coverage for the payload-encoding failure path introduced in 2.39.4 (a payload that
cannot be JSON-encoded now has a dedicated test proving it logs once at error level and reaches no
recipient, rather than being encoded per-user) — closed a gap found in 2.39.4's independent review. No
behavioural change.

## [2.39.4] — 2026-08-03

### Added

Messages and compact conversation last-message projections now include a `sender` object with `id` and
`display_name`. Poll REST projections now include their stable `message_id`.

### Fixed

WebSocket fan-out now normalizes every payload through the same JSON renderer as REST before it reaches
the Redis msgpack serializer. Messaging frames containing datetimes therefore deliver in the same
ISO-8601 shape as REST responses, and encoding/delivery errors now log their frame type and payload
keys at error level while leaving durable writes isolated.

### Breaking changes

`read_status` no longer returns the permanently-zero `delivered_count`, and the unused
`mark_delivered` service has been removed.

## [2.39.3] — 2026-08-02

### Fixed

#### Direct conversations exposed no counterpart identity

`serialize_conversation` now includes `other_user_id` for direct conversations — a bare id (never a
resolved name, matching the existing `sender_id` convention on messages) identifying the OTHER
participant relative to whichever participant is asking. Sourced from the already-denormalized
`user_low`/`user_high` FKs on `Conversation`, so no extra query. Deliberately NOT added to
`serialize_conversation_core` (the realtime `conversation_upsert` fan-out payload), since that value is
per-viewer and would leak the wrong direction across a shared broadcast frame.

## [2.39.2] — 2026-08-02

### Fixed

#### NOTIF-24 — batch provider-todo overlay materialization

Todo derivation now resolves overrides and existing notification/recipient overlays in set queries,
uses conflict-tolerant bulk inserts backed by the existing unique constraints, and bulk-refreshes only
stale content. The 13-todo reference fixture falls from 39 queries on both cold and warm derivations to
8 cold / 3 warm queries. The unread badge now counts the same live todo projection without creating
notification overlays merely to produce its integer.

## [2.39.1] — 2026-08-01

### Fixed

#### MSG-2g — deduplicate multi-participant conversation lists correctly

`GET /messaging/conversations/` now applies the requesting participant's active and archive-state
conditions through the same relation join. Multi-participant conversations therefore appear once,
rather than once per matching participant; `include_archived=true` continues to include the
requesting user's archived participation row.

## [2.39.0] — 2026-08-01

### Fixed

#### MSG-2f — group/broadcast conversation lifecycle: membership reconciliation + idempotency

`create_conversation()` previously always did a blind `Conversation.objects.create(...)` for `group`/
`broadcast`/`managed`, even though the schema already had a `(app,scope,kind,external_key)` unique
constraint for `managed`/`broadcast` — a second call for the same key raised `IntegrityError`. Widened
that constraint to cover `group` too and made keyed creation idempotent: an authorized actor
re-opening an existing keyed conversation now joins it (added as a participant, `participant_users`
processed, membership reconciled) rather than either crashing or being silently locked out. Membership
reconciliation (`reconcile_membership`, calling the app-supplied `provision_membership` hook) now runs
for `group`/`broadcast` too, not only `managed`/`object_thread` — both at creation and on every
authorized re-open (`trigger="reconcile"`), so a group/broadcast conversation's membership stays live
instead of frozen at its creation-time snapshot. The realtime `conversation_upsert` frame still
publishes only for a genuinely new conversation, not on every re-open. A migration widens the existing
partial unique constraint (defensive data-preservation step included; no live consumer had used this
code path before this fix, confirmed via `create_conversation`'s single call site). Design doc updated
to document idempotent join-on-reuse and to confirm `MessagingScope.Kind.OBJECT` already generically
supports a per-entity object scope with no dcm change needed — an app's own group-like entity gets a
stable scope via `get_or_create(kind=OBJECT, content_type=..., object_id=...)`, same mechanism any
object scope already uses.

## [2.38.0] — 2026-07-31

### Added

#### MSG-2d — readable thread reply state, managed-conversation identity

Messages now carry viewer-independent `reply_count`/`last_reply_at` (a soft-deleted reply still counts, matching its tombstone rendering), so a freshly-mounted client can tell a root has replies without expanding every thread. The requesting user's own `thread_last_read_at` is added REST-only, on top of the viewer-independent projection, never on a realtime frame. `serialize_conversation` now exposes `external_key`, letting a client distinguish managed/broadcast conversations that otherwise share the same `kind`. Reply counts are annotated/aggregated and thread receipts bulk-fetched per page — no N+1 across a message list.

### Fixed

#### MSG-2e — declared messaging runtime dependencies

Declared `Pillow>=10`, required by the attachment image decode, EXIF-strip, safe re-encode, and thumbnail pipeline, and `cryptography>=42`, which backs messaging encryption at rest. Both were already imported by the messaging package; `cryptography` had previously been supplied only transitively through `django-allauth`.

## [2.37.0] — 2026-07-31

### Added

#### MSG-2c — poll read contract, conversation preview, realtime frame completion

Polls now expose a viewer-independent encrypted core projection in messages and mutation responses, with REST-only `voted_option_ids`; conversations include a bounded decrypted last-message preview. Added commit-safe messaging realtime fan-out for conversation, reaction, poll, receipt, archive, and membership updates while keeping frame payloads viewer-independent.

## [2.36.1] — 2026-07-31

### Fixed

**MSG-2b — scoped first-contact direct messages**

- A scoped direct conversation can now be opened with a target who has no existing `ConversationParticipant` row in the resolved app. Tenant selection remains entirely server-side (`scope.app`, or the single active app for an omitted scope), while the registered `MessagingPolicy.can_open_direct()` hook remains the sole authorization decision for who may be addressed inside that tenant and still runs before any conversation or participant row is created. Self-DMs remain rejected by the core service.

## [2.36.0] — 2026-07-31

### Added

**MSG-2 — shared messaging platform (`django_core_micha.messaging`)**

- New additive-only subpackage implementing the design in `docs/design/messaging-platform.md` (MSG-1): a consumer-agnostic, multi-tenant messaging domain generalized from jg-ferien's local implementation. No app-specific code lives in dcm — every app-specific decision (who may DM whom, who may post, recipient resolution, moderation rights, managed-membership provisioning) goes through an app-registered `MessagingPolicy` protocol.
- **Domain model:** `MessagingApp` (tenant registry), `MessagingScope` (container/object/global anchor), `Conversation` (direct/group/broadcast/managed/object_thread), `ConversationParticipant`, `Message`, `MessageReaction`, `MessageAttachment`, `MessageThreadReceipt`, `Poll`/`PollOption`/`PollVote`, `MessagingAuditEvent` — the four v1-extension seams (object-thread kind, delivered watermark, retention fields, participant channel/archive state) are schema now, per the design.
- **Encryption at rest, fail-closed by construction:** `MESSAGING_KEYRINGS[app_key]` provisions a distinct ordered Fernet ring per app (`MultiFernet`, rotation-capable); registration validates every ring (non-empty, valid keys, no key shared across apps) and refuses to serve an unregistered or invalidly-configured app rather than falling back to plaintext. Message text, poll content, and attachment blobs/thumbnails/filenames are all encrypted under the owning app's ring; the field deliberately does not auto-decrypt on ORM read — decryption only happens after an authenticated policy check, never on hydration.
- **Tenant resolution is server-side, never client-supplied:** a request never carries an `app_key`. Given a scope, the tenant is `scope.app`; given no scope (a global DM), the tenant resolves to the single active `MessagingApp` registration, failing closed (400/409) if zero or more than one exist — the schema stays genuinely multi-tenant while the ambiguous case is a server misconfiguration, not a client-supplied trust input.
- **REST + realtime contract:** the full `/api/messaging/` surface (conversations, direct/group/broadcast/managed/object-thread creation, messages, replies/threads, reactions, polls, read/delivered watermarks, archive/preferences, scope config, unread counts, attachment upload/download) with opaque signed cursor pagination and `Idempotency-Key`/`client_request_id`-based retry safety; realtime frames on the existing Layer-1 `messaging` WebSocket envelope (`push_to_users`) — no new WebSocket consumer, no client-to-server WS path anywhere, matching the design's explicit non-goal.
- **Privacy invariants enforced at the service layer, not just documented:** DMs never expose per-recipient read-receipt detail, even to a caller holding `read_receipt_detail`; the audited break-glass content-read path (`MessagingAuditEvent`, denial included) is unconditionally denied on DIRECT conversations regardless of moderation rights, since that capability governs read-status visibility, not content decryption. Soft-deleted messages clear `body`/`title`/`link_target` (not just `deleted_at`), and the `message_deleted` realtime frame carries only `message_id`/`deleted_at`/`deleted_by` — never content.
- **Attachments:** magic-byte allowlist (PDF, OOXML, ODF, PNG/JPEG/GIF/WebP) via `filetype`-based content-aware detection — including the OOXML/ODF-vs-bare-ZIP distinction, which `filetype` handles by inspecting internal archive members, not just the outer ZIP signature; images are decoded, EXIF-stripped, safely re-encoded, and thumbnailed before encryption; a `MessagingScanHook` seam is defined (no scanner installed in v1); downloads are always authenticated, viewer-gated, `nosniff`, and download-only (no inline rendering, no generic `/media/` exposure).
- **`notify()` gains a new keyword-only `expires_at=` parameter** (the underlying `Notification.expires_at` field and `prune_notifications` janitor query already existed; this exposes the capability through the public API for the first time — closes the NOTIF-21 gap). Messaging's own notification type (`{app_key}.messaging.new_message`, per-app opt-in registration) uses a 30-day TTL and jg's proven recipe verbatim: `email`+`push` only, no `chip`, `feed_visible=False`, sender/muted excluded via live recipient resolution, delivery failure isolated from the durable message (an exception in the notify path is caught and logged, never rolls back the already-committed message). Sensitive preview content (title/body excerpt) travels only through `transient=`, never persisted into `Notification.content`.
- Fully additive: no existing table altered, no existing `notify()` call site's behavior changed (new parameter defaults to `None`, byte-identical existing behavior).

## [2.35.0] — 2026-07-30

### Added

**NOTIF-19 — transient dispatch params + feed-visibility policy**

- `notify()` accepts a new keyword-only `transient=` mapping. Its values reach the email and push dispatchers for rendering but are **never** written to `Notification.content` and never enter the `dedup_key`. This makes "deliver it, but do not persist it" expressible for the first time: a consuming app whose source field is encrypted at rest (jg-ferien's `Message.body`/`title` are Fernet `EncryptedTextField`s with an audited privileged-read path) can now render an excerpt into an email or push without leaving a cleartext copy in an unencrypted table.
- The values travel through the `ctx` parameter that `Dispatcher.deliver` has always declared but that `dispatch()` never populated — no dispatcher signature changed; the seam was already there.
- **`ChipDispatcher` and `PopupDispatcher` deliberately ignore `ctx`.** They broadcast `notification.content` over the WebSocket, so keeping them clean is the point of the feature; a transient value must never reach the wire. Covered by a negative test.
- `_render_content` merges `transient` over `content["params"]` (transient wins on a key collision) into a new dict, leaving the persisted content untouched.
- `_render_content` now logs a warning when a `.format()` call fails and it falls back to the raw source key. The fallback behaviour itself is unchanged — it previously happened silently, which with transient params would ship a literal `{excerpt}` as an email body with no signal.
- `NotificationType` gains `feed_visible: bool = True`, plus an `iter_feed_hidden_type_keys()` accessor. `CanonicalInboxView` and `CanonicalUnreadCountView` now additionally exclude registered types that set it `False`, alongside the existing `category="todo"` exclusion. This lets a type be delivery-only (email/push) without appearing in the canonical bell feed — previously omitting the `chip` channel suppressed only the realtime push, while the REST feed still listed every recipient row.
- **Exclusion is by explicit registration, never by absence.** A `Notification` whose `notification_type` is no longer registered stays visible, so historical rows are unaffected.
- Fully backward compatible: both features default to today's behaviour. A caller passing neither argument produces a byte-identical persisted row, the same dispatch calls (`ctx=None`), and identical feed contents. Verified additionally that `exclude(field__in=<empty set>)` emits no `WHERE` clause at all, so the 13 consumer repos that register no hidden type see no query change.

## [2.34.0] — 2026-07-30

### Added

**NOTIF-12 — popup channel delivery**

- `PopupDispatcher.deliver` now actually delivers instead of logging a "pending" stub: it sends the same `push_to_users(notification_envelope({...}))` shape as `ChipDispatcher`, with a new `"channel": "popup"` field inside the payload so a client can tell the two apart (the envelope itself stays the NOTIF-13 domain-level `"notification"` discriminator — no second envelope value was introduced).
- `ChipDispatcher` gains the same `"channel": "chip"` field for symmetry. Both dispatchers also now include `"recipient_id"` (the `NotificationRecipient` pk) — `feed/mark/` resolves ids against that model, not `Notification`, and only the recipient pk lets a WS-pushed notification be marked seen/dismissed correctly before the next REST feed refresh.
- Backward compatible: a payload with no `channel` field (an app pinned to an older dcm) keeps behaving exactly as before (feed entry + unread increment) on the ucm side.
- **The popup channel ships with zero producers.** No notification type in dcm, jg-ferien, cockpit, hram, spesix, or survey_app declares `eligible_channels: ["popup"]`, so `resolve_channels()` will not route anything to it until an app opts a type in — this release only wires the dispatcher and is inactive until then. Proven end-to-end by a test-local notification type only (`test_dispatch.py`).
- `prefs.py`, `router.py`, and `resolve_channels` are unchanged — popup was already a valid channel there.

## [2.33.0] — 2026-07-30

### Added

**NOTIF-13 — realtime envelope discriminator**

- Every WS payload `push_to_users` sends for this app now additionally carries `"envelope": "notification"`, via a new `delivery.notification_envelope()` authoring helper — additive only, all existing fields (`type`, `notification_id`, `status`, `content`, etc.) are unchanged.
- Lets a consumer's Layer-1 realtime primitive (ucm 2.13.0's `subscribe(envelope, handler)`) route this domain's messages without misreading a second stream (e.g. messaging) as a notification. A payload with no `envelope` field (older dcm) is still treated as a notification by that primitive's default, so this is fully backward-compatible in both directions.
- `push_to_users`'s own signature is unchanged; only the two existing producers (`views.py`'s status-change broadcast, `dispatch.py`'s `ChipDispatcher`) now wrap their payload through the helper before sending.

## [2.32.0] — 2026-07-29

### Added

**`TodoOverride.created_by` audit field**

- Added `created_by` (nullable FK, `SET_NULL`, `related_name="+"`) to `TodoOverride`, migration `0006_todooverride_created_by` — additive, no default touching existing rows, no unique-constraint change.
- Restores audit attribution (which user set an override) that jg-ferien's NOTIF-10 cutover onto canonical `TodoOverride` would otherwise have silently dropped versus the legacy `EventTaskOverride.created_by` it replaced. Never exposed via any API response.

## [2.31.0] — 2026-07-28

### Added

**Cloudflare Turnstile bot-check for fully-open self-signup (SEC-2)**

- New `TURNSTILE_SITE_KEY`/`TURNSTILE_SECRET_KEY` settings (`env(default="")`) and `auth/turnstile.py` (stdlib `urllib` Cloudflare siteverify call, fail-closed on any missing/invalid token, network error, or hostname mismatch against `ALLOWED_HOSTS`).
- Enforced only inside `register_request` when `TURNSTILE_SECRET_KEY` is set AND the signup mode is `self_signup_open` or `self_signup_email_domain` — every other mode, and every consumer that has not configured the secret, is completely unaffected (pure no-op on this bump).
- `build_public_auth_config()` exposes `turnstile_site_key` only when the secret is configured — this is the single signal the frontend (ucm) uses to decide whether to render the widget at all.
- No new dependency (stdlib only); no `AuthPolicy` schema change.

## [2.30.0] — 2026-07-28

### Changed

**`sync-secrets` now has an explicit local/GitHub destination matrix and retires `.env.local`**

- No flags now writes the full, regenerable local `.env` first when `project.yaml` defines a `local` environment, then syncs every `config.bare_server_targets` GitHub environment. This is a behaviour change for existing automation: a bare invocation in a project with a local environment now also overwrites `.env`.
- `--local` writes only that full composed `.env`; `--github` and its alias `--remote` sync all configured GitHub targets without touching `.env`; `--staging`, `--production`, and legacy `--server --secret-target` retain their single-GitHub-target behaviour.
- Local generation now delegates to `generate-env --env local`, so `.env` includes platform and project composition such as ports, `PROJECT_NAME`, `TRAEFIK_ROUTER_RULE`, `app_env`, and resolved secrets. `.env.local` is no longer created.
- When a project has no `local` environment, bare mode reports a skip and continues its GitHub sync; explicit `--local` remains a fatal configuration error.

## [2.29.0] — 2026-07-27

### Added

**NOTIF-8 / NOTIF-8b — shared derived-todo channel**

- Added the generic derived-todo channel: the engine mechanics (due-expression evaluation, windowing, severity, materialization) lifted domain-free into `notifications/todo/`, a code-first provider registry (`register_todo_provider` / `TodoSeed` / `TodoTypeConfig`), and a `TodoOverride` model (per-scope enable + lead-days).
- Todos are canonical `Notification`s in `mode="derived"`: dismiss/done map onto `NotificationRecipient`, the digest sent-log onto `NotificationDelivery` — no parallel status tables.
- Self-healing on read (NOTIF-8b): the `feed/` surface derives currently-emitted todos live (excludes stored `category="todo"` rows), so a todo whose provider stops emitting disappears immediately; the digest scan additionally reconciles/deletes stale todo overlays.
- Added a generic window-scan/digest management command for derived-todo reminders.
- Dormant until a consumer app registers a todo provider — no behavior change for apps that do not.

## [2.28.0] — 2026-07-27

### Added

**NOTIF-5 — canonical notification read API and status synchronization**

- Added the canonical `feed/`, `feed/unread-count/`, and `feed/mark/` endpoints over `NotificationRecipient`, including flattened message content, per-user status filtering, and self-scoped seen/dismissed/done marking.
- Added the stable `notification.status` WebSocket payload contract so status changes synchronize across notification surfaces.
- Retained the legacy swappable-model `inbox/*` endpoints unchanged during the expand-contract transition.

## [2.27.0] — 2026-07-18

### Added

**NOTIF-1 through NOTIF-4 — canonical notifications platform core**

- Added canonical `Notification`, per-user `NotificationRecipient`, and per-channel `NotificationDelivery` records with deduplication, expiry, and category × channel preferences.
- Added code-first notification type policies, preference-aware routing, and the `notify()` authoring API.
- Formalized chip, email, web-push, todo, and popup dispatchers behind a registry with a bounded synchronous retry hook for dispatchers that report a transient failure; a channel failure never aborts sibling channels. No dispatcher currently shipped reports a transient failure (the existing transports swallow per-recipient errors internally), so retry is forward-looking scaffolding for now, not an active behavior on any channel.
- Added `prune_notifications` for expired and retention-aged canonical notifications (90 days by default), including cascading recipient and delivery cleanup.

### Changed

- Replaced the nullable `NotificationDelivery` uniqueness rule with partial constraints so immediate deliveries (`digest_threshold=None`) are race-safe while distinct digest thresholds coexist.

## [2.26.0] — 2026-07-16

### Fixed

- Bound each `/api/healthz` dependency check with a shared deadline, returning a fast 503 with per-check timeout attribution when a dependency stalls. During a sustained DB outage, wedged non-daemon healthz worker threads accumulate at roughly one per Kuma poll interval and are joined at interpreter exit; the request timeout does not bound them, so graceful shutdown relies on the process manager's SIGKILL grace period as a backstop.
- Added app-wide Redis socket/connect timeouts (2s), a Postgres connection timeout (5s), and Postgres TCP keepalives (30s idle, 10s interval, three probes). The keepalives detect a black-holed Postgres peer in roughly 60 seconds, bounding how long a single wedged healthz worker persists; a hard Redis outage now makes cached-db session cache writes fail fast while reads degrade to the database.
- Retried GitHub secret pushes with exponential backoff and now exit non-zero after reporting failed key names.

## [2.25.0] — 2026-07-15

### Added

**`pwa_install` universal onboarding step (registration only — UI lands in
`ui-core-micha`)**

Registers `pwa_install` in `UNIVERSAL_STEP_KEYS` alongside `cookie_consent`,
`complete_name`, and `browser_push`, so it is created with `enabled=True` by
default and independently toggleable per event via the existing
`OnboardingStepConfigView` admin PATCH endpoint — full parity with the other
universal steps. This is a backend registration change only; the actual step
UI (install prompt, `beforeinstallprompt` capture) is implemented in
`ui-core-micha`, gated there behind an explicit per-app opt-in prop so it
does not start appearing in apps that haven't verified their PWA manifest/
icons are actually installable.

## [2.24.0] — 2026-07-13

### Added

**`sync-secrets`: configurable bare-mode server targets**

Bare `sync-secrets` (no arguments) previously always iterated the hardcoded pair
`(staging, production)`. That fits app repos with one server per environment, but
not infra repos like `webapp-management` that manage several named servers — there
the phantom `production` target failed to resolve. `secrets.yaml` may now set
`config.bare_server_targets` to a non-empty list of server target names; bare mode
iterates those in order. Absent the key, behaviour is unchanged (`staging` then
`production`), so app repos are unaffected. Malformed values abort before any sync.

### Fixed

**Missing hard dependencies caused every published-package install (and the
publish CI's own test gate) to crash on import**

`settings_base.py` does a top-level `from corsheaders.defaults import
default_headers` and registers `corsheaders`, `rest_framework`, `channels`,
`allauth` (+ `.mfa`/`.account`/`.socialaccount`/providers), `whitenoise`
(`MIDDLEWARE` + `STORAGES`), and — transitively, via allauth's Google social
provider — `PyJWT` — none of which were declared in `pyproject.toml`'s
`dependencies`. Every consuming app happened to already install these itself,
masking the gap, until the publish workflow's own test gate (added in the
previous commit) installed `django-core-micha` in isolation and failed with
`ModuleNotFoundError: No module named 'allauth'`.

The first fix pass only added `django-environ`, `django-cors-headers`,
`djangorestframework`, `channels`, `channels_redis`, and `django-allauth[mfa]`.
Independent review correctly flagged that the existing test suite never
actually imports `settings_base.py` (`tests/settings.py` hand-rolls a minimal
settings module instead — see `test_channel_layer.py`), so passing tests were
not evidence that `corsheaders`/`whitenoise` were fixed. Added
`tests/test_settings_base_dependencies.py`, a regression test that imports
`settings_base` for real in an isolated subprocess and explicitly resolves
every `MIDDLEWARE`/`STORAGES` backend string (since `django.setup()` alone
does not import those lazily-referenced paths). Running it against the
reviewed fix caught `whitenoise` immediately, and after adding that, a second
gap: `ModuleNotFoundError: No module named 'jwt'` (needed by
`allauth.socialaccount.providers.google`, registered in `CORE_APPS`
unconditionally).

A second independent review pass then found a third, still-latent gap:
`requests` (also required by the Google OAuth2 provider) was only present by
accident, via `django-anymail`'s own unrelated transitive dependency on it —
the exact same masking pattern this whole fix exists to eliminate. Rather than
hand-declaring `requests`/`PyJWT` separately, switched to
`django-allauth[mfa,socialaccount]` — allauth's own `socialaccount` extra
already declares `oauthlib`, `requests>=2.0.0`, and `pyjwt[crypto]<3,>=2.0`
together, which is the exact transitive set `settings_base.py` needs and is
self-documenting instead of hand-rediscovered.

Verified three times over, each via a real disprove-then-reprove cycle in a
freshly created virtualenv (uninstall the package, confirm
`test_settings_base_dependencies.py` fails with the exact expected
`ModuleNotFoundError`, reinstall, confirm the full suite passes again) — for
`whitenoise`, `jwt`, and `requests` in turn. Final verification: a completely
fresh virtualenv, installed purely via `pip install -e ".[test]"` against the
final `pyproject.toml`, full suite green (295 passed). A full AST-based scan
of every top-level third-party import across all of `src/django_core_micha`
(not just `settings_base.py`) found nothing else missing; the one remaining
unscanned import (`asgiref`, used by `notifications/delivery.py`) is safe —
it's an unconditional hard dependency of Django itself, already covered by
`Django>=6.0.5`.

## [2.22.0] — 2026-06-15

### Added

**`/api/healthz`: three new readiness checks — migrations, config, version**

The health endpoint now covers the deploy-error classes that `db` + `cache`
cannot see:

| Check | What it catches | 503 on failure |
|---|---|---|
| `migrations` | Unapplied migrations — schema stale after deploy | yes |
| `config` | Missing critical config keys (e.g. `RESEND_API_KEY` when `EMAIL_PROVIDER=resend`) | yes |
| `version` | `APP_GIT_SHA` env var — stale-image detection for CI | no (info only) |

Implementation notes:

- **migrations**: uses `MigrationExecutor(connection).migration_plan(leaf_nodes)` —
  read-only, no `call_command('migrate')`, one DB query.
- **config**: checks key *presence* only; values are never serialised.
  Which keys are required is derived from live settings (`EMAIL_PROVIDER`,
  `AUTH_METHODS`), so apps without Resend or social login never produce a
  false-503.  Response shape: `{"ok": bool, "missing": ["KEY_NAME", …]}`.
- **version**: `{"version": "<sha>" | null}` at the top level — Kuma/CI can
  assert "running == pushed" without the endpoint knowing the expected SHA.

Response is backward-compatible: `status`, `checks.db`, and `checks.cache`
shapes are unchanged; `migrations` and `config` are new entries in `checks`;
`version` is a new top-level field.

A brief `degraded` window during the migrate-then-up deploy cycle is expected
and acceptable.

## [2.20.0] — 2026-06-11

### Changed

**`sync-secrets` bare invocation syncs both environments**

`sync-secrets` called with no arguments now runs a full GitHub-secrets sync for
`staging` and then `production` in sequence (identical code paths to the explicit
`--server --secret-target <target>` invocations). If the staging pass fails, the
production pass is skipped and the CLI exits non-zero.

Two new shorthand flags are also available:

| Flag | Equivalent to |
|---|---|
| `--staging` | `--server --secret-target staging` |
| `--production` | `--server --secret-target production` |

Explicit invocations (`--server --secret-target <target>`, `--local`) are
unchanged. Note: bare `sync-secrets` now mutates both GitHub environments on
every call — use the explicit flags when you only want to touch one.

## [2.19.0] — 2026-06-10

### Added

**Redis-backed sessions (`cached_db` on Redis db 2)**

`settings_base` now configures `CACHES["default"]` using Django's built-in
`RedisCache` backend, pointing at `redis://<REDIS_HOST>:6379/2` (db 2 — db 0
is used by the Channels pubsub layer and Celery broker in consumer apps; db 1
is commonly used by Celery result backends). `SESSION_ENGINE` is set to
`django.contrib.sessions.backends.cached_db` so session reads are served from
Redis while writes still hit Postgres. A Redis flush therefore costs only cache
misses, never logouts. No new infrastructure is required: all consumer apps
already declare a hard dependency on Redis via the Channels layer.

### Migration

- **No code change required** in consumer apps — the settings are applied
  automatically via `settings_base`.
- The Redis instance of each consumer app will start serving session reads on
  **db 2**. Apps that pin `maxmemory` on their Redis instance should account for
  the additional session key space (typically small, proportional to active
  concurrent sessions).
- The test settings override `CACHES` to `LocMemCache` so the CI test suite
  remains green without a Redis instance.

## [2.18.2] — 2026-06-10

### Fixed

**Query explosion in `BaseUserSerializer` for admin users**

`_admin_policy_satisfied` re-fetched the auth policy from the DB on every call —
~10x per `/api/users/current/` serialization (8 ui_permissions helpers +
`can_manage_support_agents` + `security_state`). Now memoized per request
(`request._dcm_admin_policy_cache`, invalidated by `set_security_level`).
`get_user_security_state` now reads all authenticator types in one query
instead of three `.exists()` calls. Permission semantics unchanged.

## [2.18.0] — 2026-06-09

### Added

**Pluggable Mail-Transport — `EMAIL_PROVIDER`**

`settings_base` now selects the email backend via the `EMAIL_PROVIDER` env var:

| `EMAIL_PROVIDER` | Backend | Required env vars |
|---|---|---|
| *(empty)* | `console` (IS_LOCAL/DEBUG) · `smtp` (otherwise) | same as before |
| `console` | Django console backend | — |
| `smtp` | Django SMTP backend | `EMAIL_HOST`, `EMAIL_PASSWORD` |
| `resend` | anymail Resend backend | `RESEND_API_KEY` |
| `postmark` | anymail Postmark backend | `POSTMARK_SERVER_TOKEN` |

**No crash on missing credentials.** When `EMAIL_PROVIDER` is set but the required credential is absent, a `warnings.warn` + `logger.warning` is emitted and the backend falls back to console — the app always boots.

**`EMAIL_PORT` / `EMAIL_USE_TLS`** now carry explicit defaults (`587` / `True`) at the call site; API-transport providers no longer crash when these vars are absent.

**`DEFAULT_FROM_EMAIL`** is now configurable via `env("DEFAULT_FROM_EMAIL", default=EMAIL_HOST_USER)`.

### Migration

- No change required for existing apps (no `EMAIL_PROVIDER` set → identical behavior).
- API transports (Resend/Postmark): set `DEFAULT_FROM_EMAIL` explicitly to your verified sender address (e.g. `DEFAULT_FROM_EMAIL=noreply@km-h.ch`) — `EMAIL_HOST_USER` will be empty for these providers and would produce an invalid From address.
- `django-anymail>=10` is now a required dependency; it is included automatically when bumping `django-core-micha`.

## [2.17.4] — 2026-06-02

### Fixed

**Auditlog — `AuditEvent.objects.create()` failure breaks outer DB transaction**

When `metadata` contained a non-JSON-serializable value (e.g. a raw `UUID` from a `context_resolver` that forgot `str()`), the `TypeError` from psycopg2's JSON adapter propagated through Django's `mark_for_rollback_on_error` context manager inside `_save_table`, setting `connection.needs_rollback = True`. The `except Exception` block in `_create_audit_event` then caught the error and logged it, but the outer transaction was already poisoned — every subsequent query in the same test (or request) failed with `TransactionManagementError`.

Fix: wrap `AuditEvent.objects.create()` in `transaction.atomic()`. Inside an existing transaction this creates a savepoint; if the create fails, only the savepoint is rolled back and the outer transaction remains intact.

### Migration required

- App bump `django-core-micha` → `==2.17.4` in `backend/requirements.txt`. No data migration.
- App `context_resolver` lambdas that return FK IDs should wrap with `str(...) if ... is not None else None` to avoid silent audit-write failures.

## [2.17.3] — 2026-05-31

### Fixed

**WebSocket channel layer — periodic `redis.exceptions.TimeoutError` crashing consumers**

`CHANNEL_LAYERS` used `channels_redis.core.RedisChannelLayer`, whose BRPOP-based receive loop raises `redis.exceptions.TimeoutError` ("Timeout reading from redis:6379") on idle WS connections with current redis-py / Python 3.14. Consumers crashed in a ~5s `WSDISCONNECT` loop, flooding logs and breaking live updates.

Switched to `channels_redis.pubsub.RedisPubSubChannelLayer`, which uses a persistent SUBSCRIBE instead of polling. All consumers across apps use only group semantics (`group_add`/`group_discard`/`group_send`), which the pub/sub layer fully supports — no consumer changes required.

### Migration required

- App bump `django-core-micha` → `==2.17.3` in `backend/requirements.txt`, then redeploy. No data migration.

Behavioural notes for WS-using apps (none of the current apps are affected — all use group-only consumers via standard ASGI dispatch):

- **Fire-and-forget:** no per-channel message capacity/backpressure. Apps relying on `channel_layer.receive()` on individual channels would need review.
- **No `group_expiry` TTL:** group membership is in-process and cleaned up on `disconnect()` (`group_discard`). A hard process crash leaves stale membership until restart — the old layer's 24h TTL had no equivalent here. Immaterial for short-lived connections.
- **Strip legacy `CONFIG` keys** from any app-level `CHANNEL_LAYERS` override before bumping: `RedisPubSubChannelLayer` rejects `expiry` / `group_expiry` / `capacity` / `channel_capacity` with a `TypeError` at consumer startup.
- **`group_add` requires standard ASGI dispatch:** the pub/sub layer registers the channel via `new_channel()` during dispatch; tests that poke the channel layer directly (outside `WebsocketCommunicator`) must call `new_channel()` before `group_add()`.

## [2.17.2] — 2026-05-31

### Fixed

**S212 follow-up — `ACCOUNT_RATE_LIMITS` 500 on every login (`ratelimit configured per user but used anonymously`)**

The S212 rate-limit config used the `/user` rate key for actions that allauth evaluates in an anonymous context. allauth consumes the `login_failed` limit inside `pre_authenticate` (before any user is known); a `/user` component there raises `ImproperlyConfigured`, surfacing as **HTTP 500 on every login attempt** in non-local environments. `password_reset` and `confirm_email` were affected the same way (both reachable while logged out).

Changed the anonymous-context limits to key on `/ip` and `/key` (the submitted identifier) instead of `/user`:

- `login_failed`: `5/5m/ip,10/h/user` → `5/5m/ip,10/h/key`
- `confirm_email`: `3/h/user` → `3/h/key`

Also fixed a latent typo: the reset-password limit was keyed `password_reset`, which is **not** an allauth action name — allauth merges this dict over its defaults and silently ignores unknown keys, so the entry had never taken effect (allauth's own `20/m/ip,5/m/key` applied instead). Renamed to the canonical `reset_password` and made it anonymous-safe: `5/h/ip,3/h/key`.

`reauthenticate` and `manage_email` keep `/user` (only reachable when authenticated). The dict is now exposed as `ACCOUNT_RATE_LIMITS_DEFAULTS`, and the regression test guards both the anonymous-context invariant and that every action name matches an allauth canonical key.

### Migration required

- App bump `django-core-micha` → `==2.17.2` in `backend/requirements.txt`, then redeploy. No data migration.

## [2.16.0] — 2026-05-28

### Added

**S211 / S212 / S213 — Audit-Log-Erweiterung: AuthN-Events, Brute-Force-Mitigation, DRF-AuthZ-Logging**

#### S211 — AuthN-Events persistent loggen

New signal receivers in `django_core_micha.auth.signals` create `AuditEvent` entries for every authentication lifecycle event. All events store a k-anonymised IP (`/24` for IPv4, `/48` for IPv6), a coarse UA family, and a session-key digest (sha256[:16]) — no full IP, no full UA string, no session secret.

New `event_type` strings (searchable in `AuditEvent.event_type`):

- `users.user.logged_in` — successful login
- `users.user.logged_out` — explicit logout
- `users.user.login_failed` — failed login attempt; metadata contains `credential_hash` (sha256[:8] of lowercased input), never plaintext
- `users.user.password_changed` — password updated while logged in
- `users.user.password_set` — password set for the first time (social-only → local)
- `users.user.password_reset` — password reset via email link
- `users.user.email.confirmed` — email address confirmed; metadata contains `email_domain`
- `users.user.email.added` — additional email address added; metadata contains `email_domain`
- `users.user.email.removed` — email address removed; metadata contains `email_domain`
- `users.user.mfa.authenticator_added` — MFA method enrolled; metadata contains `authenticator_type` (e.g. `totp`, `webauthn`, `recovery_codes`) — no secret/seed
- `users.user.mfa.authenticator_removed` — MFA method removed
- `users.user.mfa.authenticator_reset` — MFA method reset (e.g. recovery codes regenerated)
- `users.user.social.added` — social account linked; metadata contains `provider` + `uid`
- `users.user.social.removed` — social account unlinked
- `users.user.social.updated` — social token refreshed

MFA signal connections are deferred to `AppConfig.ready()` so the signals module is importable even when `allauth.mfa` is not in `INSTALLED_APPS`.

New helpers in `django_core_micha.auth._audit_helpers`: `_client_ip`, `_ua_family`, `_session_key_digest`, `_credential_hash`.

#### S212 — Failed-Login-Tracking / Brute-Force-Mitigation

Added `ACCOUNT_RATE_LIMITS` to `settings_base.py` using allauth's built-in Redis-backed rate limiter. Disabled in `IS_LOCAL` environments to avoid dev/test friction.

Configured limits:

| Key | Limit |
|---|---|
| `login_failed` | `5/5m/ip, 10/h/user` |
| `login` | `30/m/ip` |
| `signup` | `10/h/ip` |
| `password_reset` | `5/h/ip, 3/h/user` |
| `reauthenticate` | `10/m/user` |
| `confirm_email` | `3/h/user` |
| `manage_email` | `10/h/user` |

#### S213 — DRF AuthZ-Denial-Logging

Extended the existing `custom_exception_handler` in `django_core_micha.auth.exception_handler` to persist `AuditEvent` entries for access-control failures:

- `drf.not_authenticated` (HTTP 401)
- `drf.permission_denied` (HTTP 403)
- `drf.throttled` (HTTP 429) — metadata includes `retry_after` in seconds

All three include `view` (class name), `action` (ViewSet action or `None`), `method`, `path`. Actor is set to the authenticated user where available, `None` for anonymous. Audit write failures are logged but never abort the response.

### Migration required

None — all changes are signal receivers and settings. No new models.

## [2.15.1] — 2026-05-28

### Fixed

**S198 / auditlog — `models.E034` index-name-too-long blocked all consumer apps from migrating after dcm 2.15.0 bump**

The `AuditEvent` index `auditlog_event_type_created_idx` (31 characters) exceeded Django's default 30-character limit for index names. Django's system-check failed with `models.E034` before migrations could run, breaking deploys in every app that bumped to dcm 2.15.0. Renamed to `auditlog_evtype_created_idx` (27 chars); since 2.15.0 had not yet successfully deployed anywhere in production (the index never landed in any database), the initial migration is edited in place rather than chaining a rename-migration.

### Migration required

- App bump `django-core-micha==2.15.0` → `django-core-micha==2.15.1` in `backend/requirements.txt`.
- No data migration; the renamed index lands cleanly on first migrate.

## [2.15.0] — 2026-05-28

### Added

**S198 — Platform AuditLog (`django_core_micha.auditlog`)**

New app providing a reusable business-audit-event pattern for all platform apps.

- `AuditEvent` model with actor FK, `event_type`, `metadata` JSON (model, object_id, action, changes, before, after, request_id), `created_at`
- `register(model, redact_fields, context_resolver)` API — apps declare tracked models in `<top_app>/audit_config.py`, loaded automatically via `AuditlogConfig.ready()`
- `AuditlogActorMiddleware` — sets actor + request_id ContextVars per request (X-Request-ID header, falls back to generated UUID)
- Field-diff via pre/post-save signals; raw state captured, PII redaction applied before persistence (so PII-only changes are still recorded as events)
- `prune_audit_events` management command — `--days` override, `--dry-run`; default from `AUDITLOG_RETENTION_DAYS` setting (default 730 days)
- `AUDITLOG_RETENTION_DAYS` added to `settings_base.py` (env-tuneable per app)
- `AuditlogActorMiddleware` wired into `settings_base.py` MIDDLEWARE after `AuthenticationMiddleware`

## [2.14.0] — 2026-05-22

### Added

**S112 — WebSocket Permission Framework (`django_core_micha.auth.ws_permissions`)**

- `BaseSecureConsumer` — base Django Channels consumer with built-in permission checks
- `IsAuthenticated`, `IsObjectOwner`, `AllowAnonymous` permission classes
- `WSPermissionInventory` — startup check that all consumers declare permissions
- `generate-env` script: `ENV_TYPE` now defaults to `production` (fail-safe)
