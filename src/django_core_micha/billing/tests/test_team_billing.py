"""Synthetic team checkout, app authority, reservation and recovery contracts."""
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from django.db import connection, connections
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing.installment_schedule import boundary
from django_core_micha.billing.metering import MeteringError, reserve_ai_cost
from django_core_micha.billing.metering_settlement import reverse_ai_settlement, settle_ai_reservation
from django_core_micha.billing.models import (AIReservation, CheckoutAttempt, TeamBinding,
    TeamPackage, TeamSeat, TokenEntry)
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.services import InsufficientTokens, credit_purchase, token_balance
from django_core_micha.billing.team_billing import (TeamContext, confirm_binding, original_payer,
    reserve_team_cost, team_preview)
from django_core_micha.billing.tests.test_payment_delivery_team import catalogue, team_sale
from django_core_micha.billing.views import checkout, me

pytestmark = pytest.mark.django_db
TEAM = UUID("a3a64328-9d89-49ac-b29d-34fc68656c79")
COST = dict(reference="job", purpose="chat", model="unit", max_input_tokens=2, max_output_tokens=1)


@pytest.fixture
def purchases(team_sale, settings):
    owner, fake, make = team_sale
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"unit": {"input": "5000", "output": "0", "currency": "CHF"}}

    def create(suffix="", team=TEAM, days=2, deliver=True):
        payload, _ = make(suffix=suffix)
        attempt = CheckoutAttempt.objects.get(reference=payload["purchase_ref"])
        attempt.team_uuid, attempt.team_environment = team, "test"
        attempt.save()
        start = timezone.now() - timedelta(days=days)
        payload.update(beneficiary={"type": "team", "id": str(team)}, term_start=start.isoformat(),
                       term_end=boundary(start, 3).isoformat(), occurred_at=start.isoformat())
        if not deliver:
            return payload
        assert apply_delivery(payload) == "applied"
        package = TeamPackage.objects.get(purchase_attempt=attempt)
        TeamSeat.objects.create(package=package, user=owner)
        return TeamContext("sample", team, owner.pk, True, package.pk, 1, True), package, payload
    return owner, fake, create


def test_checkout_authority_and_selected_beneficiary(purchases, settings):
    owner, fake, create = purchases
    ctx = TeamContext("sample", TEAM, owner.pk, True)
    req = RequestFactory().post("/checkout", json.dumps({"plan_key": "team", "term": "once",
        "currency": "chf", "offer_revision": 2}), content_type="application/json")
    req.user = owner
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: ctx
    assert checkout(req).status_code == 403 and not fake.calls
    ctx = replace(ctx, authority=True)
    assert checkout(req).status_code == 200
    assert fake.calls[0][2]["beneficiary"] == {"type": "team", "id": str(TEAM)}
    assert fake.calls[0][2]["payer_ref"] == str(owner.pk)
    payload = create(deliver=False)
    payload["beneficiary"]["id"] = str(uuid4())
    assert apply_delivery(payload) == "rejected"
    assert not TeamPackage.objects.exists()
    first, _, paid = create("first")
    other = create("other", uuid4(), deliver=False)
    assert apply_delivery(dict(other, payment_ref=paid["payment_ref"])) == "rejected"
    assert TeamPackage.objects.count() == 1


def test_context_only_response_and_limits(purchases, settings):
    owner, fake, create = purchases
    other, early, _ = create("early", uuid4(), 10)
    confirm_binding(owner, other, ceilings={})
    ctx, package, _ = create()
    credit_purchase(owner, 100, reference="personal")
    assert team_preview(owner, ctx)["reason"] == "team_unbound"
    binding = confirm_binding(owner, ctx, ceilings={str(owner.pk): 1})
    for field, value, reason in (("app", "wrong", "team_app_mismatch"), ("ambiguous", True, "team_ambiguous"),
                                  ("active_member", False, "team_membership_required"), ("revision", None, "team_unbound"),
                                  ("package_id", early.pk, "team_purchase_mismatch")):
        with pytest.raises(MeteringError, match=reason):
            reserve_team_cost(owner, replace(ctx, **{field: value}), **COST)
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: ctx
    req = RequestFactory().get("/me")
    req.user = owner
    expected = {"team_uuid": str(TEAM), "package_id": package.pk, "revision": 1, "app": "sample",
                "term_revision": 1, "ends_at": package.ends_at.isoformat(), "team_remaining_chf": "0.8",
                "member_limit_tokens": 1, "member_remaining_chf": "0.01", "available": True, "reason": None}
    assert json.loads(me(req).content) == {"team_billing": expected}
    from django_core_micha.billing.views import team_seats
    assert json.loads(team_seats(req).content) == {"seats": [{"user_id": owner.pk}]}
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: replace(ctx, authority=False)
    assert team_seats(req).status_code == 403
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: None
    assert team_seats(req).status_code == 403
    assert json.loads(me(req).content)["tokens"]["pool"] is None
    with pytest.raises(MeteringError, match="team_context_required"):
        reserve_ai_cost(package, **COST)
    hold = reserve_team_cost(owner, ctx, **COST)
    assert hold.binding == binding and hold.team_member_id == str(owner.pk)
    assert reserve_team_cost(owner, ctx, **COST) == hold
    assert team_preview(owner, ctx)["reason"] == "member_limit"
    with pytest.raises(MeteringError, match="member_limit"):
        reserve_team_cost(owner, ctx, **dict(COST, reference="extra"))
    seat = TeamSeat.objects.get(package=package)
    seat.active = False
    seat.save()
    assert team_preview(owner, ctx) == {"available": False, "reason": "team_seat_required"}
    with pytest.raises(MeteringError, match="team_seat_required"):
        reserve_team_cost(owner, ctx, **COST)
    with pytest.raises(MeteringError, match="team_seat_required"):
        reserve_team_cost(owner, ctx, **dict(COST, reference="revoked"))
    payment = settle_ai_reservation(original_payer(hold), "job", input_tokens=1, output_tokens=0)
    assert payment.carry_after_pico == 5_000_000_000
    assert settle_ai_reservation(original_payer(hold), "job", input_tokens=1, output_tokens=0) == payment
    reverse_ai_settlement(original_payer(hold), "job", reason="cancel")
    seat.active = True
    seat.save()
    assert team_preview(owner, ctx) == expected
    assert token_balance(early) == 80 and token_balance(owner) == 100 and not fake.calls


def test_restore_rebind_and_forward_correction(purchases):
    owner, _, create = purchases
    ctx, old, _ = create()
    first = confirm_binding(owner, ctx, ceilings={})
    assert confirm_binding(owner, ctx, ceilings={}) == first
    hold = reserve_team_cost(owner, ctx, **COST)
    new, package, _ = create("new")
    with pytest.raises(MeteringError, match="team_conflict"):
        confirm_binding(owner, new, ceilings={})
    new = replace(new, revision=2)
    confirm_binding(owner, new, ceilings={str(owner.pk): 0})
    with pytest.raises(MeteringError, match="team_stale"):
        confirm_binding(owner, ctx, ceilings={})
    with pytest.raises(MeteringError, match="team_stale"):
        reserve_team_cost(owner, ctx, **dict(COST, reference="next"))
    with pytest.raises(MeteringError, match="team_operation_conflict"):
        reserve_team_cost(owner, new, **COST)
    with pytest.raises(MeteringError, match="team_membership_required"):
        reserve_team_cost(owner, replace(ctx, active_member=False), **COST)
    settle_ai_reservation(original_payer(hold), "job", input_tokens=2, output_tokens=0)
    assert token_balance(old) == 79 and token_balance(package) == 80
    assert team_preview(owner, new)["reason"] == "member_limit"
    corrected = replace(new, revision=3)
    confirm_binding(owner, corrected, ceilings={str(owner.pk): 5})
    assert team_preview(owner, corrected)["member_remaining_chf"] == "0.05"
    assert TeamBinding.objects.count() == 3 and AIReservation.objects.get().binding == first
    revoked = replace(new, revision=4)
    confirm_binding(owner, revoked, ceilings={}, revoked=True)
    assert team_preview(owner, revoked)["reason"] == "team_revoked"


def test_expiry_and_no_personal_fallback(purchases):
    owner, fake, create = purchases
    ctx, package, _ = create()
    confirm_binding(owner, ctx, ceilings={})
    credit_purchase(owner, 100, reference="survives")
    reserve_team_cost(owner, ctx, **dict(COST, max_input_tokens=160))
    assert team_preview(owner, ctx)["reason"] == "team_exhausted"
    with pytest.raises(InsufficientTokens):
        reserve_team_cost(owner, ctx, **dict(COST, reference="extra"))
    package.ends_at = timezone.now()
    package.save()
    assert team_preview(owner, ctx)["reason"] == "team_expired"
    assert token_balance(owner) == 100 and not fake.calls


def test_delayed_renewal_and_refund_after_reassignment(purchases, django_user_model):
    owner, _, create = purchases
    ctx, package, first = create(days=100)
    confirm_binding(owner, ctx, ceilings={})
    assert team_preview(owner, ctx)["reason"] == "team_expired"
    start = package.ends_at
    renewal = dict(first, delivery_id="renew", sequence=2, payment_ref="new",
                   term_start=start.isoformat(), term_end=boundary(start, 3).isoformat())
    assert apply_delivery(renewal) == "applied"
    assert apply_delivery(renewal) == "duplicate"
    assert apply_delivery(dict(renewal, delivery_id="transport-replay")) == "duplicate"
    assert apply_delivery(dict(renewal, payment_ref="tampered")) == "rejected"
    assert apply_delivery(dict(first, delivery_id="stale", payment_ref="other")) == "rejected"
    assert team_preview(owner, ctx)["term_revision"] == 2
    assert token_balance(package) == 80
    assert apply_delivery(dict(renewal, delivery_id="conflict", payment_ref="other")) == "rejected"
    old_refund = dict(first, delivery_id="previous-refund", sequence=3, kind="refund_confirmed",
                      occurred_at=timezone.now().isoformat(), refund_minor=3000)
    assert apply_delivery(old_refund) == "applied"
    assert token_balance(package) == 80
    TeamSeat.objects.filter(package=package).update(active=False)
    TeamSeat.objects.create(package=package, user=django_user_model.objects.create_user(username="next"))
    refund = dict(renewal, delivery_id="refund", sequence=4, kind="refund_confirmed",
                  occurred_at=timezone.now().isoformat(), refund_minor=3000)
    assert apply_delivery(refund) == "applied"
    assert apply_delivery(refund) == "duplicate"
    assert token_balance(package) == 0 and not TokenEntry.objects.filter(account__user=owner).exists()


def race(action):
    barrier = Barrier(2, timeout=10)
    def run(i):
        try:
            barrier.wait()
            return action(i)
        except (MeteringError, InsufficientTokens) as exc:
            return str(exc)
        finally:
            connections.close_all()
    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(run, (0, 1)))


@pytest.mark.django_db(transaction=True)
def test_racing_delivery_claims_and_last_credit(purchases, django_user_model):
    if connection.vendor != "postgresql":
        pytest.skip("Requires row locking")
    owner, _, create = purchases
    payload = create(deliver=False)
    assert sorted(race(lambda i: apply_delivery(payload))) == ["applied", "duplicate"]
    package = TeamPackage.objects.get()
    assert TokenEntry.objects.count() == 1
    other = django_user_model.objects.create_user(username="member")
    actors = [owner, other]
    for actor in actors:
        TeamSeat.objects.create(package=package, user=actor)
    ctx = TeamContext("sample", TEAM, owner.pk, True, package.pk, 1, True)
    results = race(lambda i: confirm_binding(owner, ctx, ceilings={str(owner.pk): i+1}))
    assert results.count("team_conflict") == 1
    ctx = replace(ctx, revision=2)
    confirm_binding(owner, ctx, ceilings={str(owner.pk): 1})
    simultaneous = race(lambda i: reserve_team_cost(owner, ctx, **dict(COST, reference=f"limit-{i}")))
    assert simultaneous.count("member_limit") == 1
    from django_core_micha.billing.metering import release_ai_reservation
    reference = AIReservation.objects.get().reference
    with pytest.raises(MeteringError, match="team_operation_conflict"):
        reserve_team_cost(other, replace(ctx, member_id=other.pk), **dict(COST, reference=reference))
    release_ai_reservation(package, reference, reason="test")
    TokenEntry.objects.update(remaining=1)
    results = race(lambda i: reserve_team_cost(actors[i], replace(ctx, member_id=actors[i].pk),
                                              **dict(COST, reference=str(i))))
    assert results.count("insufficient_tokens") == 1
    assert AIReservation.objects.filter(status="reserved").count() == 1
    assert not TokenEntry.objects.filter(account__user__isnull=False).exists()


def test_managed_context_blocks_unbound_legacy_packages(purchases, settings):
    owner, _, _ = purchases
    now = timezone.now()
    package = TeamPackage.objects.create(owner=owner, starts_at=now, ends_at=now + timedelta(days=30),
                                         plan_key="legacy", seats=1, stripe_ref="legacy")
    credit_purchase(package, 100, reference="legacy")
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: None
    with pytest.raises(MeteringError, match="team_context_required"):
        reserve_ai_cost(package, **COST)
    assert not AIReservation.objects.exists()


def test_early_renewal_waits_for_boundary_and_keeps_hold(purchases, monkeypatch):
    from django_core_micha.billing.payment_delivery import apply_pending
    owner, _, create = purchases
    ctx, package, first = create()
    confirm_binding(owner, ctx, ceilings={str(owner.pk): 2})
    hold = reserve_team_cost(owner, ctx, **COST)
    start = package.ends_at
    renewal = dict(first, delivery_id="future", sequence=2, payment_ref="future",
                   term_start=start.isoformat(), term_end=boundary(start, 3).isoformat())
    assert apply_delivery(dict(renewal, delivery_id="reused", payment_ref=first["payment_ref"])) == "rejected"
    assert apply_delivery(renewal) == "pending"
    assert TokenEntry.objects.count() == 1
    monkeypatch.setattr(timezone, "now", lambda: start)
    apply_pending(package.stripe_ref)
    assert TeamPackage.objects.get().term_revision == 2
    assert TeamPackage.objects.count() == 1
    settled = settle_ai_reservation(original_payer(hold), "job", input_tokens=2, output_tokens=0)
    assert settled.reservation.team_term == 1
    assert token_balance(package) == 79 and team_preview(owner, ctx)["member_remaining_chf"] == "0.02"


def test_recurring_team_context_fails_closed_and_hides_pending_payer(settings, django_user_model):
    from django_core_micha.billing.models import TeamSubscriptionClaim
    from django_core_micha.billing.team_contracts import team_state, verified_context

    payer = django_user_model.objects.create_user(username="team-context-payer")
    other = django_user_model.objects.create_user(username="team-context-other")
    settings.DCM_BILLING_APP = "sample"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    context = TeamContext("sample", TEAM, payer.pk, True, authority=True, can_purchase=True, environment="test")
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: context
    request = RequestFactory().get("/me/?team_subscriptions=1")
    request.user = payer
    assert verified_context(request) == context
    assert team_state(request, context) == {"team_uuid": str(TEAM), "can_purchase": True, "pending": False, "contract": None}
    attempt = CheckoutAttempt.objects.create(reference="pending-team", user=other, app="sample", plan_key="team_5",
        context="default", idempotency_key="pending-team-key", stripe_price_id="price", team_uuid=TEAM, team_environment="test")
    TeamSubscriptionClaim.objects.create(app="sample", environment="test", team=TEAM, pending_attempt=attempt)
    assert team_state(request, context) == {"team_uuid": str(TEAM), "can_purchase": False, "pending": True, "contract": None}
    for invalid in (replace(context, active_member=False), replace(context, authority=False),
                    replace(context, can_purchase=False), replace(context, ambiguous=True),
                    replace(context, environment="production"), replace(context, member_id=other.pk)):
        settings.DCM_BILLING_TEAM_CONTEXT = lambda request, value=invalid: value
        assert verified_context(request) is None
