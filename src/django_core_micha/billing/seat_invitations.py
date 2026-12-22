"""The invitation mail of a team and the payer's display name."""
import logging
import threading

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import connections, transaction

log = logging.getLogger(__name__)

INVITED = {"status": "invited"}

_MAIL_COOLDOWN_SECONDS = 24 * 3600

_SUBJECT = "Einladung zu einem Team-Paket / Invitation to a team package"
_BODY = (
    "Sie wurden zu einem Team-Paket eingeladen. Melden Sie sich an, um die Einladung anzunehmen oder abzulehnen. "
    "Ohne Ihre Zustimmung wird Ihrem Konto nichts zugeordnet.\n\n"
    "You have been invited to a team package. Sign in to accept or decline the invitation. "
    "Nothing is attached to your account without your consent."
)


def payer_name(owner):
    """The name a team member sees for the payer: full name, else email, else username, never the id."""
    return (owner.get_full_name() or "").strip() or owner.email or owner.get_username()


def _run_detached(fn):
    """Run fn off the request thread so response latency does not reveal whether a mail was sent."""
    def target():
        try:
            fn()
        finally:
            connections.close_all()  # a database-backed cache must not leak this thread's connection

    threading.Thread(target=target, daemon=True).start()


def _notify(package, target):
    address = target.email
    key = f"dcm-seat-invite:{package.pk}:{target.pk}"

    def send():
        try:
            if cache.get(key):
                return  # mailed for this package and address within the cooldown
            send_mail(_SUBJECT, _BODY, getattr(settings, "DEFAULT_FROM_EMAIL", None), [address], fail_silently=False)
            cache.set(key, 1, timeout=_MAIL_COOLDOWN_SECONDS)  # only a delivered mail starts the cooldown
        except Exception:
            log.exception("team seat invitation mail failed")  # a cache failure also lands here: fail closed, no mail

    transaction.on_commit(lambda: _run_detached(send))
