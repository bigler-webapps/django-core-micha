import pytest
from unittest.mock import Mock

from django_core_micha.billing.models import ObjectSubscription
from django_core_micha.billing.object_portal import cancel_object_at_term_end, create_object_portal
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.test_payment_delivery_object import delivery
from django_core_micha.billing.tests.test_central_object_checkout import project
from django_core_micha.billing.tests.central_fakes import catalogue

pytestmark = pytest.mark.django_db(transaction=True)


def test_authorized_cancel_and_payer_portal(delivery, monkeypatch, django_user_model):
    assert apply_delivery(delivery) == "applied"
    sub = ObjectSubscription.objects.get()
    admin = django_user_model.objects.create_user(username="admin")
    cancel = Mock(return_value={})
    portal = Mock(return_value={"url": "https://bco.example.test"})
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.cancel_at_term_end", cancel)
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.portal", portal)
    with pytest.raises(PermissionError):
        create_object_portal(user=admin, subscription_id=sub.pk, return_url="https://app.test")
    assert create_object_portal(user=sub.payer, subscription_id=sub.pk, return_url="https://app.test") == "https://bco.example.test"
    cancel_object_at_term_end(user=admin, object_key="project-1", authorize=lambda u, k: True)
    cancel.assert_called_once_with("object-contract", str(admin.pk))
    sub.refresh_from_db()
    assert not sub.cancel_at_period_end


def test_object_cancel_outage_leaves_state_unchanged(delivery, monkeypatch):
    from django_core_micha.billing.central_payments import CentralUnavailable
    assert apply_delivery(delivery) == "applied"
    sub = ObjectSubscription.objects.get()
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.cancel_at_term_end",
                        Mock(side_effect=CentralUnavailable()))
    with pytest.raises(CentralUnavailable):
        cancel_object_at_term_end(user=sub.payer, object_key="project-1", authorize=lambda u, k: True)
    sub.refresh_from_db()
    assert sub.status == "active" and not sub.cancel_at_period_end


def test_object_withdrawal_uses_local_calculation_and_retries(delivery, monkeypatch):
    from datetime import datetime, timezone
    from django_core_micha.billing.central_payments import CentralUnavailable
    from django_core_micha.billing.models import Contract, Declaration
    from django_core_micha.billing.object_withdrawal import perform_object_withdrawal
    assert apply_delivery(delivery) == "applied"
    contract = Contract.objects.get()
    contract.withdrawal_policy = "full"
    contract.save(update_fields=("withdrawal_policy",))
    declaration = Declaration.objects.create(app="sample", user=contract.user, contract=contract,
        kind="withdrawal", channel="account", status="accepted", received_at=datetime(2026, 1, 2, tzinfo=timezone.utc))
    call = Mock(side_effect=[CentralUnavailable(), {}])
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.withdraw", call)
    perform_object_withdrawal(declaration)
    declaration.refresh_from_db()
    assert declaration.status == "accepted" and call.call_count == 1
    perform_object_withdrawal(declaration)
    assert call.call_count == 2 and call.call_args_list[0] == call.call_args_list[1]
    assert call.call_args.args[1]["refund_cents"] == 1000


@pytest.mark.parametrize("kind", ["subscription", "object_subscription"])
def test_legacy_cancellation_still_uses_stripe(monkeypatch, django_user_model, kind):
    from datetime import timedelta
    from types import SimpleNamespace
    from django.utils import timezone
    from django_core_micha.billing.contracts import apply_cancellation
    from django_core_micha.billing.models import Contract, Declaration, ObjectBillingSubject, Subscription
    user = django_user_model.objects.create_user(username="legacy-" + kind)
    end = timezone.now() + timedelta(days=30)
    if kind == "subscription":
        sub = Subscription.objects.create(user=user, plan_key="old", stripe_subscription_id="legacy", status="active", current_period_end=end)
    else:
        subject = ObjectBillingSubject.objects.create(app="sample", object_key="old")
        sub = ObjectSubscription.objects.create(subject=subject, payer=user, plan_key="old", stripe_subscription_id="legacy", status="active", current_period_end=end)
    contract = Contract.objects.create(user=user, app="sample", kind=kind, plan_key="old", stripe_object_id="legacy", initial_term_end=end)
    declaration = Declaration.objects.create(app="sample", user=user, contract=contract, kind="cancellation", channel="account", cancellation_type="ordinary")
    modify = Mock()
    monkeypatch.setattr("django_core_micha.billing.stripe_service._stripe", lambda: SimpleNamespace(Subscription=SimpleNamespace(modify=modify)))
    apply_cancellation(declaration)
    sub.refresh_from_db()
    assert sub.cancel_at_period_end
    modify.assert_called_once_with("legacy", cancel_at_period_end=True)
