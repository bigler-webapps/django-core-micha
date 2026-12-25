"""The one-time code by mail for deleting an account (DCM-AUTH-19).

Every deletion needs it, in addition to the normal confirmation. The code goes to the
account's address; only a keyed hash of it is kept, in the person's session and bound to
the account. It is valid for ten minutes and takes five wrong tries. Only the deletion
spends it (the session ends with the account): a refused or blocked attempt leaves it.
"""
from __future__ import annotations

import logging
import secrets
import time

from django.core.cache import cache
from django.utils.crypto import constant_time_compare, salted_hmac

from django_core_micha.auth import account_deletion_confirmation as confirmation

logger = logging.getLogger(__name__)

CODE_SECONDS = 600
MAX_TRIES = 5
SEND_LIMIT = 5  # mails per account ...
SEND_WINDOW_SECONDS = 3600  # ... in this time
SESSION_KEY = "dcm_account_deletion_code"


def _refused(http_status: int, code: str) -> confirmation.ConfirmationRefused:
    return confirmation.ConfirmationRefused(http_status, code)


def _digest(user, code: str) -> str:
    # Keyed: a session kept in a signed cookie can be read by the client.
    return salted_hmac("dcm.account_deletion.mail_code", f"{user.pk}:{code}", algorithm="sha256").hexdigest()


def _count(key: str, seconds: int) -> int | None:
    """One more under ``key``, atomically; None when the cache cannot count."""
    cache.add(key, 0, seconds)
    try:
        return cache.incr(key)
    except ValueError:
        return None


def send(request, user, language: str) -> None:
    """Send a new code to the account's address; it replaces an earlier one of this
    session. Raises ``ConfirmationRefused``."""
    from django_core_micha.invitations.emails import send_account_deletion_code_email

    sends = _count(f"dcm:account-deletion-code-sends:{user.pk}", SEND_WINDOW_SECONDS)
    if sends is None or sends > SEND_LIMIT:
        raise _refused(429, "Auth.ACCOUNT_DELETION_CODE_RATE_LIMITED")
    code = f"{secrets.randbelow(10 ** 6):06d}"
    try:
        email = (user.email or "").strip()
        if not email:
            raise ValueError("no address")
        send_account_deletion_code_email(email=email, code=code, language=language)
    except Exception as exc:
        # The type only: the error's text can name the address.
        logger.warning("Account deletion: the code mail was not sent: %s", type(exc).__name__)
        raise _refused(503, "Auth.ACCOUNT_DELETION_CODE_NOT_SENT") from exc
    request.session[SESSION_KEY] = {
        "user": str(user.pk), "at": time.time(), "digest": _digest(user, code), "tries": 0,
    }


def check(request, user, code) -> None:
    """Check the code of this session and account. Spends nothing. Raises
    ``ConfirmationRefused``."""
    if not isinstance(code, str) or not code.strip():
        raise _refused(400, "Auth.ACCOUNT_DELETION_CODE_REQUIRED")
    entry = request.session.get(SESSION_KEY)
    if not isinstance(entry, dict) or entry.get("user") != str(user.pk):
        raise _refused(400, "Auth.ACCOUNT_DELETION_CODE_INVALID")
    if not 0 <= time.time() - entry.get("at", 0) <= CODE_SECONDS:
        raise _refused(400, "Auth.ACCOUNT_DELETION_CODE_EXPIRED")
    # Counted twice: the session holds across processes, the cache against requests at
    # the same moment. A try is taken before comparing and given back when it was right.
    key = f"dcm:account-deletion-code-tries:{entry.get('digest')}"
    tries = entry.get("tries", 0)
    taken = _count(key, CODE_SECONDS)
    if tries >= MAX_TRIES or taken is None or taken > MAX_TRIES:
        raise _refused(429, "Auth.ACCOUNT_DELETION_CODE_TOO_MANY_TRIES")
    if not constant_time_compare(str(entry.get("digest")), _digest(user, code.strip())):
        request.session[SESSION_KEY] = {**entry, "tries": tries + 1}
        raise _refused(400, "Auth.ACCOUNT_DELETION_CODE_INVALID")
    try:
        cache.decr(key)
    except ValueError:
        pass
