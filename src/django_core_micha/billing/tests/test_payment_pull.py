from copy import deepcopy
from datetime import datetime
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection, transaction

from django_core_micha.billing.central_sync import pull_and_apply
from django_core_micha.billing.installment_schedule import boundary
from django_core_micha.billing.models import PaymentDelivery, TokenEntry
from django_core_micha.billing.tests.central_fakes import install
from django_core_micha.billing.tests.test_payment_delivery import sale, catalogue

pytestmark = pytest.mark.django_db(transaction=True)


class Queue:
    def __init__(self, monkeypatch, settings, deliveries):
        self.fake = install(monkeypatch, settings)
        self.deliveries = deliveries
        self.acks = []
        self.fail_ack = False
        self.pull_calls = []
        monkeypatch.setattr("django_core_micha.billing.central_payments._transport", self.transport)

    def transport(self, method, path, body, headers, timeout):
        if path.endswith("/pull"):
            self.pull_calls.append(body.copy())
            start = body["cursor"] or 0
            batch = self.deliveries[start:start + body["limit"]]
            next_cursor = start + len(batch) if start + len(batch) < len(self.deliveries) else None
            return 200, {"deliveries": batch, "next_cursor": next_cursor}
        if path.endswith("/acknowledge"):
            assert not connection.in_atomic_block
            if self.fail_ack:
                raise TimeoutError()
            self.acks.extend(item["delivery_id"] for item in body["results"])
            return 200, {}
        return self.fake(method, path, body, headers, timeout)


def test_commit_and_replay(sale, monkeypatch, settings):
    payload, _, _ = sale()
    queue = Queue(monkeypatch, settings, [payload])
    with transaction.atomic():
        result = pull_and_apply()
        assert not queue.acks
        assert PaymentDelivery.objects.get().acknowledged_at is None
    assert queue.acks == [payload["delivery_id"]]
    assert PaymentDelivery.objects.get().acknowledged_at is not None
    assert result["applied"] == 1
    pull_and_apply()
    assert TokenEntry.objects.count() == 1


def test_lost_ack_is_retried(sale, monkeypatch, settings):
    payload, _, _ = sale()
    queue = Queue(monkeypatch, settings, [payload])
    queue.fail_ack = True
    assert pull_and_apply()["unavailable"]
    assert PaymentDelivery.objects.get().acknowledged_at is None
    queue.fail_ack = False
    pull_and_apply()
    assert queue.acks == [payload["delivery_id"]]
    assert TokenEntry.objects.count() == 1


def test_gap_duplicate_equivalent_and_rejection(sale, monkeypatch, settings):
    first, _, _ = sale()
    second = deepcopy(first)
    second.update(delivery_id="second", sequence=2, payment_ref="p2",
                  term_start=first["term_end"], term_end=boundary(datetime.fromisoformat(first["term_end"]), 1).isoformat())
    equivalent = deepcopy(first)
    equivalent["delivery_id"] = "equivalent"
    invalid = deepcopy(first)
    invalid.update(delivery_id="refused", payer_ref="wrong")
    queue = Queue(monkeypatch, settings, [second])
    assert pull_and_apply()["pending"] == 1
    assert not queue.acks
    queue.deliveries = [first, second, equivalent, invalid]
    pull_and_apply()
    assert set(queue.acks) == {first["delivery_id"], "second", "equivalent", "refused"}
    assert PaymentDelivery.objects.get(delivery_id="refused").status == "rejected"
    assert TokenEntry.objects.count() == 2


def test_page_limit_and_command(sale, monkeypatch, settings):
    payload, _, _ = sale()
    queue = Queue(monkeypatch, settings, [dict(payload, delivery_id=str(i), payer_ref="wrong") for i in range(5)])
    result = pull_and_apply(max_pages=2, limit=2)
    assert result["pages"] == 2 and result["rejected"] == 4
    assert [call["limit"] for call in queue.pull_calls] == [2, 2]
    output = StringIO()
    call_command("billing_pull_payments", stdout=output)
    assert "unavailable=False" in output.getvalue()
