import pytest

from django_core_micha.billing.central_sync import pull_and_apply
from django_core_micha.billing.models import PaymentDelivery
from django_core_micha.billing.tests.test_payment_pull import Queue, catalogue, sale


@pytest.mark.django_db(transaction=True)
def test_mixed_results_and_corrected_sequence(sale, settings, monkeypatch):
    first, _, _ = sale()
    duplicate = dict(first, delivery_id="copy")
    correct = dict(first, delivery_id="fixed", sequence=2, kind="payment_failed", payment_ref="p2")
    bad = dict(correct, delivery_id="bad", payer_ref="wrong")
    later = dict(correct, delivery_id="later", sequence=3, payment_ref="p3")
    queue = Queue(monkeypatch, settings, [first, duplicate, bad, later])
    batches = []

    def transport(method, path, body, headers, timeout):
        if path.endswith("/acknowledge"):
            batches.append(body)
        return queue.transport(method, path, body, headers, timeout)

    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    pull_and_apply()
    assert batches == [{"results": [
        {"delivery_id": first["delivery_id"], "outcome": "applied"},
        {"delivery_id": "copy", "outcome": "duplicate"},
        {"delivery_id": "bad", "outcome": "rejected", "reason": "payer"},
    ]}]
    assert PaymentDelivery.objects.get(delivery_id="later").status == "pending"
    assert PaymentDelivery.objects.get(delivery_id="bad").acknowledged_at is not None
    assert PaymentDelivery.objects.get(delivery_id="bad").effect_key is None
    queue.deliveries = [correct]
    pull_and_apply()
    assert batches[1:] == [{"results": [
        {"delivery_id": "later", "outcome": "applied"},
        {"delivery_id": "fixed", "outcome": "applied"},
    ]}]
    assert PaymentDelivery.objects.get(delivery_id="fixed").effect_key is not None
