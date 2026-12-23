"""The mails about seats and the payer's display name."""
import logging
import threading

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import connections, transaction

from django_core_micha.emails import get_project_name

from .config import counts_by_owner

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

# With ``DCM_BILLING_PROJECTS`` the mails speak of a seat in a subscription; neither names an address or a price.
_SEAT_INVITATION = (
    "Einladung zu einem Platz in einem Abo / Invitation to a seat in a subscription",
    "Du wurdest bei {project} zu einem Platz in einem Abo eingeladen. Melde dich an, um die Einladung anzunehmen "
    "oder abzulehnen.\n\n"
    "Die Einladung anzunehmen ist nur ein Weg: Die Person, die das Abo bezahlt, kann dir den Platz auch direkt "
    "geben, ohne deine Zustimmung. Einen Platz, den du nicht willst, gibst du in den Abo-Einstellungen zurück. "
    "Solange du einen hast, kannst du selbst kein Abo mit mehreren Plätzen kaufen.\n\n"
    "You have been invited to a seat in a subscription at {project}. Sign in to accept or decline the "
    "invitation.\n\n"
    "Accepting the invitation is only one way: the person who pays for the subscription can also give you the seat "
    "directly, without your consent. You can give back a seat you do not want in the subscription settings. While "
    "you hold one, you cannot buy a subscription with several seats yourself.",
)
_SEAT_GIVEN = (
    "Du hast einen Platz in einem Abo / You have a seat in a subscription",
    "Du hast bei {project} einen Platz in einem Abo erhalten. Er gilt ab sofort, du musst nichts tun.\n\n"
    "Wenn du den Platz nicht willst, melde dich an und gib ihn in den Abo-Einstellungen zurück. Solange du ihn "
    "hast, kannst du selbst kein Abo mit mehreren Plätzen kaufen.\n\n"
    "You have been given a seat in a subscription at {project}. It is valid from now on; you do not have to do "
    "anything.\n\n"
    "If you do not want it, sign in and give the seat back in the subscription settings. While you hold it, you "
    "cannot buy a subscription with several seats yourself.",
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


def mail_invitation(team, user_id, address):
    """The invitation mail to the account that verified the address."""
    if counts_by_owner():
        _send_once(_seat_key(team.payer_id, user_id), _seat_text(_SEAT_INVITATION), address, "team seat invitation")
    else:
        _send_once(f"dcm-seat-invite:team-{team.pk}:{user_id}", (_SUBJECT, _BODY), address, "team seat invitation")


def mail_given_seat(payer_id, user_id, address):
    """The mail about a seat the payer has given."""
    _send_once(_seat_key(payer_id, user_id), _seat_text(_SEAT_GIVEN), address, "given seat")


def _seat_key(payer_id, user_id):
    """One key for both seat mails: at most one of them per payer and person within the cooldown."""
    return f"dcm-seat:payer-{payer_id}:{user_id}"


def _seat_text(text):
    subject, body = text
    return subject, body.format(project=get_project_name())


def _send_once(key, text, address, what):
    subject, body = text

    def send():
        try:
            if cache.get(key):
                return  # mailed under this key within the cooldown
            send_mail(subject, body, getattr(settings, "DEFAULT_FROM_EMAIL", None), [address], fail_silently=False)
            cache.set(key, 1, timeout=_MAIL_COOLDOWN_SECONDS)  # only a delivered mail starts the cooldown
        except Exception:
            log.exception("%s mail failed", what)  # a cache failure also lands here: fail closed, no mail

    transaction.on_commit(lambda: _run_detached(send))
