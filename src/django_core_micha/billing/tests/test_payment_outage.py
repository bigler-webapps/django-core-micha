import json
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing.central_sync import pull_and_apply
from django_core_micha.billing.models import TokenEntry
from django_core_micha.billing.services import access_state
from django_core_micha.billing.tests.central_fakes import install
from django_core_micha.billing.tests.test_payment_delivery import sale, catalogue
from django_core_micha.billing.tests.test_payment_pull import Queue
from django_core_micha.billing.views import checkout_attempt

pytestmark = pytest.mark.django_db(transaction=True)


def test_provider_success_after_outage(sale, monkeypatch, settings):
    payload, attempt, _ = sale()
    queue = Queue(monkeypatch, settings, [payload])
    def down(*args):
        raise TimeoutError()
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", down)
    assert pull_and_apply()["unavailable"]
    assert access_state(attempt.user).status == "read_only"
    assert not TokenEntry.objects.exists()
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", queue.transport)
    assert pull_and_apply()["applied"] == 1
    assert TokenEntry.objects.count() == 1


def test_forged_return_during_outage(sale, monkeypatch, settings):
    _, attempt, _ = sale()
    install(monkeypatch, settings)
    def down(*args):
        raise TimeoutError()
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", down)
    request = RequestFactory().get("/return", {"status": "paid", "amount": "999999"})
    request.user = attempt.user
    response = checkout_attempt(request, attempt.reference)
    assert json.loads(response.content)["attempt"]["status"] == "open"
    assert not TokenEntry.objects.exists()


def test_reconcile_expired_without_credit(sale, monkeypatch, settings):
    _, attempt, _ = sale()
    queue = Queue(monkeypatch, settings, [])
    attempt.expires_at = timezone.now() - timedelta(hours=1)
    attempt.save(update_fields=("expires_at",))
    original = queue.transport
    def transport(method, path, body, headers, timeout):
        if path.endswith("/status"):
            return 200, {"status": "expired"}
        return original(method, path, body, headers, timeout)
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    call_command("billing_reconcile", stdout=StringIO())
    attempt.refresh_from_db()
    assert attempt.status == "expired"
    assert not TokenEntry.objects.exists()


def test_paid_installments_continue_during_outage(sale, monkeypatch, settings):
    from datetime import datetime
    from django_core_micha.billing.models import AnnualInstallment

    payload, attempt, _ = sale("year")
    queue = Queue(monkeypatch, settings, [payload])
    start = datetime.fromisoformat(payload["term_start"])
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: start)
    pull_and_apply()
    assert AnnualInstallment.objects.count() == 1
    def down(*args):
        raise TimeoutError()
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", down)
    monkeypatch.setattr("django_core_micha.billing.services.timezone.now", lambda: start + timedelta(days=35))
    assert pull_and_apply()["unavailable"]
    assert access_state(attempt.user).status == "active"
    assert AnnualInstallment.objects.count() == 2
