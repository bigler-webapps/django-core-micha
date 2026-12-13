from io import StringIO

import pytest
from django.core.management import call_command

from django_core_micha.billing.models import AnnualInstallment, Subscription
from django_core_micha.billing.services import access_state
from django_core_micha.billing.tests.test_annual_installments import annual, dt

pytestmark = pytest.mark.django_db


def subscription(annual):
    user, remote, _ = annual
    return Subscription.objects.create(user=user, plan_key="personal", stripe_subscription_id=remote["id"],
        stripe_price_id=remote["items"]["data"][0]["price"]["id"], status="active", current_period_start=dt(2024, 1, 31),
        current_period_end=dt(2025, 1, 31), paid_term_start=dt(2024, 1, 31),
        paid_term_end=dt(2025, 1, 31))


@pytest.mark.parametrize("trigger", ["access", "command"])
def test_missing_initial_window_is_reconstructed(annual, monkeypatch, trigger):
    sub = subscription(annual)
    now = dt(2024, 5, 1)
    monkeypatch.setattr("django_core_micha.billing.services.timezone.now", lambda: now)
    if trigger == "access":
        access_state(sub.user)
        access_state(sub.user)
    else:
        call_command("billing_issue_installments", now=now.isoformat(), stdout=StringIO())
        call_command("billing_issue_installments", now=now.isoformat(), stdout=StringIO())
    rows = list(AnnualInstallment.objects.order_by("index"))
    assert [row.status for row in rows] == ["missed", "missed", "missed", "granted"]
    assert rows[0].expires_at == dt(2024, 2, 29)
    assert rows[-1].grant.expires_at == dt(2024, 5, 31)


@pytest.mark.parametrize("trigger", ["access", "command", "reconcile"])
def test_unpaid_renewal_never_reconstructs(annual, monkeypatch, trigger):
    from types import SimpleNamespace
    from django_core_micha.billing import stripe_service
    sub = subscription(annual)
    remote = annual[1]
    sub.current_period_start, sub.current_period_end = dt(2025, 1, 31), dt(2026, 1, 31)
    sub.status = "past_due"
    sub.save()
    remote.update(status="past_due", current_period_start=int(sub.current_period_start.timestamp()),
                  current_period_end=int(sub.current_period_end.timestamp()))
    now = dt(2025, 5, 1)
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: now)
    if trigger == "access":
        access_state(sub.user)
    elif trigger == "command":
        call_command("billing_issue_installments", now=now.isoformat(), stdout=StringIO())
    else:
        call_command("billing_reconcile", stdout=StringIO())
    assert not AnnualInstallment.objects.exists()
