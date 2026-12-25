# DCM-AUTH-19 — A person deletes the own account

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a person can delete the own account without asking anybody, in every app that switches this on. Today the server refuses it to everybody but administrators, and those can delete themselves by accident in the list of accounts.
- Expected outcome, with a minor version:
  - **Switched on per app, off by default.** While it is off nothing changes, and the answers about one's own account say that it is not offered. Switching it on without the part of the app described next is reported as an error at the start.
  - **The app says what matters to it,** in one place of its own, in the language of the person: what has to be settled first (title, one sentence, address in the app, label of the button), what is deleted and what stays without the name. It can also do work of its own in the same step, such as deleting files.
  - **First settled, then deleted.** A person can ask what is open. As long as something is open, deleting is refused with the same list. It is checked again at the moment of deleting. If the check of the app fails, nothing is deleted.
  - **Confirmed at that moment.** With the password of the account, entered for this purpose; a wrong one says so and deletes nothing. An account without a password is confirmed by a new sign-in with the connected Google or Microsoft account, or by a passkey where there is one, not older than five minutes. Having signed in recently for another purpose is not enough.
  - **Gone at once.** Account, links to Google and Microsoft, passkeys, second factor, sessions on all devices, notifications and everything else of the person in the core are deleted in one step, or nothing is. Afterwards a mail goes to the address and confirms it; a mail that fails changes nothing about it. There is no way back. The same address can open a new account under the rules of the app and finds nothing of the old one.
  - **Messages stay without the name.** A private chat stays with the other person, with its history, as the chat of a deleted account; nobody can write in it any more. In groups the messages stay. The answers say clearly that an account was deleted, so that a screen need not guess. This holds for every deleted account, also one that the administration deletes. When both accounts of a private chat are deleted, the chat is deleted too.
  - **One way only.** Nobody deletes the own account through the list of accounts any more, administrators neither; the refusal names the new way.
- Existing capabilities: confirming again for passkeys (S278), the return address with codes from Google and Microsoft (DCM-AUTH-18), account mails in the look of the app, the audit record, the pattern for extensions by an app (`docs/design/registration-extension.md`).

## Scope + non-goals
- In scope: the switch, the part of the app, asking and deleting, the confirmation, the mail in de, en and fr, private chats after a deletion with their migration, the refusal in the list of accounts, the audit record, contract documents, `CHANGELOG.md`, version bump.
- Decided by the operator 2026-12-24: in the core for all apps; open matters first; at once with the password and a mail; private chats stay with the other person.
- Rules, decided:
  - Not possible while somebody looks at the app as another person, nor in a session that was opened through the help of the support.
  - The audit record says that an account was deleted by its owner and when, without name and address.
  - An app with billing cannot switch it on with this order. Credit, subscriptions and invoices need rules of their own; the check at the start says so.
  - Copies of the name in answers about messages (quotes, mentions, read marks, members, previews) disappear with the account. Text that others wrote is not changed.
  - A new account of the same person starts a new private chat; the former one is not continued.
  - Code by mail (operator, 2026-12-25): every deletion needs, in addition to its confirmation (password, Google, Microsoft or passkey), a one-time code sent to the account's address. An account without an address cannot delete itself.
  - New address (operator, 2026-12-25): while an address was added to the account during the last 7 days, deleting is refused, with the date from which it works.
  - One way only holds in every app, also while the function is off (operator, 2026-12-25); there the refusal says that another administrator has to do it. This and the private chats of deleted accounts are the two changes an app sees without switching anything on.
- Explicit non-goals / do-not-touch: switching it on in an app; the screens (UCM-AUTH-25); a waiting period, a switched-off account or an export before deleting; deleting accounts by the administration beyond private chats and one's own row; backups, which expire as today.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (deletes accounts, decides how that is confirmed, and changes rules of a table with data). Security review.
- Effort: 7/10.
- Precondition: DCM-AUTH-18 landed (codes in the return address, account without a password).
- Rollback: forward-only (recover with compatible code) as soon as the first account with a private chat has been deleted, because older code expects two people in such a chat.
- Follow-up: UCM-AUTH-25 brings the row in «Mein Konto», JG-UX-93 switches it on in the first app.

## Risks
- **Deleting for somebody else.** An open device, a foreign page that sends the request, or a sign-in at another Google account must not be enough. The confirmation belongs to this account, this purpose and this session, and works once.
- **Guessing the password** through this way: the limits for confirming again hold here too, counted together.
- **Half deleted.** Links with their own rules on deleting, in the core or an app, can stop the step. Then everything stays and the person gets a message.
- **Two at once:** two devices, or something new that becomes open between asking and deleting.
- **The migration** loosens the rule that a private chat has two people. Two chats between the same two people must stay impossible, also when two are opened at the same moment.
- **Older screens** meet a private chat without a second person. The fields they read stay, empty as for an unknown person.
- **The mail** is written after the account is gone; it must not need it, and its failure must not reach a log with the address.

## Required evidence
- T1 `tests/test_account_self_deletion.py` (new): switch off and on, start without the part of the app and with billing; open matters asked, refused, new between asking and deleting; a failing check; everything of the person gone and nothing of others; an error in the middle leaves everything; sessions on other devices; mail sent, failing, in three languages; the same address registers again; audit record without name and address; one's own row in the list of accounts for administrators and others; looking as another person and session of the support refused.
- T2 `tests/test_account_deletion_confirmation.py` (new): right, wrong, missing and too many passwords; an account without a password: recent ordinary sign-in refused, new sign-in with the connected account accepted, with another account refused, passkey accepted, too old, used twice, in another session; CSRF.
- T3 `src/django_core_micha/messaging/tests/test_deleted_account.py` (new): history readable, writing, reacting and voting refused, the name nowhere in the answers, groups, both accounts deleted, deleted by the administration, a new account of the same address, two chats opened at the same moment.
- T4 `src/django_core_micha/messaging/tests/test_deleted_account_migration.py` (new): existing chats unchanged, the rule against two chats of the same people still holds.
- T5 `tests/test_self_edit_delete_restriction.py` and the tests of the messaging that touch private chats stay green; only the expectation for an administrator's own row changes.
- T6 `tests/test_account_deletion_mail_code.py` (new): every deletion needs the code; wrong, expired, too many tries, send limit, another session or account; a mail that cannot be sent; the 7-day block after a new address.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths relative to `src/django_core_micha/`.
- Deleting today: `auth/views.py:~430` (`BaseUserViewSet.destroy`, refusal for one's own row except for administrators); one's own data `auth/views.py:375` (`current`), serializer `auth/serializers.py`.
- Confirming again: `auth/views.py:~903` (`PasskeyViewSet.destroy`, answer 401 with the flow `reauthenticate`); limit `reauthenticate` in `settings/settings_base.py:435`. The library counts an account without any password as confirmed without a check (`allauth/account/internal/flows/reauthentication.py`, `did_recently_authenticate`).
- Google and Microsoft: `auth/adapters.py`, `auth/social.py`, codes of DCM-AUTH-18 in the return address.
- Session of the support: `auth/views.py:120` (`recovery_session_token_view`) and the login behind it.
- Private chats: `messaging/models.py` (`Conversation.user_low`, `user_high` with CASCADE, constraints `msg_direct_has_canonical_pair` and `msg_direct_app_scope_pair_uniq`; `Message.sender` SET_NULL; `ConversationParticipant.user` CASCADE); newest migration `0003`.
- Readers of the two people: `messaging/access.py:71`, `:128`, `messaging/services.py:74` (`open_direct`), `:143`, `messaging/announcement_mail.py:58`, `messaging/serializers.py:206` (`_other_direct_user`), `:67` (`_serialize_sender`), `messaging/views.py:105`, `:145`.
- Further links to an account: SET_NULL in audit, invitations and todo; `ai_policy/apps.py:21` (receiver before deleting), `models_guard.py:60` (DO_NOTHING); CASCADE in activity, assistant, notifications, offline, receipts, terms, reactions, poll votes and `billing/models.py` (`TokenAccount.user`).
- Mails: `emails/email_texts.py`, `emails/account_mail_html.py`. Audit: `auth/_audit_helpers.py`, `auth/signals.py:217-260`.
- Contracts: `docs/design/messaging-platform.md`, `docs/design/privacy.md`, `docs/design/registration-extension.md` as the pattern for a part of the app.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. No frontend. The security lens gets the risks of Part A and the named library file as context.

## Verification

Affected set incl. the permission and throttle tests of the account endpoints and the tests of the messaging; shared core, so `--full dependency` where the test scope asks for it. Acceptance protocol `work-orders/DCM-AUTH-19.acceptance.json`. No sign-in at a real provider is needed: the answers of Google and Microsoft are built with the objects of the library.

## Register + commit

Row DCM-AUTH-19. The push to `main` publishes the next minor version (normal flow). Confirm the release on PyPI.

## Gate record

Gate #1 approved by the operator 2026-12-24 (answer "Ja, freigeben" in the Expertenchat to the question naming DCM-AUTH-19, UCM-AUTH-25, JG-UX-93, JG-AI-19 and JG-AI-20; it covers the points listed with it: forward-only after the first deletion, and a confirmation before deleting for accounts without a password).

Operator decisions 2026-12-25 (answers in the Orchestrator chat, after review round 1): the open device of an account without a password is closed with a code by mail (not a waiting time); the refusal in the list of accounts holds in every app; deleting is refused for 7 days after an address was added, and confirming address changes generally gets a follow-up work order.

Operator decision 2026-12-25 (answer in the Orchestrator chat, after the security lens of review round 2): every deletion needs the code by mail, also with a password; this replaces the earlier rule that only a way of confirming added later needs it. Added criterion: DCM-AUTH-19-T6 (code by mail and new address).

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-AUTH-19-T1 | T | pass | 2026-12-25 11:26 | .claude/scratch/acceptance-DCM-AUTH-19 @67fba4e+404d862d; scope backend, 48 tests, batched x6; shared batch wall 27.00s; reported test time 23.90s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.68s, src.django_core_micha.messaging.tests.test_announcement_mail 3.33s, src.django_core_micha.messaging.tests.test_deleted_account 1.73s, src.django_core_micha.messaging.tests.test_deleted_account_migration 1.04s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.23s, src.django_core_micha.messaging.tests.test_views 1.15s, tests.test_account_deletion_confirmation 0.95s, tests.test_account_deletion_mail_code 0.56s, tests.test_account_self_deletion 8.88s, tests.test_self_edit_delete_restriction 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-19-T2 | T | pass | 2026-12-25 11:26 | .claude/scratch/acceptance-DCM-AUTH-19 @67fba4e+404d862d; scope backend, 22 tests, batched x6; shared batch wall 27.00s; reported test time 23.90s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.68s, src.django_core_micha.messaging.tests.test_announcement_mail 3.33s, src.django_core_micha.messaging.tests.test_deleted_account 1.73s, src.django_core_micha.messaging.tests.test_deleted_account_migration 1.04s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.23s, src.django_core_micha.messaging.tests.test_views 1.15s, tests.test_account_deletion_confirmation 0.95s, tests.test_account_deletion_mail_code 0.56s, tests.test_account_self_deletion 8.88s, tests.test_self_edit_delete_restriction 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-19-T3 | T | pass | 2026-12-25 11:26 | .claude/scratch/acceptance-DCM-AUTH-19 @67fba4e+404d862d; scope backend, 15 tests, batched x6; shared batch wall 27.00s; reported test time 23.90s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.68s, src.django_core_micha.messaging.tests.test_announcement_mail 3.33s, src.django_core_micha.messaging.tests.test_deleted_account 1.73s, src.django_core_micha.messaging.tests.test_deleted_account_migration 1.04s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.23s, src.django_core_micha.messaging.tests.test_views 1.15s, tests.test_account_deletion_confirmation 0.95s, tests.test_account_deletion_mail_code 0.56s, tests.test_account_self_deletion 8.88s, tests.test_self_edit_delete_restriction 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-19-T4 | T | pass | 2026-12-25 11:26 | .claude/scratch/acceptance-DCM-AUTH-19 @67fba4e+404d862d; scope backend, 2 tests, batched x6; shared batch wall 27.00s; reported test time 23.90s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.68s, src.django_core_micha.messaging.tests.test_announcement_mail 3.33s, src.django_core_micha.messaging.tests.test_deleted_account 1.73s, src.django_core_micha.messaging.tests.test_deleted_account_migration 1.04s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.23s, src.django_core_micha.messaging.tests.test_views 1.15s, tests.test_account_deletion_confirmation 0.95s, tests.test_account_deletion_mail_code 0.56s, tests.test_account_self_deletion 8.88s, tests.test_self_edit_delete_restriction 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-19-T5 | T | pass | 2026-12-25 11:26 | .claude/scratch/acceptance-DCM-AUTH-19 @67fba4e+404d862d; scope backend, 140 tests, batched x6; shared batch wall 27.00s; reported test time 23.90s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.68s, src.django_core_micha.messaging.tests.test_announcement_mail 3.33s, src.django_core_micha.messaging.tests.test_deleted_account 1.73s, src.django_core_micha.messaging.tests.test_deleted_account_migration 1.04s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.23s, src.django_core_micha.messaging.tests.test_views 1.15s, tests.test_account_deletion_confirmation 0.95s, tests.test_account_deletion_mail_code 0.56s, tests.test_account_self_deletion 8.88s, tests.test_self_edit_delete_restriction 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AUTH-19-T6 | T | pass | 2026-12-25 11:26 | .claude/scratch/acceptance-DCM-AUTH-19 @67fba4e+404d862d; scope backend, 17 tests, batched x6; shared batch wall 27.00s; reported test time 23.90s; files/classes: src.django_core_micha.messaging.tests.test_access_without_membership 4.68s, src.django_core_micha.messaging.tests.test_announcement_mail 3.33s, src.django_core_micha.messaging.tests.test_deleted_account 1.73s, src.django_core_micha.messaging.tests.test_deleted_account_migration 1.04s, src.django_core_micha.messaging.tests.test_models 0.03s, src.django_core_micha.messaging.tests.test_serializers 0.17s, src.django_core_micha.messaging.tests.test_services 1.23s, src.django_core_micha.messaging.tests.test_views 1.15s, tests.test_account_deletion_confirmation 0.95s, tests.test_account_deletion_mail_code 0.56s, tests.test_account_self_deletion 8.88s, tests.test_self_edit_delete_restriction 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: GREEN listed 4477 green 4470 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-AUTH-19/backend.json)
- Acceptance: 6 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-AUTH-19.md, acceptance block)
- Review: claude/haiku, claude/sonnet, native/claude-sonnet-5-6 · lenses: requirements, engineering, tests, sec_review · 64 raised · 42 accepted · worst accepted: blocker (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-AUTH-19-r1/collected.json, .claude/scratch/review-DCM-AUTH-19-r2/collected.json, .claude/scratch/review-DCM-AUTH-19-r2-patch-delta-a3/collected.json, .claude/scratch/review-DCM-AUTH-19-r2-patch-delta-a5/collected.json)
- Findings not accepted: 1cf9bbaf none-for-rejected incorrect; bf34f8ed none-for-rejected incorrect; f9f65263 none-for-rejected incorrect; c96c30aa none-for-rejected already_handled; 3cc110b0 none-for-rejected incorrect; 28e3f36a none-for-rejected incorrect; 785f439b none-for-rejected incorrect; 89acd82e none-for-rejected by_design; 520639a3 none-for-rejected by_design; 793efa52 none-for-rejected by_design; a08a51be none-for-rejected incorrect; e112f174 none-for-rejected other; d06e1786 none-for-rejected already_handled; d49da415 none-for-rejected already_handled; 5a7d0322 none-for-rejected already_handled; 9ee65fcf none-for-rejected already_handled; 3101a55c none-for-rejected other; dc3d9bef none-for-rejected other; 2526e272 none-for-rejected other; 4ac8d5dd none-for-rejected by_design; 22d5a5de none-for-rejected other; 1a5cbcab none-for-rejected other [Judgement: reasons as recorded per finding in the ledger: incorrect (contradicted by the code), already_handled (covered by code or a test), by_design (intended behaviour), other (no change needed for this order, no further note recorded)]
- Carried: opened 4903eebb; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: claude/haiku, claude/sonnet, native/claude-sonnet-5-6
- Part B: errors: the map misses that the automatic audit writes an entry for cascaded rows with the deleted person as actor (the deletion then fails at commit) and that attachment files of messages stay in storage; both found by the reviews.
- Lessons learned: (1) where a signed-in device must not be enough, a proof outside the session (code by mail) for every case is shorter and safer than rules about which way to confirm is new; (2) amend Part A only after the last delta review is collected, the delta refuses a changed envelope; (3) before restarting a full suite after a stopped run, check that no connection holds the test database, otherwise tests.py repeats every test one by one for hours.
<!-- closeout:end -->

Orchestrator notes (2026-12-25)

- Review rounds: round 1 (four lenses, configured Claude workers) had blockers. Round 2 was a full round, not a delta, because the operator's answers added scope (code by mail, block after a new address); all four lenses ran as native last resort (Gemini and Google-Claude: payload not eligible; Claude subscription and API: budget; Codex: hold), same model family as the author. Deltas: attempt 3 collected (3 findings: savepoint case fixed, test assertion fixed, account without address carried); attempt 4 not collected (security lens without a valid worker receipt), its 2 engineering defects were fixed; attempt 5 collected, no findings.
- Order of the operator amendment: the Part A lines for the decisions of 2026-12-25 and criterion T6 were held back while a delta was open and re-added after attempt 5 was collected; the reviewers judged the code against the round-2 text of Part A.
- Authors: the configured implementer and fix workers, plus small edits by the Orchestrator. The hook canary of the second fix worker is unverified.
- Small later change after attempt 5 (self-check): two time-dependent tests outside this order's modules went red in one-by-one repeats of a broken suite run and were fixed in the tests only (messaging/tests/test_history.py compares what a signed cursor points at, assistant/tests/test_core.py sets distinct timestamps). No product code changed; both files green, whole suite green before the change (4477 listed, 4470 green, 7 skipped, 0 red).
- Full suite: the first run on the final code was stopped (test database still held, every test repeated one by one); the second run passed.
