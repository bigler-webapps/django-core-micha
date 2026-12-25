"""Confirming the deletion of an account at that moment (DCM-AUTH-19).

- An account with a password is confirmed with that password, entered for this purpose.
  Every attempt counts against the library's ``reauthenticate`` limit of the person, so
  this way and the library's own confirming again share one budget.
- An account without a password is confirmed by a new sign-in with a connected Google or
  Microsoft account, or with a passkey, after the person asked for it
  (``start_window``) and not older than five minutes. A sign-in done for another purpose
  is no confirmation: the window is the person's explicit request, kept in their
  session, and the confirmation (the "grant") is written into the session that finishes
  the sign-in, for the same account only. A provider counts only with a connection that
  existed when the person asked. Only the deletion spends the grant (the session ends
  with the account): a refused or blocked attempt leaves it.

Every deletion needs the one-time code by mail on top (``account_deletion_mail_code.py``).
"""
from __future__ import annotations

import time

from allauth.account.signals import authentication_step_completed
from allauth.core import ratelimit
from allauth.socialaccount.signals import pre_social_login
from django.apps import apps
from django.dispatch import receiver

from django_core_micha.auth.account_password import has_password

WINDOW_SECONDS = 300
PROVIDERS = ("google", "microsoft")
INTENT_KEY = "dcm_account_deletion_intent"
GRANT_KEY = "dcm_account_deletion_grant"


class ConfirmationRefused(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def _fresh(entry, user) -> bool:
    if not isinstance(entry, dict) or entry.get("user") != str(user.pk):
        return False
    stamp = entry.get("at")
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
        return False
    return 0 <= time.time() - stamp <= WINDOW_SECONDS


def connected_accounts(user) -> list[tuple[str, str]]:
    """``(id, provider)`` of the connected Google and Microsoft accounts."""
    if not apps.is_installed("allauth.socialaccount"):
        return []
    from allauth.socialaccount.models import SocialAccount

    rows = SocialAccount.objects.filter(user=user, provider__in=PROVIDERS).values_list("pk", "provider")
    return [(str(pk), provider) for pk, provider in rows]


def start_window(request) -> None:
    """The person asks to confirm by signing in again: the next sign-in of this account
    within five minutes, finished from this session, counts."""
    request.session[INTENT_KEY] = {
        "user": str(request.user.pk),
        "at": time.time(),
        "accounts": [pk for pk, _provider in connected_accounts(request.user)],
    }


def confirmation_options(user) -> dict:
    """How this account can be confirmed (what the client offers)."""
    if has_password(user):
        return {"method": "password"}
    providers = sorted({provider for _pk, provider in connected_accounts(user)})
    passkey = False
    if apps.is_installed("allauth.mfa"):
        from allauth.mfa.models import Authenticator

        passkey = Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN).exists()
    return {
        "method": "reauthentication", "providers": providers, "passkey": passkey,
        "window_seconds": WINDOW_SECONDS,
    }


def verify(request, user, password) -> None:
    """Check the confirmation. Spends nothing. Raises ``ConfirmationRefused``."""
    if has_password(user):
        if not isinstance(password, str) or not password:
            raise ConfirmationRefused(400, "Auth.ACCOUNT_DELETION_PASSWORD_REQUIRED")
        if not ratelimit.consume(request, action="reauthenticate", user=user):
            raise ConfirmationRefused(429, "Auth.ACCOUNT_DELETION_RATE_LIMITED")
        if not user.check_password(password):
            raise ConfirmationRefused(400, "Auth.ACCOUNT_DELETION_PASSWORD_INVALID")
        return
    if not _fresh(request.session.get(GRANT_KEY), user):
        request.session.pop(GRANT_KEY, None)
        raise ConfirmationRefused(403, "Auth.ACCOUNT_DELETION_CONFIRMATION_REQUIRED")


@receiver(pre_social_login)
def keep_window_across_the_sign_in(sender, request, sociallogin, **kwargs):
    """A provider sign-in while signed in ends the session and starts a new one; the
    window of the person's request is carried over on the request object, not in any
    storage, and only the receiver below reads it."""
    user = getattr(request, "user", None)
    session = getattr(request, "session", None)
    if user is None or not user.is_authenticated or session is None:
        return
    intent = session.get(INTENT_KEY)
    if _fresh(intent, user):
        request._dcm_deletion_window = intent


@receiver(authentication_step_completed)
def grant_after_new_sign_in(sender, request, method, user, **extra):
    """Write the confirmation into the session that finishes the sign-in, when the person
    asked for it, for this account, with a connected provider or a passkey."""
    session = getattr(request, "session", None)
    if session is None or user is None or user.pk is None:
        return
    window = getattr(request, "_dcm_deletion_window", None) or session.get(INTENT_KEY)
    if not _fresh(window, user):
        return
    if method == "socialaccount":
        provider, uid = extra.get("provider"), extra.get("uid")
        if provider not in PROVIDERS or not apps.is_installed("allauth.socialaccount"):
            return
        from allauth.socialaccount.models import SocialAccount

        found = SocialAccount.objects.filter(user=user, provider=provider, uid=uid).values_list("pk", flat=True).first()
        # Not a connection this very sign-in made (connected by the matching address).
        if found is None or str(found) not in window.get("accounts", []):
            return
    elif not (method == "mfa" and extra.get("type") == "webauthn" and extra.get("reauthenticated") is True):
        return
    session[GRANT_KEY] = {"user": str(user.pk), "at": time.time()}
    session.pop(INTENT_KEY, None)
