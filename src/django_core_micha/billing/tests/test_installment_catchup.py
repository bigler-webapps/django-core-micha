from io import StringIO

import pytest
from django.core.management import call_command

from django_core_micha.billing.models import AnnualInstallment, Contract, PublishedPriceIdentity
from django_core_micha.billing.services import access_state
from django_core_micha.billing.tests.test_annual_installments import annual, dt, paid

pytestmark = pytest.mark.django_db


def test_delayed_command_and_access_are_idempotent(annual, monkeypatch):
    paid(annual)
    call_command("billing_issue_installments", now=dt(2024, 5, 1).isoformat(), stdout=StringIO())
    rows = list(AnnualInstallment.objects.order_by("index"))
    assert [row.status for row in rows] == ["granted", "missed", "missed", "granted"]
    assert rows[-1].expires_at == dt(2024, 5, 31)
    monkeypatch.setattr("django_core_micha.billing.services.timezone.now", lambda: dt(2024, 5, 1))
    access_state(annual[0])
    call_command("billing_issue_installments", now=dt(2024, 5, 1).isoformat(), stdout=StringIO())
    assert AnnualInstallment.objects.count() == 4


def test_access_catchup_failure_does_not_break_read(annual, monkeypatch, caplog):
    paid(annual)
    def fail(*args, **kwargs):
        raise RuntimeError("private details")
    monkeypatch.setattr("django_core_micha.billing.installments.issue_due_installments", fail)
    assert access_state(annual[0]).status == "active"
    assert "RuntimeError" in caplog.text
    assert "private details" not in caplog.text
