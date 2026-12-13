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


def test_second_contract_for_blocked_subject_is_rejected_not_raised(delivery):
    assert apply_delivery(delivery) == "applied"
    first = ObjectCheckoutAttempt.objects.get()
    other = ObjectCheckoutAttempt.objects.create(subject=first.subject, payer=first.payer, reference="object-reference-2",
        plan_key="project", idempotency_key="y" * 16, stripe_price_id=first.stripe_price_id)
    second = {**delivery, "delivery_id": "second-contract", "purchase_ref": other.reference, "contract_ref": "object-contract-2",
              "payment_ref": "payment-2"}
    assert apply_delivery(second) == "rejected"  # recorded, never a rollback that a retry would repeat
    assert PaymentDelivery.objects.get(delivery_id="second-contract").reason == "contract_binding"
    assert apply_delivery(second) == "duplicate"
    assert ObjectSubscription.objects.count() == 1


def test_late_refund_of_ended_contract_applies_while_another_contract_blocks(delivery):
    assert apply_delivery(delivery) == "applied"
    ended = {**delivery, "delivery_id": "end-a", "sequence": 2, "kind": "entitlement_ended", "payment_ref": "end-a"}
    assert apply_delivery(ended) == "applied"
    first = ObjectCheckoutAttempt.objects.get()
    other = ObjectCheckoutAttempt.objects.create(subject=first.subject, payer=first.payer, reference="object-reference-b",
        plan_key="project", idempotency_key="z" * 16, stripe_price_id=first.stripe_price_id)
    second = {**delivery, "delivery_id": "pay-b", "purchase_ref": other.reference, "contract_ref": "object-contract-b",
              "payment_ref": "payment-b"}
    assert apply_delivery(second) == "applied"
    refund = {**delivery, "delivery_id": "refund-a", "sequence": 3, "kind": "refund_confirmed", "refund_minor": 1000}
    assert apply_delivery(refund) == "applied"  # not a contract_binding rejection merely because contract B is active
    assert ObjectSubscription.objects.get(stripe_subscription_id="object-contract-b").blocks_purchase


def test_rejected_pending_delivery_is_replaced_by_corrected_redelivery(delivery):
    assert apply_delivery(delivery) == "applied"
    renewal = lambda **kw: {**delivery, "kind": "payment_confirmed", **kw}
    gap = renewal(delivery_id="gap", sequence=3, payment_ref="p3", term_start="2026-03-15T00:00:00+00:00",
                  term_end="2026-04-15T00:00:00+00:00")
    assert apply_delivery(gap) == "pending"
    two = renewal(delivery_id="two", sequence=2, payment_ref="p2", term_start="2026-02-01T00:00:00+00:00",
                  term_end="2026-03-01T00:00:00+00:00")
    assert apply_delivery(two) == "applied"
    rejected = PaymentDelivery.objects.get(delivery_id="gap")
    assert (rejected.status, rejected.reason, rejected.effect_key) == ("rejected", "term_gap", None)
    # a replay of the rejected effect is judged again (a rejection consumes nothing), never "duplicate"
    assert apply_delivery({**gap, "delivery_id": "gap-again"}) == "rejected"
    assert PaymentDelivery.objects.get(delivery_id="gap-again").reason == "term_gap"
    # the sequence does not advance past a rejection; an explicit corrected redelivery resumes it
    fixed = renewal(delivery_id="gap-fixed", sequence=3, payment_ref="p3", term_start="2026-03-01T00:00:00+00:00",
                    term_end="2026-04-01T00:00:00+00:00")
    assert apply_delivery(fixed) == "applied"
    assert ObjectSubscription.objects.get().current_period_end.isoformat() == fixed["term_end"]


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
