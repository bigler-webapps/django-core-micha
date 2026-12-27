"""Cancel and resume the signed-in user's own central purchase."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from django_core_micha.ai_policy.paid_declaration import ai_paid

from .central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
from .models import CentralPurchase
from .purchase_checkout import PASS_THROUGH
from .purchase_sync import AccountGone, apply_purchase, parse_purchase


class PurchaseActionError(Exception):
    def __init__(self, code, status):
        self.code = code
        self.status = status
        super().__init__(code)


def cancel(user, purchase_id):
    """Cancel at the end of the period; returns the updated row.

    The service ends a subscription whose renewal failed at once (answer ``ended``); that state is taken over as is.
    """
    return _change(user, purchase_id, "cancel_purchase")


def resume(user, purchase_id):
    """Take a scheduled cancellation back while the period runs; returns the updated row.

    A free app refuses it: nobody pays for AI there, so no subscription is revived.
    """
    if not ai_paid():
        raise PurchaseActionError("purchase_not_allowed", 403)
    return _change(user, purchase_id, "resume_purchase")


def _mark_resume(user, app, purchase_id):
    """Store that a resume is about to reach the service, so a deletion that runs meanwhile refuses.

    A short transaction of its own: the account row is locked first, then the purchase row (the order of
    ``apply_purchase``). It ends before the service is called. The mark is never cleared; it ages.
    """
    with transaction.atomic():
        if get_user_model().objects.select_for_update().filter(pk=user.pk).first() is None:
            return None
        row = CentralPurchase.objects.select_for_update().filter(
            user_id=user.pk, app=app, purchase_id=purchase_id).first()
        if row is not None:
            row.resume_requested_at = timezone.now()
            row.save(update_fields=("resume_requested_at", "updated_at"))
        return row


def _change(user, purchase_id, operation):
    app = getattr(settings, "DCM_BILLING_APP", "")
    if operation == "resume_purchase":
        row = _mark_resume(user, app, purchase_id)
    else:
        row = CentralPurchase.objects.filter(user=user, app=app, purchase_id=purchase_id).first()
    if row is None:
        raise PurchaseActionError("purchase_not_found", 404)
    try:
        result = getattr(CentralPaymentClient(app), operation)(row.purchase_id)
    except CentralRefused as exc:
        if exc.status not in PASS_THROUGH:
            raise PurchaseActionError("payments_unavailable", 502) from None
        raise PurchaseActionError(exc.code, exc.status) from None
    except CentralUnavailable:
        raise PurchaseActionError("payments_unavailable", 502) from None
    data = parse_purchase(result)
    if data is None or data["purchase_id"] != row.purchase_id or data["account_ref"] != str(user.pk):
        raise PurchaseActionError("payments_unavailable", 502)
    try:
        return apply_purchase(user, app, data)
    except AccountGone:  # the account was deleted while the service answered
        raise PurchaseActionError("purchase_not_found", 404) from None
