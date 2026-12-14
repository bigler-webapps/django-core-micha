"""Bounded catch-up of verified central payment deliveries."""
from django.db import transaction
from django.utils import timezone

from .central_payments import CentralPaymentClient, CentralUnavailable
from .models import PaymentDelivery
from .payment_delivery import apply_delivery, apply_pending

_FINAL = ("applied", "duplicate", "rejected")


def acknowledge_outstanding(client=None, counts=None, limit=150):
    client = client or CentralPaymentClient()
    counts = counts if counts is not None else {"acknowledged": 0, "unavailable": False}
    rows = PaymentDelivery.objects.filter(status__in=_FINAL, acknowledged_at__isnull=True)
    results = []
    for delivery_id, outcome, reason in rows.order_by("pk").values_list("delivery_id", "status", "reason")[:limit]:
        result = {"delivery_id": delivery_id, "outcome": outcome}
        if outcome == "rejected":
            result["reason"] = reason
        results.append(result)
    if not results:
        return

    def acknowledge():
        try:
            client.acknowledge(results)
        except CentralUnavailable:
            counts["unavailable"] = True
            return
        ids = [result["delivery_id"] for result in results]
        updated = PaymentDelivery.objects.filter(delivery_id__in=ids, status__in=_FINAL,
                                                  acknowledged_at__isnull=True).update(acknowledged_at=timezone.now())
        counts["acknowledged"] += updated

    transaction.on_commit(acknowledge)


def pull_and_apply(max_pages=3, limit=50):
    if type(max_pages) is not int or type(limit) is not int or not 1 <= max_pages <= 100 or not 1 <= limit <= 100:
        raise ValueError("invalid pull bounds")
    counts = {name: 0 for name in ("applied", "duplicate", "rejected", "pending", "acknowledged", "pages")}
    counts["unavailable"] = False
    client = CentralPaymentClient(timeout=3)
    try:
        from .central_withdrawal import flush_pending_withdrawals
        flush_pending_withdrawals()
        acknowledge_outstanding(client, counts, max_pages * limit)
        if counts["unavailable"]:
            return counts
        cursor = None
        for _ in range(max_pages):
            page = client.pull(cursor, limit)
            deliveries = page.get("deliveries")
            if not isinstance(deliveries, list) or len(deliveries) > limit:
                raise ValueError("invalid delivery page")
            counts["pages"] += 1
            touched = set()
            for delivery in deliveries:
                if (not isinstance(delivery, dict) or not isinstance(delivery.get("delivery_id"), str)
                        or not delivery["delivery_id"] or len(delivery["delivery_id"]) > 255):
                    raise ValueError("invalid delivery identity")
                outcome = apply_delivery(delivery)
                counts[outcome] += 1
                if isinstance(delivery.get("contract_ref"), str):
                    touched.add(delivery["contract_ref"])
            for ref in touched:
                apply_pending(ref)
            acknowledge_outstanding(client, counts, max_pages * limit)
            if counts["unavailable"]:
                break
            cursor = page.get("next_cursor")
            if not cursor:
                break
    except CentralUnavailable:
        counts["unavailable"] = True
    return counts
