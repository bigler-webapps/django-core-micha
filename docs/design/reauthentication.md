# Confirming again before a change of the account

A signed-in device that was left open must not be enough to take over the account. The
changes below need a confirmation that is at most five minutes old.

## What needs it

| Change | Route (library, headless) |
| --- | --- |
| add an e-mail address | `POST account/email` |
| remove an e-mail address | `DELETE account/email` |
| choose the primary address | `PATCH account/email` |
| set a first password (account without one) | `POST account/password/change` |
| connect Google or Microsoft | the way back of the provider (`.../<provider>/login/callback/`, process `connect`) |
| disconnect Google or Microsoft | `DELETE account/providers` |
| passkeys, authenticator app, recovery codes | the library's routes (needed before this change as well) |

The classic pages under `/api/accounts/` use the same check. Unchanged and without it:
changing an existing password (asks for the current one), deleting the own account (its own,
stricter confirmation, see `account-deletion.md`), the links for invitation, password reset
and recovery, signing in (also a first sign-in with Google or Microsoft that opens or
connects an account), and what administrators do with other accounts. The own address does
not change through `users/<id>/` or `users/current/` (read-only field), for nobody.

A refused change changes nothing and is never run later: the library would keep a refused
POST or a pending provider connection of the classic pages in the session and run it after
the next confirmation, so someone at a signed-in device could plant a change that the owner
then carries out by confirming. The core drops that stored entry before the library's
`resume_request` (installed at startup in `CoreAuthConfig.ready()`); the person does the
change again after confirming. A refused change answers the `401` of the library:

```json
{"status": 401, "data": {"flows": [{"id": "reauthenticate"}, {"id": "reauthenticate_by_code", "recipients": [{"email": "..."}]}, {"id": "mfa_reauthenticate", "types": ["totp"]}]}, "meta": {"is_authenticated": true}}
```

`data.flows` lists the ways this account can confirm; an account with none of them gets an
empty list (support helps; it keeps its sign-in). A fresh sign-in is not a confirmation.
One confirmation counts for all changes above, for passkeys and for the two-step settings,
for five minutes (`ACCOUNT_REAUTHENTICATION_TIMEOUT`).

## Ways to confirm

- the password (`POST auth/reauthenticate`);
- a code by mail to a confirmed address of the account (`POST auth/reauthenticate/code/request`
  with `{"email": ...}`, then `.../code/confirm` with `{"code": ...}`); asking again sends a
  new code and ends the old one;
- a passkey, the authenticator app or a recovery code (`auth/webauthn/reauthenticate`,
  `auth/2fa/reauthenticate`).

An account without a password confirms with a code by mail, a passkey or the authenticator
app. Signing in with a code by mail stays off.

## The code by mail

Six digits, valid for 10 minutes, five wrong tries, then it ends. It goes only to a
confirmed address of the signed-in account; an address added just before is unconfirmed and
gets nothing. Removing or unconfirming the address ends the code. It works once, in the
session that asked for it. At most five codes per hour go to an address and five per account
(`reauthentication_code`, `5/h/key`, held by the core in `auth/reauthentication.py` and
consumed once with the address and once with a key of the account); beyond that the answer is `429`. Every route
that sends a code counts once per code. The library's own `request_login_code` (counted when
a code is asked for, also for signed-out people) is not changed. The mail is written like the other
account mails (de, en, fr, text and HTML), names the app, has no link and says what to do if
the person did not ask for it.

This limit is part of the core and always on: in local environments too, and also when an
app sets its own `ACCOUNT_RATE_LIMITS` or sets it to `False`. It is not an entry of
`ACCOUNT_RATE_LIMITS` or `ACCOUNT_RATE_LIMITS_DEFAULTS`, which hold only action names the
sign-in library knows.

**Five wrong tries also hold for requests at the same moment.** The library counts wrong
tries in the session (read, add, write without a lock), which parallel requests get around.
Therefore every comparison of a code takes one try first, atomically and outside the
session: the action `reauthentication_code_try`, at most `LOGIN_BY_CODE_MAX_ATTEMPTS` per
`LOGIN_BY_CODE_TIMEOUT` per code, with a keyed hash of the account and the expected code as
key (never the code). Beyond that, or when the limiter cannot lock, the code is refused
(`too_many_login_attempts`) without being compared, the right one too. It wraps the one
`clean_code` that the headless route and the classic form share, installed at startup in
`CoreAuthConfig.ready()`. It holds within one cache; a per-process cache counts per
process, like the other limits.

**Sessions.** The library keeps the code readable in the session until it is used. An app
whose sessions live in signed cookies (the client can read them) must not use this way. No
app does today (database or cache sessions).

**Accepted.** A mailbox that is open on the same device defeats the code, as it defeats the
password today (reset by mail).

## Asking first: `GET /api/users/reauthentication/`

For the signed-in person: `204` while a confirmation counts, otherwise the same `401` with
`data.flows`. It changes nothing and does not extend a confirmation. An anonymous caller is
refused. The page asks it before it leaves for Google or Microsoft, because the library
checks only on the way back (without a confirmation the way back connects nothing).

## Settings (`settings_base`)

`ACCOUNT_REAUTHENTICATION_REQUIRED = True`, `ACCOUNT_REAUTHENTICATION_TIMEOUT = 300`,
`ACCOUNT_LOGIN_BY_CODE_FORMAT = {"length": 6, "numeric": True, "dashed": False}`,
`ACCOUNT_LOGIN_BY_CODE_TIMEOUT = 600`, `ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS = 5`. The limit on
codes is not a setting (see above).

The frontend needs `@micha.bigler/ui-core-micha` 5.22.0 or later: with an older version an
account without a password can no longer set one, and connecting Google or Microsoft fails.
