"""S487: a team seat is an invitation the holder accepts; the owner's answer never reveals whether an address is registered."""
import logging
import threading

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import connections, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .models import TeamPackage, TeamSeat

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
    """The name a seat holder sees for the payer: full name, else email, else username, never the id."""
    return (owner.get_full_name() or "").strip() or owner.email or owner.get_username()


def find_target(data):
    """Return the active account the owner named, or None when it is unknown or ambiguous.

    Raises ValueError only when the body itself is malformed, so an unknown address is never an error.
    """
    if not isinstance(data, dict):
        raise ValueError("invalid_user")
    User = get_user_model()
    email = data.get("email")
    if isinstance(email, str) and email.strip():
        email = email.strip()
        if "@" not in email or len(email) > 254:
            raise ValueError("invalid_user")
        matches = list(User.objects.filter(email__iexact=email, is_active=True)[:2])
        return matches[0] if len(matches) == 1 else None
    user_id = data.get("user_id")
    if isinstance(user_id, int) and not isinstance(user_id, bool):
        return User.objects.filter(pk=user_id, is_active=True).first()
    raise ValueError("invalid_user")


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


def invite(package, target):
    """Create one pending invitation for a registered target; every other case changes nothing."""
    if target is None:
        return
    with transaction.atomic():
        TeamPackage.objects.select_for_update().get(pk=package.pk)
        if TeamSeat.objects.filter(Q(active=True) | Q(state=TeamSeat.PENDING), package=package, user=target).exists():
            return
        TeamSeat.objects.create(package=package, user=target, state=TeamSeat.PENDING, active=False)
        if target.email:
            _notify(package, target)


def withdraw(package, target):
    """Cancel a pending invitation or deactivate an active seat; an unknown or unrelated target changes nothing."""
    if target is None:
        return
    with transaction.atomic():
        TeamSeat.objects.filter(package=package, user=target, state=TeamSeat.PENDING).delete()
        TeamSeat.objects.filter(package=package, user=target, active=True).update(active=False, removed_at=timezone.now())


def _unauthenticated():
    return JsonResponse({"detail": "authentication_required"}, status=401)


@require_GET
def invitations(request):
    if not request.user.is_authenticated:
        return _unauthenticated()
    from .views import _plan_names
    now = timezone.now()
    names = _plan_names()
    rows = TeamSeat.objects.filter(user=request.user, state=TeamSeat.PENDING, package__starts_at__lte=now, package__ends_at__gt=now).select_related("package__owner").order_by("created_at", "pk")
    response = JsonResponse({"invitations": [
        {"id": x.pk, "plan_key": x.package.plan_key, "plan_name": names.get(x.package.plan_key, ""),
         "ends_at": x.package.ends_at.isoformat(), "payer_name": payer_name(x.package.owner)} for x in rows]})
    response["Cache-Control"] = "no-store"
    return response


def _own_pending(request, invitation_id, *, lock=False):
    rows = TeamSeat.objects.filter(pk=invitation_id, user=request.user, state=TeamSeat.PENDING)
    return (rows.select_for_update() if lock else rows).first()


@csrf_protect
@require_POST
@transaction.atomic
def accept(request, invitation_id):
    if not request.user.is_authenticated:
        return _unauthenticated()
    seat = _own_pending(request, invitation_id)
    if seat is None:
        return JsonResponse({"detail": "not_found"}, status=404)
    package = TeamPackage.objects.select_for_update().get(pk=seat.package_id)  # same lock order as invite
    seat = _own_pending(request, invitation_id, lock=True)
    if seat is None:
        return JsonResponse({"detail": "not_found"}, status=404)
    now = timezone.now()
    if not (package.starts_at <= now < package.ends_at):
        return JsonResponse({"detail": "team_ended"}, status=409)
    if TeamSeat.objects.filter(package=package, user=request.user, active=True).exists():
        seat.delete()
        return JsonResponse({"detail": "seat_exists"}, status=409)
    if TeamSeat.objects.filter(package=package, active=True).count() >= package.seats:
        return JsonResponse({"detail": "seat_limit"}, status=409)
    seat.state = TeamSeat.ACTIVE
    seat.active = True
    seat.save(update_fields=["state", "active"])
    return JsonResponse({"status": "accepted"})


@csrf_protect
@require_POST
@transaction.atomic
def decline(request, invitation_id):
    if not request.user.is_authenticated:
        return _unauthenticated()
    seat = _own_pending(request, invitation_id, lock=True)
    if seat is None:
        return JsonResponse({"detail": "not_found"}, status=404)
    seat.delete()
    return JsonResponse({"status": "declined"})
