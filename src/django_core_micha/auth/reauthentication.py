"""Confirming again before a change that can take over an account.

The check itself is the sign-in library's (``ACCOUNT_REAUTHENTICATION_REQUIRED``, see
``settings_base``); this module is what the core adds to it:

- ``required_response``: the answer of a refused change in the shape of the library, ``401``
  with ``data.flows`` (the ways this account can confirm, an empty list when it has none),
  also where a core route answers instead of the library.
- ``GET .../users/reauthentication/``: asks whether a confirmation that still counts exists.
  It changes nothing and does not extend a confirmation.
- ``install_code_try_limit``: five tries per code that hold for requests at the same moment.
- ``install_no_resume_of_refused_change``: a refused change is never run later.
- ``send_code``: the mail with the code, written like the other account mails of the core and
  limited per address and per account for every way of sending it.

Rules and limits are in ``docs/design/reauthentication.md``.
"""
from __future__ import annotations

import functools
import logging

from allauth.account.internal.flows import reauthentication as library
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.core.internal.ratelimit import consume
from allauth.core.ratelimit import respond_429
from django.http import JsonResponse
from django.utils.crypto import salted_hmac
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from django_core_micha.emails.email_texts import get_preferred_language

logger = logging.getLogger(__name__)

APP = "allauth.account"
CODE_MAIL_TEMPLATE = "account/email/login_code"
RATE_LIMIT_ACTION = "reauthentication_code"
# The core's own limit, always on: not an entry of ``ACCOUNT_RATE_LIMITS``, so neither an
# app's own setting, ``False`` nor a local environment switches it off.
RATE_LIMIT_CONFIG = {RATE_LIMIT_ACTION: "5/h/key"}
# The tries of one confirmation code; the rate comes from the library's two code settings.
CODE_TRY_ACTION = "reauthentication_code_try"
CODE_TRY_SALT = "django_core_micha.auth.reauthentication.code_try"


def required_response(user) -> Response:
    """``401`` with the ways ``user`` can confirm: what the library answers for a change."""
    return Response(
        {
            "status": status.HTTP_401_UNAUTHORIZED,
            "data": {"flows": library.get_reauthentication_flows(user)},
            "meta": {"is_authenticated": True},
        },
        status=status.HTTP_401_UNAUTHORIZED,
    )


def send_code(context: dict, email: str) -> None:
    """Send the code of the library's confirmation by mail instead of the library's own mail.

    Nothing goes to an address that is not a confirmed address of the signed-in account.
    Every code counts once, whether it is asked for or sent again: at most the rate
    ``reauthentication_code`` per address and per account, held here and always on; beyond it ``429``. The library
    counts its own ``request_login_code`` when a code is asked for; that is not this limit.
    A failure of the mail answers ``503``; the address is not logged.
    """
    from django_core_micha.invitations.emails import send_reauthentication_code_email

    request = context["request"]
    user = request.user
    if not user.is_authenticated or not EmailAddress.objects.filter(
        user=user, email__iexact=email, verified=True
    ).exists():
        return
    for key in (email.lower(), f"user:{user.pk}"):
        if not consume(
            request,
            app=APP,
            action=RATE_LIMIT_ACTION,
            config=RATE_LIMIT_CONFIG,
            key=key,
            limit_get=True,
        ):
            raise ImmediateHttpResponse(respond_429(request))
    try:
        send_reauthentication_code_email(
            email=email, code=context["code"], language=get_preferred_language(user)
        )
    except Exception as exc:
        logger.warning("Confirmation code: the mail was not sent: %s", type(exc).__name__)
        raise ImmediateHttpResponse(
            JsonResponse({"status": status.HTTP_503_SERVICE_UNAVAILABLE}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        ) from exc


def take_code_try(expected_code: str | None) -> None:
    """Take one try of the confirmation code, atomically and outside the session.

    At most ``LOGIN_BY_CODE_MAX_ATTEMPTS`` comparisons per code within
    ``LOGIN_BY_CODE_TIMEOUT``; beyond that, or when the limiter cannot lock, the code is
    refused without being compared. The key is a keyed hash, never the code itself.
    """
    from allauth.account import app_settings
    from allauth.account.adapter import get_adapter
    from allauth.core import context

    request = context.request
    owner = request.user.pk if request.user.is_authenticated else "anonymous"
    key = salted_hmac(CODE_TRY_SALT, f"{owner}:{expected_code or ''}").hexdigest()
    config = {
        CODE_TRY_ACTION: f"{app_settings.LOGIN_BY_CODE_MAX_ATTEMPTS}/{app_settings.LOGIN_BY_CODE_TIMEOUT}s/key"
    }
    if not consume(request, app=APP, action=CODE_TRY_ACTION, config=config, key=key, limit_get=True):
        raise get_adapter().validation_error("too_many_login_attempts")


def install_code_try_limit() -> None:
    """Put ``take_code_try`` before the library's comparison of a reauthentication code.

    The headless input and the classic form both inherit this ``clean_code``.
    """
    from allauth.account.forms import ConfirmReauthenticationCodeForm as form

    if getattr(form, "_dcm_code_try_installed", False):
        return
    library_clean_code = form.clean_code

    @functools.wraps(library_clean_code)
    def clean_code(self):
        take_code_try(self.expected_code)
        return library_clean_code(self)

    form.clean_code = clean_code
    form._dcm_code_try_installed = True


def install_no_resume_of_refused_change() -> None:
    """Never run a refused change after a later confirmation.

    The classic pages store a refused POST or a pending provider connection in the session
    and run it in ``resume_request``. The stored entry is dropped first, so the library's
    function only redirects to ``next``.
    """
    if getattr(library.resume_request, "_dcm_no_resume_installed", False):
        return
    library_resume_request = library.resume_request

    @functools.wraps(library_resume_request)
    def resume_request(request):
        request.session.pop(library.STATE_SESSION_KEY, None)
        return library_resume_request(request)

    resume_request._dcm_no_resume_installed = True
    library.resume_request = resume_request


class ReauthenticationActionsMixin:
    """The route ``reauthentication/``, mixed into ``BaseUserViewSet``."""

    @action(detail=False, methods=["get"], url_path="reauthentication")
    def reauthentication(self, request):
        """``204`` while a confirmation counts, otherwise the ``401`` of a refused change."""
        if library.is_reauthentication_required(request, app=APP):
            response = required_response(request.user)
        else:
            response = Response(status=status.HTTP_204_NO_CONTENT)
        response["Cache-Control"] = "no-store"
        return response
