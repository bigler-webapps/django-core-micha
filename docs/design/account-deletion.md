# A person deletes the own account (5.10.0, DCM-AUTH-19)

A person deletes the own account without asking anybody, in every app that switches it on. Off by
default. While it is off the routes below answer `404`; two changes of 5.10.0 hold in every app all
the same: nobody deletes the own row in the list of accounts, and a private chat of a deleted
account stays with the other person (`messaging-platform.md`). Screens are built from this document
(UCM-AUTH-25, and an app's own), so every status and code of the client contract is named here.

Routes are those of the app's `BaseUserViewSet` mounted in its URL configuration, shown as
`.../users/`. They answer JSON, need the session cookie and, for `POST`, the `csrftoken` cookie as
`X-CSRFToken` (`GET /api/csrf/` sets it). They accept session authentication only: a request
without CSRF is `403`, a request without a session is `403`.

## What an app provides to switch it on

```python
# settings
ACCOUNT_DELETION_ENABLED = True
ACCOUNT_DELETION_POLICY = "myapp.account_deletion.MyDeletionPolicy"

# myapp/account_deletion.py
from django_core_micha.auth.account_deletion import AccountDeletionPolicy, Description, OpenMatter

class MyDeletionPolicy(AccountDeletionPolicy):
    def open_matters(self, *, user, language):          # required
        ...  # list[OpenMatter]; [] when nothing is open
    def describe(self, *, user, language):              # required
        return Description(deleted=("...",), kept=("...",))  # tuples of texts
    def is_impersonating(self, *, request):             # required
        return False  # True while somebody looks at the app as another person
    def delete_own_data(self, *, user):                 # optional
        ...  # the app's own work in the same step
```

- `django_core_micha.auditlog` must be installed: the time an address was added to an account, and
  the deletion itself, are recorded and read there. The 7-day block after a new address (below) reads
  that entry, so an app that keeps audit entries for less than seven days shortens the block: an
  entry that is gone counts as never written.
- `language` is `de`, `en` or `fr` (the person's profile language, else `LANGUAGE_CODE`, else `en`);
  every text the app returns is in that language.
- `OpenMatter(code, title, summary, path, action_label)`: `code` stable and language independent,
  `title`, `summary` (one sentence), `path` the address in the app where it is settled (starts with
  exactly one `/`, without spaces or control characters), `action_label` the label of the button.
  An empty text, or a path that is not an address in the app, makes the check fail: nothing is
  deleted.
- `describe` answers what is deleted and what stays without the name (`Description.deleted`,
  `Description.kept`, texts).
- `delete_own_data(user)` runs inside the deleting transaction, before the account goes, after the
  last check of the open matters. It may delete rows of the app; for files register the removal
  with `transaction.on_commit`. If it raises, nothing is deleted. A callback that fails after the
  commit does not change the answer (the account is gone) and does not keep the sessions from being
  ended, the mail from being sent or the core's removal of the files of a private chat nobody is
  left in (the core registers these before `delete_own_data` runs); Django drops the callbacks
  registered after a failing one, so register the app's own with `robust=True`. A failing or
  blocking step is logged with the kind of error and the places in the code (file, line,
  function), never with the message, which can carry an address.
- The automatic model audit (models registered for audit logging) writes nothing while the account
  is being deleted, also for the app's rows.
- Every deletion rule of the app's own models that points at the account (`PROTECT`,
  `RESTRICT`, a `pre_delete` receiver that raises) stops the step: everything stays (see `409`
  below). Rows with `CASCADE` or `SET_NULL` go with the account.
- Switching it on without `ACCOUNT_DELETION_POLICY`, with a class that is not an
  `AccountDeletionPolicy` or does not implement the three required methods, with
  a value that is not `True` or `False`, in an app that has billing
  (`django_core_micha.billing` installed: credit, subscriptions and invoices need rules of
  their own) or without `django_core_micha.auditlog` fails the system checks `dcm_auth.E001`
  (policy), `dcm_auth.E002` (billing), `dcm_auth.E003` (value) and `dcm_auth.E004` (audit log) at
  the start.
- An app that overrides `current` of the viewset and calls `_own_data(serializer, user)` without
  the request answers `account_deletion_offered: false`; pass `request` as third argument.

## How a client reads whether it is offered

`GET`/`PATCH .../users/current/` carry `account_deletion_offered` (bool) in the person's own data
only. It is `false` while the app has not switched it on and in a session that may not delete
(below). Show the row only when it is `true`.

## Which sessions may not delete

| Session | Answer of every route below |
|---|---|
| The function is off | `404 {"code": "Auth.ACCOUNT_DELETION_NOT_OFFERED"}` |
| Somebody looks at the app as another person (`is_impersonating`) | `403 {"code": "Auth.ACCOUNT_DELETION_NOT_ALLOWED", "reason": "impersonating"}` |
| A session opened through the help of the support (the recovery login, or a session in security level `recovery`) | `403 {"code": "Auth.ACCOUNT_DELETION_NOT_ALLOWED", "reason": "support_session"}` |

A session opened through the help of the support stays refused until the person signs out; a
session that is signed in anew after that is an ordinary session again.

## Asking what is open

`GET .../users/current/account-deletion/`:

```json
{
  "offered": true,
  "can_delete": false,
  "available_from": null,
  "open_matters": [{"code": "open_invoices", "title": "...", "summary": "...", "path": "/billing", "action_label": "..."}],
  "deleted": ["..."],
  "kept": ["..."],
  "confirmation": {"method": "password"}
}
```

- `can_delete` is `false` when something is open or a new address still blocks deleting.
- `available_from` is `null`, or the date and time (ISO 8601) from which deleting works again after
  a new address was added (below). Show it before the person tries.
- `confirmation` is `{"method": "password"}` for an account with a password, else
  `{"method": "reauthentication", "providers": ["google", "microsoft"], "passkey": true, "window_seconds": 300}`
  (`providers`: the connected Google and Microsoft accounts, sorted; `passkey`: the account has a
  passkey). With no provider and no passkey the account cannot be confirmed: send the person to set
  a password first.
- The answer says nothing about the code by mail: every deletion needs it (below), so the screen
  always shows the code field and the button that sends the code.

Failure of the app's check or description: `503 {"code": "Auth.ACCOUNT_DELETION_CHECK_FAILED"}`.

## Deleting

`POST .../users/current/account-deletion/` with `{"password": "...", "code": "..."}` for an account
with a password, or `{"code": "..."}` alone for an account confirmed by a sign-in. The code by mail
is always needed, in addition to the confirmation. Order of the checks: session (above), new address, open matters, confirmation, code, then, inside
one transaction with the account row locked, the open matters and the new address again,
`delete_own_data`, the audit record and the deletion.

| Status | `code` | Meaning |
|---|---|---|
| `200` | `Auth.ACCOUNT_DELETED` | Deleted. The session cookie is cleared; the client signs out locally. |
| `409` | `Auth.ACCOUNT_DELETION_NEW_ADDRESS` | An address was added to the account in the last 7 days. The answer carries `available_from`. Nothing was deleted. |
| `409` | `Auth.ACCOUNT_DELETION_OPEN_MATTERS` | Something is open; the answer carries `open_matters` (same shape as above), also when it became open between asking and deleting. Nothing was deleted. |
| `503` | `Auth.ACCOUNT_DELETION_CHECK_FAILED` | The app's check failed. Nothing was deleted. |
| `400` | `Auth.ACCOUNT_DELETION_PASSWORD_REQUIRED` | An account with a password sent none. |
| `400` | `Auth.ACCOUNT_DELETION_PASSWORD_INVALID` | Wrong password. Nothing was deleted. |
| `429` | `Auth.ACCOUNT_DELETION_RATE_LIMITED` | Too many attempts: every password attempt counts against the library's `reauthenticate` limit of the person (`ACCOUNT_RATE_LIMITS`, `10/m/user` in the shared settings), together with the library's own confirming again. |
| `403` | `Auth.ACCOUNT_DELETION_CONFIRMATION_REQUIRED` | An account without a password has no valid confirmation (none asked, too old, another account, another session, already used). |
| `400` | `Auth.ACCOUNT_DELETION_CODE_REQUIRED` | The request carries no code (missing, empty or not text). Checked after the confirmation, so a missing or wrong password is answered first. |
| `400` | `Auth.ACCOUNT_DELETION_CODE_INVALID` | Wrong code, or no code was requested in this session for this account. |
| `400` | `Auth.ACCOUNT_DELETION_CODE_EXPIRED` | The code is older than 10 minutes: request a new one. |
| `429` | `Auth.ACCOUNT_DELETION_CODE_TOO_MANY_TRIES` | 5 wrong tries for this code: request a new one. |
| `409` | `Auth.ACCOUNT_DELETION_BLOCKED` | A link to the account with a rule of its own stopped the step, or the app's `delete_own_data` failed. Everything stays; tell the person to try again later or ask the support. |
| `409` | `Auth.ACCOUNT_ALREADY_DELETED` | Another device deleted the account at the same moment. |
| `403`/`404` | see above | Session may not delete / function off. |

A refused or blocked attempt spends nothing: the confirmation by sign-in (while its five minutes
run) and the code by mail (while its ten minutes run) stay valid, so the person can try again
without confirming anew. Only a deletion spends them.

`DELETE .../users/<id>/` of one's own row is refused for everybody, administrators included, in
every app:

- function on: `403 {"code": "Auth.ACCOUNT_DELETION_USE_OWN_ROUTE", "detail": "..."}`; the detail
  names `POST users/current/account-deletion/`;
- function off: `403 {"code": "Auth.ACCOUNT_DELETION_BY_OTHER_ADMIN", "detail": "..."}`; another
  administrator has to delete the account.

Deleting other people's accounts is unchanged.

## Confirming an account without a password

A confirmation belongs to this account, this purpose, this session; it is not older than five
minutes and serves one deletion. Having signed in recently for another purpose is not enough.

1. `POST .../users/current/account-deletion/prepare/` (body `{}`) starts the window. Answer
   `200 {"expires_in": 300, "method": "reauthentication", "providers": [...], "passkey": bool, "window_seconds": 300}`.
   `409 Auth.ACCOUNT_DELETION_CONFIRM_WITH_PASSWORD` for an account with a password;
   `409 Auth.ACCOUNT_DELETION_NO_CONFIRMATION_METHOD` when there is neither a connected Google or
   Microsoft account nor a passkey.
2. Within five minutes the person signs in again from the same session:
   - **Google or Microsoft:** `POST /api/auth/browser/v1/auth/provider/redirect` with form fields
     `provider` (`google` or `microsoft`), `callback_url` and `process=login`, as for a sign-in.
     The sign-in must be with an account that was connected to this account when `prepare` was
     sent (a connection made by the confirming sign-in itself does not count); it replaces the
     session (as any sign-in while signed in does) and the confirmation is written into the new
     session. A sign-in with another Google or Microsoft account, or that ends with a code in the
     return address (`signup_available`, `no_account`, `invitation_pending`, `not_connected`, ...),
     confirms nothing. An account that needs a second factor at sign-in is confirmed once that
     factor has completed the sign-in in the same session; a sign-in that is completed later from a
     pending login of another request does not carry the window: ask again with `prepare`.
   - **Passkey:** `GET /api/auth/browser/v1/auth/webauthn/reauthenticate` for the options, then
     `POST` the credential to the same path (the library's confirming again by passkey). Only
     a passkey counts; a code, a TOTP or a recovery code does not.
3. Request the code by mail after the sign-in (a new sign-in ends an earlier code), then
   `POST .../users/current/account-deletion/` with `{"code": "..."}` and no password (next section).

The window is stored in the person's session with the time and the account, never in a cookie of its
own, and is cleared by any later sign-in of the session. A foreign page cannot send `prepare` or the
deletion (CSRF), and a sign-in at another account cannot complete the window of this one.

## The code by mail

Every deletion needs a one-time code sent to the account's address, in addition to its normal
confirmation (password, Google, Microsoft or passkey). Reason: with a live Google or Microsoft
session in the browser, signing in again of an account without a password runs through without any
input, so an open device alone would delete the account.

Order for a screen:

1. `GET .../users/current/account-deletion/`: what is open, what is deleted and kept, `confirmation`.
2. Confirm. Account with a password: the person types it (sent with the `POST` in step 4). Account
   without a password: `prepare`, then the sign-in with Google, Microsoft or a passkey (above).
3. Request the code (`POST .../code/`, below) **after** that sign-in, not before: a new sign-in
   replaces the session and ends an earlier code. For an account with a password the code can be
   requested at any time.
4. `POST .../users/current/account-deletion/` with `{"password": "...", "code": "..."}` (account
   with a password) or `{"code": "..."}` (account confirmed by a sign-in).

An account without an address cannot delete itself: the code route answers
`503 Auth.ACCOUNT_DELETION_CODE_NOT_SENT` and no deletion without a code is accepted. `GET` does
not say so in advance. The way for such a person is the support: an administrator deletes the
account in the list of accounts, or adds an address (after which the 7-day block above applies).

Residual limit: whoever has the person's mailbox open on the same device gets the code, as with a
password reset. The code stops an open device that has only the session of the app (or of Google or
Microsoft), not one that also has the mail.

`POST .../users/current/account-deletion/code/` (body `{}`) sends a code of six digits to the
address of the account, in `de`, `en` or `fr`, without name and without link:

| Status | Answer |
|---|---|
| `200` | `{"code": "Auth.ACCOUNT_DELETION_CODE_SENT", "expires_in": 600}` |
| `429` | `{"code": "Auth.ACCOUNT_DELETION_CODE_RATE_LIMITED"}`: more than 5 codes for the account within an hour, counted for the account over all its sessions. |
| `503` | `{"code": "Auth.ACCOUNT_DELETION_CODE_NOT_SENT"}`: the mail could not be sent (or the account has no address). Nothing is deleted. |
| `403`/`404` | Session may not delete / function off, as above. |

The code is valid for 10 minutes and 5 wrong tries, only in the session it was requested in (a new
sign-in in between ends it: request it after confirming). A new code replaces the earlier one. Only
a hash of it is kept, in the server session. A try with the right code does not count: a deletion
that is blocked can be repeated with the same code.

## A new address

The account's address can be replaced on an open device without confirming, which would also divert
the code. So while an address was added to the account during the last 7 days (audit event
`users.user.email.added`), deleting is refused (`409 Auth.ACCOUNT_DELETION_NEW_ADDRESS`, with
`available_from`; `GET` reports the same). The address an account was created with does not count.

## What is deleted, what is kept

In one transaction, or nothing: the account, links to Google and Microsoft, passkeys and second
factor, accepted terms, notifications, memberships, reactions, votes and everything else the core
holds about the person with `CASCADE`; the app's `delete_own_data`. The person's other sessions end:
in the database the rows are removed after the commit, in cache or signed-cookie sessions the
account is gone, so no session is signed in to it any more. The deletion writes the audit record
`users.user.self_deleted` without actor, name, address or other data (the time is the time of the
event). The person's earlier audit entries stay for as long as the audit retention says, without the
link to the account. Afterwards one mail goes to the address, in `de`, `en` or `fr` (the person's
language), without name and without link; if it fails nothing changes and the log names only the
kind of error, never the address. There is no way back and no waiting period. The same address can
open a new account under the rules of the app and finds nothing of the old one. Backups expire as
today.

Messages: see `messaging-platform.md`, "A deleted account". The rule holds for every deleted
account, also one the administration deletes.
