"""Opening an account with Google where an app's registration is open.

A sign-in with a provider that does not end in a signed-in person returns to the
app's page with ``error=<code>`` and says why (``explain_unconnected_login``).
Where an account can be opened, the started registration stays in the session
(under a key only the core reads) and the person confirms it (``SocialSignupView``); ``open_account`` then creates
it. Until the confirmation no account and no record about the person is created;
what Google sent (without the access token unless the project stores tokens) waits
in the session (with database sessions that is the session row). It counts for 15 minutes and is removed by the
confirmation, by any sign-in, by a later provider sign-in, or by the first read
after it has expired; otherwise it goes when the session itself expires.

The rules and the hooks are those of the app's ``BaseUserViewSet`` (its
``get_auth_policy``, ``apply_registration_context``), the one mounted in the
URL configuration; with none, or several, or one that collects extra fields at
registration (``get_registration_request_serializer``) no account is opened.
"""
from __future__ import annotations

import logging
import time

from allauth.account.models import EmailAddress
from allauth.headless.constants import Client
from allauth.socialaccount import app_settings as socialaccount_settings
from allauth.socialaccount import signals as social_signals
from allauth.socialaccount.models import SocialLogin
from allauth.socialaccount.providers.base.constants import AuthProcess
from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist, ImproperlyConfigured, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import URLResolver, get_resolver

from django_core_micha.auth.account_password import has_password
from django_core_micha.auth.policy import SIGNUP_MODE_OPEN, get_policy_state
from django_core_micha.auth.social import provider_vouched_email
from django_core_micha.emails.email_texts import (
    get_pending_registration_language,
    get_request_language,
)
from django_core_micha.invitations.mixins import new_account_language

logger = logging.getLogger(__name__)

SIGNUP_AVAILABLE = "signup_available"
NO_ACCOUNT = "no_account"
INVITATION_PENDING = "invitation_pending"
NOT_CONNECTED = "not_connected"

# The started registration lives under a key of the core, never under the
# library's own: its signup pages would read it and open the account with
# whatever address the client sends.
SESSION_KEY = "dcm_social_signup"

# Only a provider that confirms addresses opens an account. Microsoft does not.
OPEN_SIGNUP_PROVIDERS = frozenset({"google"})

# The providers whose unconnected sign-in is given a code.
EXPLAINED_PROVIDERS = frozenset({"google", "microsoft"})

# A started registration is kept this long.
REGISTRATION_LIFETIME_SECONDS = 15 * 60


class SignupRefused(Exception):
    """The registration may not go on: the rules changed or the account exists now."""


def _accounts_with_address(email: str):
    User = get_user_model()
    return User.objects.filter(
        Q(email__iexact=email)
        | Q(pk__in=EmailAddress.objects.filter(email__iexact=email).values("user_id"))
    )


def _is_confirmed(user, email: str) -> bool:
    return EmailAddress.objects.filter(user=user, email__iexact=email, verified=True).exists()


def _is_invited_unused(user) -> bool:
    """Invited and never signed in: the link of the invitation leads in."""
    return user.last_login is None and not has_password(user)


def _mounted_user_viewsets() -> set[type]:
    from django_core_micha.auth.views import BaseUserViewSet

    found: set[type] = set()

    def walk(patterns) -> None:
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns)
                continue
            cls = getattr(pattern.callback, "cls", None)
            if isinstance(cls, type) and issubclass(cls, BaseUserViewSet):
                found.add(cls)

    try:
        walk(get_resolver().url_patterns)
    except (AttributeError, ImproperlyConfigured):
        return set()  # no URL configuration
    return found


def registration_viewset(request):
    """The app's user viewset, ready to be asked for rules and hooks; None if unclear."""
    classes = _mounted_user_viewsets()
    if len(classes) != 1:
        if classes:
            logger.warning(
                "Opening an account with a provider is off: %d user viewsets are mounted",
                len(classes),
            )
        return None
    (cls,) = classes
    return cls(request=request, args=(), kwargs={}, action="social_signup", format_kwarg=None)


def _registration_is_open(viewset) -> bool:
    from django_core_micha.auth.views import BaseUserViewSet

    if (
        type(viewset).get_registration_request_serializer
        is not BaseUserViewSet.get_registration_request_serializer
    ):
        return False  # its extra fields cannot be collected here
    return SIGNUP_MODE_OPEN in get_policy_state(viewset.get_auth_policy()).signup_modes


def open_signup(request, sociallogin):
    """``(viewset, email)`` if this login may open an account now, else None.

    Asked again at the confirmation: the rules and the accounts may have changed.
    The address is the one the provider confirmed, nothing else.
    """
    if sociallogin.account.provider not in OPEN_SIGNUP_PROVIDERS:
        return None
    if not _is_browser_client(request, sociallogin):
        return None
    email = provider_vouched_email(sociallogin)
    if not email:
        return None
    email = email.strip().lower()
    if len(email) > get_user_model()._meta.get_field("username").max_length:
        return None  # it would not fit the username of the new account
    if _accounts_with_address(email).exists():
        return None
    viewset = registration_viewset(request)
    if viewset is None or not _registration_is_open(viewset):
        return None
    return viewset, email


def _reason(request, sociallogin) -> str | None:
    """Why this login is not connected to an account; None if it is let through.

    The provider's address is told about an account only when the provider
    confirmed it: with Microsoft anybody can state any address.
    """
    email = provider_vouched_email(sociallogin)
    if not email:
        return NOT_CONNECTED
    accounts = list(_accounts_with_address(email))
    if any(_is_confirmed(user, email) for user in accounts):
        return None  # connected as before: only a confirmed address meets a confirmed one
    if not accounts:
        return SIGNUP_AVAILABLE if open_signup(request, sociallogin) else NO_ACCOUNT
    if any(_is_invited_unused(user) for user in accounts):
        return INVITATION_PENDING
    return NOT_CONNECTED


def _is_headless_login(request, sociallogin) -> bool:
    headless = getattr(getattr(request, "allauth", None), "headless", None)
    return bool(sociallogin.is_headless or headless)


def _is_browser_client(request, sociallogin) -> bool:
    """The confirmation is mounted for the browser client only."""
    headless = getattr(getattr(request, "allauth", None), "headless", None)
    if headless is not None:
        return getattr(headless, "client", None) == Client.BROWSER
    return bool(sociallogin.is_headless)  # the provider's return to the browser flow


def start_registration(request, sociallogin) -> None:
    """Keep the started registration in the session, under the core's own key.

    The provider's access token stays out of the session unless the project
    stores tokens (``SOCIALACCOUNT_STORE_TOKENS``).
    """
    data = sociallogin.serialize()
    if not socialaccount_settings.STORE_TOKENS:
        data.pop("token", None)
    request.session[SESSION_KEY] = {"started": time.time(), "login": data}


def started_registration(request):
    """The started registration of this session, or None.

    One that is expired, undated or unreadable is none.
    """
    stored = request.session.get(SESSION_KEY)
    if stored is None:
        return None
    login = _readable_login(stored)
    if login is None:
        clear_started_registration(request)  # expired, undated or unreadable
    return login


def _readable_login(stored):
    if not isinstance(stored, dict):
        return None
    started = stored.get("started")
    if isinstance(started, bool) or not isinstance(started, (int, float)):
        return None
    age = time.time() - started
    if age < 0 or age > REGISTRATION_LIFETIME_SECONDS:
        return None
    try:
        return SocialLogin.deserialize(stored.get("login"))
    except Exception:  # noqa: BLE001 - whatever the value is, it is not a registration
        return None


def clear_started_registration(request) -> None:
    session = getattr(request, "session", None)
    if session is not None:
        session.pop(SESSION_KEY, None)


def explain_unconnected_login(request, sociallogin) -> None:
    """Raise the reason, as the code of a ValidationError, for a sign-in that
    would not end signed in; the headless return address carries it as ``error``.

    Runs after the provider's login was matched to an account (by the provider's
    account or, by ``InvitationOnlySocialAdapter.authenticate_by_email``, by a
    confirmed address only). Every provider sign-in discards an earlier started
    registration of the session. The codes are given for Google and Microsoft
    only; any other provider is left as it was.
    """
    clear_started_registration(request)
    if sociallogin.account.provider not in EXPLAINED_PROVIDERS:
        return
    if not _is_headless_login(request, sociallogin):
        return
    if sociallogin.state.get("process") != AuthProcess.LOGIN:
        return
    if sociallogin.is_existing:
        return  # connected to this provider account before, or matched by a confirmed address
    code = _reason(request, sociallogin)
    if code is None:
        return
    if code == SIGNUP_AVAILABLE:
        start_registration(request, sociallogin)
    raise ValidationError(code, code=code)


def _name_fields(sociallogin) -> dict:
    User = get_user_model()
    names = {}
    for field in ("first_name", "last_name"):
        try:
            max_length = User._meta.get_field(field).max_length
        except FieldDoesNotExist:
            continue
        names[field] = (getattr(sociallogin.user, field, "") or "")[:max_length]
    return names


def open_account(request, sociallogin, viewset, email: str):
    """Create the account of a confirmed registration; raises SignupRefused.

    As ``register_confirm``: one transaction, a confirmed address, the new-person
    mark, the language of the page and the app's hook. The password stays unusable.
    """
    User = get_user_model()
    language = get_pending_registration_language(get_request_language(request))
    names = _name_fields(sociallogin)
    try:
        with transaction.atomic():
            if _accounts_with_address(email).exists():
                raise SignupRefused()
            user = User.objects.create_user(username=email, email=email, password=None, **names)
            sociallogin.user = user
            sociallogin.email_addresses = [EmailAddress(email=email, verified=True, primary=True)]
            sociallogin.save(request)
            if not EmailAddress.objects.filter(
                user=user, email__iexact=email, verified=True, primary=True
            ).exists():
                raise RuntimeError("The new account has no confirmed address")
            with new_account_language(user, language):
                viewset._mark_invited_profile(user, created=True)
                viewset.apply_registration_context(user, {})
    except IntegrityError as exc:
        # A concurrent registration or connection got there first.
        logger.warning("Opening an account with a provider refused: %s", type(exc).__name__)
        raise SignupRefused() from exc
    social_signals.social_account_added.send(
        sender=SocialLogin, request=request, sociallogin=sociallogin
    )
    return user
