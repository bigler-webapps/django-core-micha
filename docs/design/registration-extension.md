# Registration extension contract

`BaseUserViewSet` exposes an opt-in extension for applications that need to
collect a registration value and apply an application-owned grant after email
confirmation. The shared package does not store, interpret, or consume that
value. Applications own their validation rules, persistent binding record,
grant policy, and cleanup.

## Request and preparation

Keep the default `RegistrationRequestSerializer` unchanged. A consumer may
override `get_registration_request_serializer(data=...)` and return a subclass
that declares its optional application fields as `write_only`. Its
`validated_data` fields outside the shared request fields are passed to
`prepare_registration_binding(email, mode, binding_ref, input_data)`.

Preparation runs only after Turnstile, signup-mode and policy checks, access
code validation, email-domain checks, and QR token validation. It runs before
the pending email is sent. The shared view generates a random 256-bit
`binding_ref`; the hook must persist a binding keyed by a one-way hash of that
reference, associating it with the normalized email, an irreversible
representation of the submitted value, and an expiry no later than the
pending-registration token's 24-hour lifetime. It must not grant or consume an
entitlement during preparation. If preparation fails, raise a sanitized DRF
`ValidationError` or an application error handled by the consumer. Never put
the submitted value in an exception, log, URL, signed token, or client storage.

Only the random `binding_ref` is added to the signed confirmation payload for
the extension. The default serializer and hooks add no request fields and
preserve the existing registration contract.

## Language of a new account

The signed confirmation payload has one more optional field, `language`
(`de`, `fr` or `en`), independent of the extension. It is taken from the
`Accept-Language` header of the registration request, so it holds when the link
is opened in another browser. It is left out when the request names none of the
three, and links signed by an earlier version do not have it; in both cases the
mail and the account use `settings.LANGUAGE_CODE`, else English.

At confirmation the language is stored in `user.profile.language`. A profile
that exists when the user has been saved is set before
`_mark_invited_profile`, `apply_registration_context` and
`apply_registration_binding` run, so these hooks see it and may still change it.
A profile that one of these hooks creates is set after them. A profile created
later than that is not reached.

## Opening an account with Google (5.9.0)

Where the app's registration rules allow open registration
(`allow_self_signup_open`), a person can open the account with Google instead of
a mail and a password. Registration by access code, QR code, registration link
or allowed address stays with the mail. Microsoft opens no account: it does not
confirm the address. Signing in with a connection that exists is unchanged; how a
provider sign-in reaches an account by its address changes, see below.

Rules and hooks are those of the app's `BaseUserViewSet`, the one mounted in the
URL configuration (`get_auth_policy`, `apply_registration_context`, called with
`{}`). With none, with several different ones, or with one that overrides
`get_registration_request_serializer` (extra fields cannot be collected here) no
account is opened and the code below is `no_account`. The general allauth
registration stays closed.

The app's viewset is built with a plain Django request (not a DRF request), an
anonymous user and the action `social_signup`. `get_auth_policy` and
`apply_registration_context` must therefore not depend on a DRF request or on a
signed-in user.

The confirmation is offered to the browser client only; a sign-in with another
headless client answers `no_account`. The codes below are given for the providers
`google` and `microsoft`; any other provider is left as it was.

### Return address

A sign-in that does not end signed in returns to the `callback_url` of
`POST /api/auth/browser/v1/auth/provider/redirect` (form fields `provider`,
`callback_url`, `process=login`) with `error=<code>&error_process=login`:

| `error` | Meaning |
|---|---|
| `signup_available` | Google confirmed the address, there is no account, registration is open. A registration is started in the session; until the confirmation no account and no record about the person is created (see below). |
| `no_account` | Google confirmed the address, there is no account, registration is not open (or not possible for this app). |
| `invitation_pending` | An account with the address was invited and never used. The link in the invitation leads in; nothing is connected. |
| `not_connected` | The provider did not confirm the address (Microsoft always; Google with an unconfirmed address), or the account's own address is not confirmed. Nothing is connected. The answer is the same with and without an account for such an address. |

Every other failure keeps its code (`unknown`, `cancelled`, `denied`,
`signup_closed`, `permission_denied`, `reauthentication_required`, ...). An older
screen shows its general message for any `error`.

Only a confirmed address of the provider meets a confirmed address of an account
(S7). The library's own address matching would also meet an account whose address
is not confirmed; `InvitationOnlySocialAdapter.authenticate_by_email` allows only
an account with a confirmed `EmailAddress` for the address, so this holds for
every way of signing in (headless redirect and token, the classic routes under
`/api/accounts/`, login and connect); the library's matching takes the account
with the confirmed address (at most one, `ACCOUNT_UNIQUE_EMAIL`), while the core's
own automatic connection by address connects only when exactly one account
carries the address and that address is confirmed. A headless sign-in that meets no account
this way is answered with `invitation_pending` or `not_connected`; a classic one
is not connected and not signed in.

The started registration is kept in the session under a key of the core
(`dcm_social_signup`, serialised with the library's `SocialLogin.serialize`), not
under the library's own, so that no library page (the classic
`/api/accounts/3rdparty/signup/`, the app-client signup view) can use it to open
an account with an address the client sends. The provider's access token is not
kept with it unless `SOCIALACCOUNT_STORE_TOKENS` is set. Only the confirmation
above reads it. Until the confirmation no account and no record about the person
is created; what Google sent (without the access token unless the project stores
tokens) waits in the session (with database sessions that is the session row). It is stored with the time it was
started, counts for 15 minutes, and is removed:

- by the confirmation;
- by any sign-in (`user_logged_in`);
- by a later provider sign-in of the session;
- by the first read after it has expired (an expired, undated or unreadable value counts as none and is removed).

Otherwise it goes when the session itself expires.

A request that is already signed in gets `409` on `GET` and `POST`.

### Reading and confirming a started registration

`GET /api/auth/browser/v1/auth/provider/signup` reads it:

- `200 {"status": 200, "data": {"user": {...}, "account": {"uid", "provider": {"id", "name", ...}, "display"}, "email": [{"email", "verified", "primary"}]}}`;
  `email` is the address Google confirmed.
- `409`: there is no started registration (old or another session, or already confirmed).
- `403`: it cannot go on: the rules no longer allow it or an account with the address exists now.

`POST` to the same path confirms it. The body is `{}`; anything sent (an address
included) is not used. The view is not exempt from CSRF: send the `csrftoken`
cookie as `X-CSRFToken` (`GET /api/csrf/` sets it). Answers: `200` with the
signed-in session (`{"status": 200, "data": {"user": {...}, "methods": [...]}, "meta": {"is_authenticated": true}}`),
`403` (rules closed meanwhile or an account with the address appeared; nothing
created, nothing connected), `409` (nothing started: a second confirmation too),
`429` (the allauth rate `signup`, `ACCOUNT_RATE_LIMITS`, per client address).

The account is created in one transaction: username and address the confirmed
address, the address confirmed and primary, first and last name from Google if
given, an unusable password, connected to Google. Then, as for `register_confirm`:
`_mark_invited_profile` (new-person mark), the language of the page (`Accept-Language`
of the confirmation, DCM-AUTH-17), `apply_registration_context(user, {})`. The
person is signed in through the usual login (second-factor rule, audit record
`users.user.logged_in`; the connection is recorded as `users.user.social.added`).
Closing the registration in the app also stops a started one.

### An account without a password

- `GET` and `PATCH` `.../users/current/` carry `has_password` (bool): false for an
  account opened with a provider and for an invited one that has not accepted.
  The flag is in the person's own data only, never in other people's.
- A first password: «Passwort vergessen» (`POST .../users/reset-request/` then
  `POST .../users/password-reset/<uid>/<token>/` with `{"new_password"}`), or signed
  in `POST /api/auth/browser/v1/account/password/change` with `{"new_password"}` and
  no `current_password`. Where `has_password` is true, `current_password` stays required.
- Connections: `GET /api/auth/browser/v1/account/providers` lists
  `{"uid", "provider": {"id", "name", ...}, "display"}`; `DELETE` with
  `{"provider", "account": <uid>}` removes one and answers the remaining list. It is
  refused (`400`, `errors[0].code` `no_password`) when it is the last connection and
  the account has no password. A person who removes the connection and later signs in
  with Google at the same confirmed address is connected again.

### Deleting the account (5.10.0)

An account without a password confirms its deletion by a new sign-in with the connected Google or
Microsoft account (or a passkey) after `POST .../users/current/account-deletion/prepare/`. Every
deletion, however it is confirmed, also needs a one-time code by mail; see `account-deletion.md`.
`GET`/`PATCH .../users/current/` carry `account_deletion_offered` next to `has_password`.

## Confirmation and lifecycle

After the signed token is validated and a new user and verified email address
are created, `apply_registration_binding(user, binding_ref)` runs inside the
same `transaction.atomic()` block as user creation, generic access-code
consumption, QR redemption, and registration context application. It must
look up the hash of the reference, verify that the record is unexpired and
bound to `user.email`, then atomically mark the binding consumed and apply the
grant. Use a row lock or compare-and-swap so concurrent confirmations cannot
both consume it. Any failure must raise and allow the transaction to roll back
the user, grant, generic access-code use, and QR quota change.

The confirmation link works in another browser because the binding is
identified only by the signed reference. A previously completed account gets
the existing privacy-preserving success response; the application hook is not
called. A second confirmation cannot reapply the grant. Expired or invalid
pending tokens keep the existing `Auth.PENDING_TOKEN_EXPIRED` and
`Auth.PENDING_TOKEN_INVALID` responses. Consumer failures should use a
sanitized error and must not disclose account existence or binding contents.

The consumer owns deletion/expiry cleanup of unconfirmed bindings and any
recovery of records left behind when email delivery fails. The shared package
does not add a schema or retain the submitted value.
