"""The free trial: once per account and app, without payment details and without a central call."""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .effective import require_purchase_permission
from .models import TokenEntry, TrialActivation
from .purchase_catalogue import entries
from .services import grant_tokens


class TrialError(Exception):
    def __init__(self, code, status):
        self.code = code
        self.status = status
        super().__init__(code)


def _app():
    return getattr(settings, "DCM_BILLING_APP", "")


def _reference(user):
    return f"trial:{_app()}:{user.pk}"


def _positive(value):
    return type(value) is int and value > 0


def trial_state(user):
    """``available``, ``active`` (with its end and remaining tokens) or ``used``."""
    activation = TrialActivation.objects.filter(app=_app(), user=user).first()
    if activation is None:
        return {"state": "available"}
    if activation.ends_at <= timezone.now():
        return {"state": "used"}
    grant = TokenEntry.objects.filter(account__user=user, kind="grant", reference=_reference(user)).first()
    return {"state": "active", "ends_at": activation.ends_at.isoformat(),
            "tokens_remaining": grant.remaining if grant else 0}


def activate_trial(user):
    """Activate the catalogue's first trial entry and grant its tokens until the trial ends."""
    app = _app()
    try:
        require_purchase_permission(app=app, user=user)
    except PermissionDenied:
        raise TrialError("purchase_not_allowed", 403) from None
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        if TrialActivation.objects.filter(app=app, user=user).exists():
            raise TrialError("trial_already_used", 409)
        offer = next((row for row in entries() if row["kind"] == "trial"), None)
        if (offer is None or not _positive(offer.get("duration_days")) or not _positive(offer.get("tokens"))
                or len(offer["id"]) > TrialActivation._meta.get_field("product_id").max_length):
            raise TrialError("no_trial", 404)
        now = timezone.now()
        ends_at = now + timedelta(days=offer["duration_days"])
        activation = TrialActivation.objects.create(user=user, app=app, product_id=offer["id"],
            started_at=now, ends_at=ends_at, tokens=offer["tokens"])
        grant_tokens(user, offer["tokens"], expires_at=ends_at, reference=_reference(user), purpose="trial")
    return activation
