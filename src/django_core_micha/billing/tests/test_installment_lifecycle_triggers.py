from io import StringIO
from types import SimpleNamespace

import pytest
from django.core.management import call_command

from django_core_micha.billing import stripe_service
from django_core_micha.billing.installment_schedule import boundary
from django_core_micha.billing.installments import end_installments, issue_due_installments
from django_core_micha.billing.models import AnnualInstallment, Purchase, Subscription, TokenEntry
from django_core_micha.billing.services import access_state, credit_purchase, grant_tokens
from django_core_micha.billing.tests.test_annual_installments import annual, dt, paid, plan

pytestmark = pytest.mark.django_db


def test_reconcile_and_all_triggers_reconstruct_once(annual, monkeypatch):
    user, remote, _ = annual
    paid(annual)
    now = dt(2024, 5, 1)
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: now)
    call_command("billing_reconcile", stdout=StringIO())
    paid(annual)
    call_command("billing_issue_installments", now=now.isoformat(), stdout=StringIO())
    access_state(user)
    call_command("billing_reconcile", stdout=StringIO())
    rows = list(AnnualInstallment.objects.order_by("index"))
    assert [r.status for r in rows] == ["granted", "missed", "missed", "granted"]
    assert len({r.index for r in rows}) == 4
    assert TokenEntry.objects.filter(kind="grant").count() == 2


def test_cancel_at_end_then_new_purchase_preserves_package(annual):
    paid(annual)
    user, remote, _ = annual
    package = credit_purchase(user, 35, reference="package-separate")
    sub = Subscription.objects.get()
    sub.cancel_at_period_end = True
    sub.save(update_fields=("cancel_at_period_end",))
    for i in range(1, 12):
        issue_due_installments(sub, boundary(dt(2024, 1, 31), i), plan=plan())
    assert AnnualInstallment.objects.filter(subscription=sub, status="granted").count() == 12
    sub.status = "canceled"
    sub.ended_at = sub.current_period_end
    sub.save(update_fields=("status", "ended_at"))
    fresh = Subscription.objects.create(user=user, plan_key="personal", stripe_subscription_id="fresh",
        stripe_price_id="price", status="active", current_period_start=dt(2025, 1, 31), current_period_end=dt(2026, 1, 31), paid_term_start=dt(2025, 1, 31), paid_term_end=dt(2026, 1, 31))
    issue_due_installments(fresh, dt(2025, 1, 31), plan=plan())
    assert AnnualInstallment.objects.filter(subscription=fresh, index=0, status="granted").exists()
    package.refresh_from_db()
    assert package.remaining == 35


def test_immediate_end_leaves_other_credits(annual):
    paid(annual)
    user, _, _ = annual
    sub = Subscription.objects.get()
    package = credit_purchase(user, 35, reference="package-separate")
    other = grant_tokens(user, 10, expires_at=dt(2025, 1, 31), reference="unrelated", purpose="other")
    end_installments(sub, dt(2024, 2, 1))
    end_installments(sub, dt(2024, 2, 1))
    assert AnnualInstallment.objects.filter(status="ended").count() == 11
    package.refresh_from_db(); other.refresh_from_db()
    assert (package.remaining, other.remaining) == (35, 10)


def test_withdrawal_stops_windows_once_without_touching_other_credits(annual, monkeypatch):
    from django_core_micha.billing.withdrawal import complete_withdrawal
    paid(annual)
    user, remote, _ = annual
    sub = Subscription.objects.get()
    package = credit_purchase(user, 35, reference="withdrawal-package")
    other = grant_tokens(user, 10, expires_at=dt(2025, 1, 31), reference="withdrawal-other", purpose="other")
    from django_core_micha.billing.models import PaymentDelivery
    from django_core_micha.billing.payment_delivery import apply_delivery
    payload = dict(PaymentDelivery.objects.get(kind="payment_confirmed").payload)
    payload.update(delivery_id="withdrawal", sequence=2, kind="withdrawal_confirmed",
                   refund_minor=10000, refund_id="re_withdraw", occurred_at=dt(2024, 2, 1).isoformat())
    assert apply_delivery(payload) == "applied"
    assert apply_delivery(payload) == "duplicate"
    assert AnnualInstallment.objects.filter(status="ended").count() == 11
    package.refresh_from_db(); other.refresh_from_db()
    assert (package.remaining, other.remaining) == (35, 10)


def test_legacy_term_changes_cadence_only_on_fresh_purchase(annual):
    user, remote, _ = annual
    sub = Subscription.objects.create(user=user, plan_key="personal", stripe_subscription_id=remote["id"],
        stripe_price_id="price", status="active", current_period_start=dt(2024, 1, 31), current_period_end=dt(2025, 1, 31))
    grant_tokens(user, 240, expires_at=sub.current_period_end,
        reference=f"stripe:{sub.stripe_subscription_id}:{int(sub.current_period_start.timestamp())}", purpose="plan:personal")
    assert issue_due_installments(sub, dt(2024, 5, 1), plan=plan()) == []
    sub.status = "canceled"; sub.save(update_fields=("status",))
    fresh = Subscription.objects.create(user=user, plan_key="personal", stripe_subscription_id="fresh_legacy",
        status="active", current_period_start=dt(2025, 1, 31), current_period_end=dt(2026, 1, 31), paid_term_start=dt(2025, 1, 31), paid_term_end=dt(2026, 1, 31))
    issue_due_installments(fresh, dt(2025, 1, 31), plan=plan())
    assert AnnualInstallment.objects.filter(subscription=fresh, index=0).count() == 1


def test_reconcile_alone_reconstructs_paid_term(annual, monkeypatch, settings):
    from django_core_micha.billing.tests.central_fakes import install
    from django_core_micha.billing.tests.test_installment_reconstruction import subscription
    subscription(annual)
    now = dt(2024, 5, 1)
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: now)
    install(monkeypatch, settings)  # central reconcile never needs Stripe; BCO has nothing to deliver
    assert not AnnualInstallment.objects.exists()
    call_command("billing_reconcile", stdout=StringIO())
    assert list(AnnualInstallment.objects.order_by("index").values_list("status", flat=True)) == ["missed", "missed", "missed", "granted"]
