from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest
from django_core_micha.billing.models import ObjectBillingSubject, ObjectCheckoutAttempt, ObjectSubscription, PaymentDelivery
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.central_fakes import catalogue, identity_for
from django_core_micha.billing.tests.test_central_object_checkout import project

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def delivery(project):
    fake, user, args = project
    identity = identity_for("sample", "project", "month", "chf", 2)
    subject = ObjectBillingSubject.objects.create(app="sample", object_key="project-1")
    attempt = ObjectCheckoutAttempt.objects.create(subject=subject, payer=user, reference="object-reference",
        plan_key="project", idempotency_key="x" * 16, stripe_price_id=identity.price_ref)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 2, 1, tzinfo=timezone.utc)
    return {"version": 1, "delivery_id": "one", "app": "sample", "environment": "test",
        "purchase_ref": attempt.reference, "contract_ref": "object-contract", "sequence": 1,
        "kind": "payment_confirmed", "payer_ref": str(user.pk),
        "beneficiary": {"type": "project", "id": "project-1"},
        "price": {"offer_key": "project", "term": "month", "currency": "chf", "offer_revision": 2,
                  "price_ref": identity.price_ref, "amount_minor": 1000},
        "term_start": start.isoformat(), "term_end": end.isoformat(), "payment_ref": "payment",
        "amount_paid_minor": 1000, "currency": "chf", "occurred_at": start.isoformat()}


def test_object_confirmation_and_duplicates(delivery):
    assert apply_delivery(delivery) == "applied"
    assert ObjectSubscription.objects.get().subject.object_key == "project-1"
    assert apply_delivery(delivery) == "duplicate"
    assert not ObjectCheckoutAttempt.objects.exclude(status="completed").exists()


@pytest.mark.parametrize("field,value", [("app", "another"), ("beneficiary", {"type": "personal", "id": "1"}),
                                          ("beneficiary", {"type": "project", "id": "another"})])
def test_wrong_binding_rejected(delivery, field, value):
    delivery[field] = value
    assert apply_delivery(delivery) == "rejected"
    assert not ObjectSubscription.objects.exists()


def test_out_of_order_cancellation(delivery):
    second = deepcopy(delivery)
    second.update(delivery_id="two", sequence=2, kind="cancellation_scheduled", payment_ref="second")
    assert apply_delivery(second) == "pending"
    assert apply_delivery(delivery) == "applied"
    assert ObjectSubscription.objects.get().cancel_at_period_end
    assert PaymentDelivery.objects.get(delivery_id="two").status == "applied"


@pytest.mark.parametrize("kind,status", [("payment_failed", "failed"), ("payment_expired", "expired")])
def test_initial_failure_updates_attempt(delivery, kind, status):
    delivery["kind"] = kind
    assert apply_delivery(delivery) == "applied"
    assert ObjectCheckoutAttempt.objects.get().status == status
    assert not ObjectSubscription.objects.exists()


def test_end_prevents_later_reactivation(delivery):
    assert apply_delivery(delivery) == "applied"
    ended = deepcopy(delivery)
    ended.update(delivery_id="ended", sequence=2, kind="entitlement_ended", payment_ref="end")
    assert apply_delivery(ended) == "applied"
    renewed = deepcopy(delivery)
    renewed.update(delivery_id="renewed", sequence=3, payment_ref="renewal",
                   term_start="2026-02-01T00:00:00+00:00", term_end="2026-03-01T00:00:00+00:00")
    assert apply_delivery(renewed) == "rejected"  # an ended contract is never reactivated by a later payment
    sub = ObjectSubscription.objects.get()
    assert sub.status == "canceled" and sub.ended_at is not None


def test_early_end_revokes_central_object_access(delivery):
    from django.utils import timezone as django_timezone
    from django_core_micha.billing.object_access import object_access_state
    from django_core_micha.billing.installment_schedule import boundary
    start = django_timezone.now()
    delivery.update(term_start=start.isoformat(), term_end=boundary(start, 1).isoformat())
    assert apply_delivery(delivery) == "applied"
    sub = ObjectSubscription.objects.get()
    state = lambda: object_access_state(user=sub.payer, object_key="project-1", authorize=lambda *_: True)
    assert state()["source"] == "subscription"
    ended = {**delivery, "delivery_id": "end", "sequence": 2, "kind": "entitlement_ended", "payment_ref": "end"}
    assert apply_delivery(ended) == "applied"
    sub.refresh_from_db()
    assert not sub.blocks_purchase
    assert not sub.subject.subscriptions.filter(blocks_purchase=True).exists()
    result = state()
    assert result["source"] == "none" and result["member_limit"] is None
    assert result["paid_through"] == boundary(start, 1)
    from django_core_micha.billing.models import Contract
    Contract.objects.filter(stripe_object_id="object-contract").update(published_price=None)
    assert state()["source"] == "subscription"


def test_full_refund_ends_object_entitlement(delivery):
    assert apply_delivery(delivery) == "applied"
    partial = {**delivery, "delivery_id": "partial", "sequence": 2, "kind": "refund_confirmed", "refund_minor": 100}
    assert apply_delivery(partial) == "applied"
    sub = ObjectSubscription.objects.get()
    assert sub.status == "active" and sub.blocks_purchase and sub.ended_at is None
    full = {**partial, "delivery_id": "full", "sequence": 3, "refund_minor": 900}
    assert apply_delivery(full) == "applied"
    assert apply_delivery(full) == "duplicate"
    sub.refresh_from_db()
    assert sub.status == "canceled" and not sub.blocks_purchase
    assert sub.ended_at.isoformat() == full["occurred_at"]
