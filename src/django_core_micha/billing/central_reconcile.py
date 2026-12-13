from django.conf import settings
from django.utils import timezone

from .central_payments import CentralPaymentClient, CentralUnavailable
from .central_sync import pull_and_apply
from .models import CheckoutAttempt


def _reconstruct_installments():
    """Rebuild missed windows of verified paid terms from local state; BCO is not needed."""
    from .installments import issue_due_installments
    from .models import Subscription
    for sub in Subscription.objects.filter(paid_term_start__isnull=False, status__in=("active", "trialing", "past_due")):
        issue_due_installments(sub)


def reconcile_central():
    _reconstruct_installments()
    counts = pull_and_apply()
    if counts["unavailable"]:
        return counts
    client = CentralPaymentClient()
    attempts = CheckoutAttempt.objects.filter(app=getattr(settings, "DCM_BILLING_APP", ""),
        status__in=("open", "processing"), expires_at__lte=timezone.now())
    for attempt in attempts.iterator():
        try:
            status = client.checkout_status(attempt.reference).get("status")
        except CentralUnavailable:
            counts["unavailable"] = True
            break
        if status in ("expired", "failed"):
            CheckoutAttempt.objects.filter(pk=attempt.pk, status__in=("open", "processing")).update(
                status=status, updated_at=timezone.now())
    return counts
