from copy import deepcopy
from datetime import datetime, timezone
import json

import pytest
from django.test import RequestFactory

from django_core_micha.billing.models import (CheckoutAttempt, Contract, ContractPayment,
    PaymentDelivery, Subscription, TeamPackage, TokenEntry)
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.central_fakes import catalogue, identity_for, install
from django_core_micha.billing.views import checkout

pytestmark = pytest.mark.django_db


@pytest.fixture
def team_sale(catalogue, settings, monkeypatch, django_user_model):
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="team-owner")
    team = {"key": "team", "kind": "team_package", "name": "Team", "tax_code": "tx",
            "seats": 4, "term_months": 3, "token_allowance": 80,
            "prices": {"once": {"chf": 3000}}}
    tokens = {"key": "tokens", "kind": "token_package", "name": "Tokens", "tax_code": "tx",
              "tokens": 100, "prices": {"once": {"chf": 500}}}
    accept_validated_catalogue_snapshot(app="sample", scope="packages", revision=2,
                                        content={"offers": [team, tokens]})

    def make(key="team", suffix=""):
        term = "month" if key == "personal" else "once"
        revision = 1 if key == "personal" else 2
        identity = identity_for("sample", key, term, "chf", revision)
        ref = key + suffix
        attempt = CheckoutAttempt.objects.create(reference="checkout-" + ref, user=user,
            app="sample", plan_key=key, context="default", idempotency_key=ref,
            stripe_price_id=identity.price_ref)
        start = datetime(2027, 1, 1, tzinfo=timezone.utc)
        end = datetime(2027, 2 if key == "personal" else 4, 1, tzinfo=timezone.utc)
        payload = {"version": 1, "delivery_id": "delivery-" + ref, "app": "sample",
            "environment": "test", "purchase_ref": attempt.reference, "contract_ref": "contract-" + ref,
            "sequence": 1, "kind": "payment_confirmed", "payer_ref": str(user.pk),
            "beneficiary": {"type": "team" if key == "team" else "personal", "id": str(user.pk)},
            "price": {"offer_key": key, "term": term, "currency": "chf", "offer_revision": revision,
                      "price_ref": identity.price_ref, "amount_minor": identity.amount_minor},
            "term_start": start.isoformat(), "term_end": end.isoformat(), "payment_ref": "payment-" + ref,
            "amount_paid_minor": identity.amount_minor, "currency": "chf", "occurred_at": start.isoformat()}
        return payload, identity
    return user, fake, make


def test_team_wrong_term_rejected(team_sale):
    _, _, make = team_sale
    payload, _ = make()
    payload["term_end"] = "2027-03-01T00:00:00+00:00"
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason == "term"


def test_team_checkout_beneficiary(team_sale):
    user, fake, _ = team_sale
    request = RequestFactory().post("/checkout", json.dumps({"plan_key": "team", "term": "once",
        "currency": "chf", "offer_revision": 2}), content_type="application/json")
    request.user = user
    assert checkout(request).status_code == 200
    body = fake.calls[0][2]
    assert body["beneficiary"] == {"type": "team", "id": str(user.pk)}
    assert (body["offer_key"], body["term"], body["currency"], body["offer_revision"],
            body["price_ref"], body["amount_minor"]) == ("team", "once", "chf", 2,
                identity_for("sample", "team", "once", "chf", 2).price_ref, 3000)


def test_team_confirmation_and_isolation(team_sale):
    user, _, make = team_sale
    personal, _ = make("tokens")
    team, identity = make()
    assert apply_delivery(personal) == apply_delivery(team) == "applied"
    package = TeamPackage.objects.get()
    assert (package.owner, package.seats, package.stripe_ref) == (user, 4, team["contract_ref"])
    assert package.starts_at.isoformat() == team["term_start"]
    assert package.ends_at.isoformat() == team["term_end"]
    assert TokenEntry.objects.get(account__user=user, kind="purchase").remaining == 100
    assert TokenEntry.objects.get(account__team_package=package, kind="grant").remaining == 80
    contract = Contract.objects.get(stripe_object_id=team["contract_ref"])
    assert contract.published_price == identity and contract.kind == "team_package"
    assert ContractPayment.objects.get(contract=contract).currency == "chf"


@pytest.mark.parametrize("key,wrong", [("team", "personal"), ("personal", "team"), ("tokens", "team")])
def test_beneficiary_mismatch(team_sale, key, wrong):
    _, _, make = team_sale
    payload, _ = make(key)
    payload["beneficiary"]["type"] = wrong
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason == "beneficiary_mismatch"
    assert not TokenEntry.objects.exists()


def test_team_out_of_order_and_duplicate(team_sale):
    _, _, make = team_sale
    first, _ = make()
    second = deepcopy(first)
    second.update(delivery_id="later", sequence=2, kind="cancellation_scheduled")
    assert apply_delivery(second) == "pending"
    assert apply_delivery(first) == "applied"
    assert apply_delivery(first) == "duplicate"
    assert list(PaymentDelivery.objects.order_by("sequence").values_list("status", flat=True)) == ["applied", "applied"]
    assert TeamPackage.objects.count() == TokenEntry.objects.count() == ContractPayment.objects.count() == 1


@pytest.mark.parametrize("kind", ["refund_confirmed", "withdrawal_confirmed"])
def test_team_refund_only_reverses_its_credit(team_sale, kind):
    user, _, make = team_sale
    personal, _ = make("tokens")
    first, _ = make()
    other, _ = make("team", "-other")
    for payload in (personal, first, other):
        assert apply_delivery(payload) == "applied"
    refund = deepcopy(first)
    refund.update(delivery_id="refund", sequence=2, kind=kind, refund_minor=3000)
    assert apply_delivery(refund) == "applied"
    assert apply_delivery(refund) == "duplicate"
    assert TokenEntry.objects.get(account__user=user, kind="purchase").remaining == 100
    assert TokenEntry.objects.get(account__team_package__stripe_ref=first["contract_ref"], kind="grant").remaining == 0
    assert TokenEntry.objects.get(account__team_package__stripe_ref=other["contract_ref"], kind="grant").remaining == 80


def test_personal_subscription_and_team_coexist(team_sale):
    _, _, make = team_sale
    personal, _ = make("personal")
    team, _ = make()
    assert apply_delivery(personal) == apply_delivery(team) == "applied"
    assert Subscription.objects.get().status == "active"
    assert TeamPackage.objects.count() == 1


@pytest.mark.parametrize("key", ["personal", "team"])
def test_purchase_reference_cannot_bind_another_contract(team_sale, key):
    _, _, make = team_sale
    first, _ = make(key)
    assert apply_delivery(first) == "applied"
    second = {**first, "delivery_id": "other-contract", "contract_ref": "other-contract", "payment_ref": "other-payment"}
    assert apply_delivery(second) == "rejected"
    assert PaymentDelivery.objects.get(delivery_id="other-contract").reason == "contract_binding"
    assert Contract.objects.count() == ContractPayment.objects.count() == TokenEntry.objects.count() == 1
    from django_core_micha.billing.models import Purchase
    assert Purchase.objects.count() == 1


def test_full_refund_of_earlier_team_term_keeps_package_when_later_term_paid(team_sale):
    _, _, make = team_sale
    first, _ = make()
    assert apply_delivery(first) == "applied"
    renewal = {**first, "delivery_id": "renewal", "sequence": 2, "payment_ref": "payment-renewal",
               "term_start": "2027-04-01T00:00:00+00:00", "term_end": "2027-07-01T00:00:00+00:00"}
    assert apply_delivery(renewal) == "applied"
    refund = {**first, "delivery_id": "refund-first", "sequence": 3, "kind": "refund_confirmed", "refund_minor": 3000}
    assert apply_delivery(refund) == "applied"
    assert Contract.objects.get(stripe_object_id=first["contract_ref"]).status != "ended"
    assert TeamPackage.objects.get(stripe_ref=first["contract_ref"]).ends_at.isoformat() != refund["occurred_at"]


def test_team_partial_then_full_refund_ends_only_package(team_sale):
    _, _, make = team_sale
    first, _ = make()
    other, _ = make("team", "-other")
    assert apply_delivery(first) == apply_delivery(other) == "applied"
    partial = {**first, "delivery_id": "partial", "sequence": 2, "kind": "refund_confirmed", "refund_minor": 100}
    assert apply_delivery(partial) == "applied"
    package = TeamPackage.objects.get(stripe_ref=first["contract_ref"])
    assert package.ends_at.isoformat() == first["term_end"]
    full = {**partial, "delivery_id": "full", "sequence": 3, "refund_minor": 2900}
    assert apply_delivery(full) == "applied"
    assert apply_delivery(full) == "duplicate"
    package.refresh_from_db()
    assert package.ends_at.isoformat() == full["occurred_at"]
    assert Contract.objects.get(stripe_object_id=first["contract_ref"]).status == "ended"
    assert TeamPackage.objects.get(stripe_ref=other["contract_ref"]).ends_at.isoformat() == other["term_end"]


@pytest.fixture
def recurring_team_sale(catalogue, settings, monkeypatch, django_user_model):
    from uuid import uuid4
    from django.utils import timezone as django_timezone
    from django_core_micha.billing.team_terms import reserve_team_claim
    install(monkeypatch, settings)
    owner = django_user_model.objects.create_user(username="recurring-owner")
    offer = {"key": "team_5", "kind": "team_subscription", "name": "Team 5", "tax_code": "tx",
             "seats": 5, "monthly_allowance": 10000,
             "prices": {"month": {"chf": 12000}, "year": {"chf": 120000}}}
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=7, content={"offers": [offer]})
    def make(interval):
        identity = identity_for("sample", "team_5", interval, "chf", 7)
        team = uuid4()
        attempt = CheckoutAttempt.objects.create(reference="recurring-" + interval, user=owner,
            app="sample", plan_key="team_5", context="team_subscription", stripe_price_id=identity.price_ref,
            team_uuid=team, team_environment="test")
        reserve_team_claim(attempt)
        start = django_timezone.now().replace(microsecond=0)
        from django_core_micha.billing.installment_schedule import boundary
        end = boundary(start, 1 if interval == "month" else 12)
        payload = {"version": 1, "delivery_id": "d-" + interval, "app": "sample", "environment": "test",
            "purchase_ref": attempt.reference, "contract_ref": "c-" + interval, "sequence": 1,
            "kind": "payment_confirmed", "payer_ref": str(owner.pk),
            "beneficiary": {"type": "team", "id": str(team)},
            "price": {"offer_key": "team_5", "term": interval, "currency": "chf", "offer_revision": 7,
                      "price_ref": identity.price_ref, "amount_minor": identity.amount_minor},
            "term_start": start.isoformat(), "term_end": end.isoformat(), "payment_ref": "p-" + interval,
            "amount_paid_minor": identity.amount_minor, "currency": "chf", "occurred_at": start.isoformat()}
        return attempt, identity, payload
    return make


@pytest.mark.parametrize("interval", ["month", "year"])
def test_recurring_team_confirmation_and_replay(recurring_team_sale, interval):
    from django_core_micha.billing.models import TeamPaidTerm, TeamTermInstallment
    attempt, identity, payload = recurring_team_sale(interval)
    assert apply_delivery(payload) == "applied"
    assert apply_delivery(payload) == "duplicate"
    term = TeamPaidTerm.objects.get()
    assert (term.checkout_attempt, term.settlement_reference, term.interval) == (attempt, payload["payment_ref"], interval)
    assert term.package.owner == attempt.user and term.package.purchase_attempt == attempt
    assert Contract.objects.get().published_price == identity
    assert ContractPayment.objects.get().amount_paid_cents == identity.amount_minor
    assert TeamTermInstallment.objects.get().grant.remaining == 10000
    assert TokenEntry.objects.count() == 1


def test_recurring_team_failed_and_wrong_beneficiary(recurring_team_sale):
    from django_core_micha.billing.models import TeamPaidTerm, TeamSubscriptionClaim
    attempt, _, payload = recurring_team_sale("month")
    wrong = deepcopy(payload)
    wrong["beneficiary"]["id"] = "00000000-0000-0000-0000-000000000000"
    assert apply_delivery(wrong) == "rejected"
    failed = {**payload, "delivery_id": "failure", "kind": "payment_failed"}
    assert apply_delivery(failed) == "applied"
    attempt.refresh_from_db()
    assert attempt.status == "failed"
    assert TeamSubscriptionClaim.objects.get().pending_attempt is None
    assert not TeamPaidTerm.objects.exists() and not TokenEntry.objects.exists()


def test_recurring_team_renewal_keeps_original_payer_and_price(recurring_team_sale, monkeypatch):
    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import TeamPaidTerm
    attempt, identity, first = recurring_team_sale("month")
    assert apply_delivery(first) == "applied"
    start = datetime.fromisoformat(first["term_end"])
    monkeypatch.setattr("django_core_micha.billing.payment_delivery.timezone.now", lambda: start)
    renewal = {**first, "delivery_id": "renewal-recurring", "sequence": 2,
        "payment_ref": "renewal-payment", "term_start": start.isoformat(),
        "term_end": boundary(datetime.fromisoformat(first["term_start"]), 2).isoformat(), "occurred_at": start.isoformat()}
    assert apply_delivery(renewal) == "applied"
    assert apply_delivery(renewal) == "duplicate"
    from django_core_micha.billing.payment_delivery import apply_pending
    receipt = PaymentDelivery.objects.get(delivery_id=renewal["delivery_id"])
    receipt.status, receipt.applied_at = "pending", None
    receipt.save(update_fields=["status", "applied_at"])
    cancel = {**renewal, "delivery_id": "after-restore", "sequence": 3, "kind": "cancellation_scheduled"}
    assert apply_delivery(cancel) == "pending"
    apply_pending(renewal["contract_ref"])
    receipt.refresh_from_db()
    assert receipt.status == "applied"
    assert Contract.objects.get().status == "cancellation_scheduled"
    assert apply_delivery(renewal) == "duplicate"
    initial = PaymentDelivery.objects.get(delivery_id=first["delivery_id"])
    initial.status, initial.applied_at = "pending", None
    initial.save(update_fields=["status", "applied_at"])
    apply_pending(first["contract_ref"])
    initial.refresh_from_db()
    assert initial.status == "applied"
    assert TeamPackage.objects.get().term_start == start
    assert Contract.objects.get().status == "cancellation_scheduled"
    assert TeamPaidTerm.objects.count() == 2
    assert all(term.checkout_attempt_id == attempt.pk for term in TeamPaidTerm.objects.all())
    contract = Contract.objects.get()
    assert contract.user == attempt.user and contract.published_price == identity
    assert list(contract.payments.order_by("pk").values_list("billing_reason", flat=True)) == ["initial", "renewal"]
    assert TokenEntry.objects.count() == 2


@pytest.mark.parametrize("year, feb_day, reordered", [(2027, 28, False), (2028, 29, True)])
def test_team_month_end_renewal_and_restore(recurring_team_sale, monkeypatch, year, feb_day, reordered):
    from django_core_micha.billing.models import TeamPaidTerm, TeamTermInstallment
    from django_core_micha.billing.payment_delivery import apply_pending

    jan = datetime(year, 1, 31, 12, tzinfo=timezone.utc)
    feb = jan.replace(month=2, day=feb_day)
    mar = jan.replace(month=3)
    monkeypatch.setattr("django_core_micha.billing.payment_delivery.timezone.now", lambda: jan)
    _, _, first = recurring_team_sale("month")
    renewal = {**first, "sequence": 2, "delivery_id": "feb", "payment_ref": "feb-paid",
               "term_start": feb.isoformat(), "term_end": mar.isoformat(), "occurred_at": feb.isoformat()}
    if reordered:
        assert apply_delivery(renewal) == "pending"
    assert apply_delivery(first) == "applied"
    monkeypatch.setattr("django_core_micha.billing.payment_delivery.timezone.now", lambda: feb)
    drift = {**renewal, "delivery_id": "drift", "term_end": mar.replace(day=feb_day).isoformat()}
    assert apply_delivery(drift) == "rejected"
    if not reordered:
        assert apply_delivery(renewal) == "applied"
    apply_pending(first["contract_ref"])
    receipt = PaymentDelivery.objects.get(delivery_id="feb")
    assert receipt.status == "applied"
    receipt.status, receipt.applied_at = "pending", None
    receipt.save(update_fields=["status", "applied_at"])
    apply_pending(first["contract_ref"])
    receipt.refresh_from_db()
    assert receipt.status == "applied"
    assert apply_delivery(renewal) == "duplicate"
    term = TeamPaidTerm.objects.get(settlement_reference="feb-paid")
    assert term.ends_at == TeamTermInstallment.objects.get(term=term).grant.expires_at == mar
    assert ContractPayment.objects.count() == TokenEntry.objects.count() == 2


def test_recurring_early_renewal_preserves_member_limit_until_boundary(recurring_team_sale, settings, monkeypatch):
    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import TeamSeat
    from django_core_micha.billing.team_billing import TeamContext, confirm_binding, reserve_team_cost, team_preview
    from django_core_micha.billing.metering import MeteringError
    from django_core_micha.billing.metering_settlement import settle_ai_reservation
    from django_core_micha.billing.team_billing import original_payer
    from django_core_micha.billing.payment_delivery import apply_pending
    attempt, _, first = recurring_team_sale("month")
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"unit": {"input": "5000", "output": "0", "currency": "CHF"}}
    assert apply_delivery(first) == "applied"
    package = TeamPackage.objects.get()
    context = TeamContext("sample", attempt.team_uuid, attempt.user_id, True, package.pk, 1, True)
    confirm_binding(attempt.user, context, ceilings={str(attempt.user_id): 1})
    TeamSeat.objects.create(package=package, user=attempt.user)
    hold = reserve_team_cost(attempt.user, context, reference="first", purpose="chat", model="unit", max_input_tokens=2, max_output_tokens=1)
    seat = TeamSeat.objects.get(package=package, user=attempt.user)
    seat.active = False
    seat.save(update_fields=["active"])
    payment = settle_ai_reservation(original_payer(hold), "first", input_tokens=1, output_tokens=0)
    assert payment.reservation_id == hold.pk
    seat.active = True
    seat.save(update_fields=["active"])
    start = datetime.fromisoformat(first["term_end"])
    renewal = {**first, "delivery_id": "early-renewal", "sequence": 2, "payment_ref": "early-payment",
               "term_start": start.isoformat(), "term_end": boundary(datetime.fromisoformat(first["term_start"]), 2).isoformat()}
    assert apply_delivery(renewal) == "pending"
    delivery = PaymentDelivery.objects.get(delivery_id="early-renewal")
    package.refresh_from_db()
    assert package.term_revision == 1
    with pytest.raises(MeteringError, match="member_limit"):
        reserve_team_cost(attempt.user, context, reference="second", purpose="chat", model="unit", max_input_tokens=2, max_output_tokens=1)
    monkeypatch.setattr("django_core_micha.billing.payment_delivery.timezone.now", lambda: start)
    apply_pending(first["contract_ref"])
    delivery.refresh_from_db()
    assert delivery.status == "applied"
    assert team_preview(attempt.user, context)["term_revision"] == 2


def test_replacement_after_early_end_and_future_term_blocks_purchase(recurring_team_sale):
    from datetime import timedelta
    from django_core_micha.billing.models import TeamPaidTerm
    from django_core_micha.billing.team_billing import TeamContext
    from django_core_micha.billing.team_contracts import team_state
    from django_core_micha.billing.team_terms import record_team_paid_term, reserve_team_claim
    attempt, _, first = recurring_team_sale("month")
    assert apply_delivery(first) == "applied"
    term = TeamPaidTerm.objects.get()
    now = datetime.fromisoformat(first["term_start"]) + timedelta(seconds=1)
    term.ended_at = now
    term.save(update_fields=["ended_at"])
    future = record_team_paid_term(attempt, package=term.package, settlement_reference="future",
        starts_at=term.ends_at, ends_at=term.ends_at + timedelta(days=30), interval="month", monthly_allowance=10000)
    request = RequestFactory().get("/me")
    request.user = attempt.user
    context = TeamContext("sample", attempt.team_uuid, attempt.user_id, True, authority=True, can_purchase=True, environment="test")
    assert team_state(request, context)["can_purchase"] is False
    future.ended_at = now
    future.save(update_fields=["ended_at"])
    replacement = CheckoutAttempt.objects.create(reference="replacement", user=attempt.user, app=attempt.app,
        plan_key=attempt.plan_key, context=attempt.context, team_uuid=attempt.team_uuid, team_environment="test",
        idempotency_key="replacement")
    reserve_team_claim(replacement, now=now)
    new = record_team_paid_term(replacement, package=term.package, settlement_reference="replacement-payment",
        starts_at=now, ends_at=term.ends_at, interval="month", monthly_allowance=10000)
    assert new.starts_at == term.ended_at


def test_paid_term_replay_after_delivery_state_restore(recurring_team_sale):
    from django_core_micha.billing.models import TeamPaidTerm, TeamTermInstallment
    from django_core_micha.billing.payment_delivery import apply_pending
    _, _, payload = recurring_team_sale("month")
    assert apply_delivery(payload) == "applied"
    term = TeamPaidTerm.objects.get()
    delivery = PaymentDelivery.objects.get(delivery_id=payload["delivery_id"])
    delivery.status, delivery.applied_at = "pending", None
    delivery.save(update_fields=["status", "applied_at"])
    apply_pending(payload["contract_ref"])
    delivery.refresh_from_db()
    assert delivery.status == "applied"
    assert TeamPaidTerm.objects.get().pk == term.pk
    apply_pending(payload["contract_ref"])
    assert apply_delivery(payload) == "duplicate"
    assert ContractPayment.objects.count() == 1
    assert TeamPaidTerm.objects.count() == TeamTermInstallment.objects.count() == TokenEntry.objects.count() == 1


@pytest.mark.parametrize("conflict", ["payment", "claim", "term", "contract", "receipt", "amount"])
def test_restore_refuses_inconsistent_team_evidence(recurring_team_sale, conflict):
    from uuid import uuid4
    from django_core_micha.billing.models import TeamPaidTerm, TeamSubscriptionClaim
    from django_core_micha.billing.payment_delivery import apply_pending

    _, _, payload = recurring_team_sale("month")
    assert apply_delivery(payload) == "applied"
    row = PaymentDelivery.objects.get()
    row.status, row.applied_at = "pending", None
    if conflict == "payment":
        ContractPayment.objects.update(stripe_payment_intent_id="another-payment")
    elif conflict == "claim":
        TeamSubscriptionClaim.objects.update(team=uuid4())
    elif conflict == "term":
        TeamPaidTerm.objects.update(settlement_reference="another-payment")
    elif conflict == "contract":
        Contract.objects.update(plan_key="different")
    elif conflict == "receipt":
        row.effect_key = None
    else:
        ContractPayment.objects.update(amount_paid_cents=1)
    row.save()
    apply_pending(row.contract_ref)
    apply_pending(row.contract_ref)
    row.refresh_from_db()
    assert (row.status, row.reason) == ("rejected", "team_term_conflict")
    assert ContractPayment.objects.count() == TeamPaidTerm.objects.count() == TokenEntry.objects.count() == 1


def test_invalid_historical_receipt_does_not_hold_next_event(recurring_team_sale):
    from django_core_micha.billing.payment_delivery import apply_pending

    _, _, first = recurring_team_sale("month")
    assert apply_delivery(first) == "applied"
    failed = {**first, "sequence": 2, "delivery_id": "failed-renewal", "kind": "payment_failed"}
    assert apply_delivery(failed) == "applied"
    cancel = {**first, "sequence": 3, "delivery_id": "scheduled", "kind": "cancellation_scheduled"}
    assert apply_delivery(cancel) == "applied"
    PaymentDelivery.objects.filter(sequence=1).update(status="pending", applied_at=None, effect_key=None)
    PaymentDelivery.objects.filter(sequence=3).update(status="pending", applied_at=None)
    Contract.objects.update(status="active", cancel_effective_at=None)
    apply_pending(first["contract_ref"])
    assert PaymentDelivery.objects.get(sequence=1).status == "rejected"
    assert PaymentDelivery.objects.get(sequence=3).status == "applied"
    assert Contract.objects.get().status == "cancellation_scheduled"
    assert ContractPayment.objects.count() == TokenEntry.objects.count() == 1


def test_paid_team_contract_response_and_management(recurring_team_sale, settings, monkeypatch, django_user_model):
    from dataclasses import replace
    from uuid import uuid4
    from django.http import Http404
    from django_core_micha.billing.team_billing import TeamContext, confirm_binding
    from django_core_micha.billing.team_contracts import team_state
    from django_core_micha.billing.views import contract_cancel, portal
    attempt, _, payload = recurring_team_sale("month")
    assert apply_delivery(payload) == "applied"
    package = TeamPackage.objects.get()
    context = TeamContext("sample", attempt.team_uuid, attempt.user_id, True, package.pk, 1, True,
                          can_purchase=True, environment="test")
    confirm_binding(attempt.user, context, ceilings={})
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: context
    monkeypatch.setattr("django_core_micha.billing.views._contract_config_enabled", lambda: True)
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.portal", lambda *args: {"url": "https://example.test/portal"})
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.cancel_at_term_end", lambda *args: {})
    contract = Contract.objects.get()
    def request(user):
        result = RequestFactory().post("/", json.dumps({"contract_reference": contract.reference}), content_type="application/json")
        result.user = user
        return result
    assert team_state(request(attempt.user), context)["contract"]["reference"] == contract.reference
    assert portal(request(attempt.user)).status_code == 200
    assert contract_cancel(request(attempt.user), contract.reference).status_code == 202
    other = django_user_model.objects.create_user(username="other-team-member")
    assert team_state(request(other), replace(context, member_id=other.pk))["contract"] is None
    for actor, invalid in ((other, replace(context, member_id=other.pk)),
                           (attempt.user, replace(context, revision=2)),
                           (attempt.user, replace(context, team=uuid4()))):
        settings.DCM_BILLING_TEAM_CONTEXT = lambda request, value=invalid: value
        assert portal(request(actor)).status_code == 403
        with pytest.raises(Http404):
            contract_cancel(request(actor), contract.reference)


def test_recurring_team_cancellation_and_end_after_reordered_delivery(recurring_team_sale, monkeypatch):
    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import TeamPaidTerm, TeamTermInstallment
    from django_core_micha.billing.team_grants import grant_due

    _, _, first = recurring_team_sale("year")
    start = datetime.fromisoformat(first["term_start"])
    cancel = {**first, "delivery_id": "cancel-team", "sequence": 2, "kind": "cancellation_scheduled"}
    assert apply_delivery(cancel) == "pending"
    assert apply_delivery(first) == "applied"
    contract = Contract.objects.get()
    assert (contract.kind, contract.status) == ("team_subscription", "cancellation_scheduled")
    assert contract.cancel_effective_at.isoformat() == first["term_end"]
    assert not Subscription.objects.exists()
    term = TeamPaidTerm.objects.get()
    second = boundary(start, 1)
    grant_due(term, now=second)
    assert TeamTermInstallment.objects.count() == 2
    ended_at = second + (boundary(start, 2) - second) / 2
    ended = {**first, "delivery_id": "end-team", "sequence": 3, "kind": "entitlement_ended",
             "occurred_at": ended_at.isoformat()}
    assert apply_delivery(ended) == "applied"
    assert apply_delivery(ended) == "duplicate"
    from django_core_micha.billing.payment_delivery import apply_pending
    receipt = PaymentDelivery.objects.get(delivery_id=first["delivery_id"])
    receipt.status, receipt.applied_at = "pending", None
    receipt.save(update_fields=["status", "applied_at"])
    apply_pending(first["contract_ref"])
    receipt.refresh_from_db()
    assert receipt.status == "applied"
    assert ContractPayment.objects.count() == 1
    contract.refresh_from_db()
    term.refresh_from_db()
    assert contract.status == "ended" and term.ended_at == ended_at
    assert term.package.ends_at == ended_at
    assert TeamTermInstallment.objects.get(index=1).grant.remaining == 0
    grant_due(term, now=boundary(start, 3))
    assert TeamTermInstallment.objects.count() == 2


def test_recurring_team_failed_renewal_preserves_paid_term(recurring_team_sale):
    from django_core_micha.billing.models import TeamPaidTerm
    _, _, first = recurring_team_sale("month")
    assert apply_delivery(first) == "applied"
    failed = {**first, "delivery_id": "failed-renewal", "sequence": 2,
              "kind": "payment_failed", "payment_ref": "failed-payment"}
    assert apply_delivery(failed) == "applied"
    assert apply_delivery(failed) == "duplicate"
    contract = Contract.objects.get()
    assert (contract.kind, contract.status) == ("team_subscription", "active")
    assert TeamPaidTerm.objects.count() == ContractPayment.objects.count() == 1
    assert TokenEntry.objects.get(kind="grant").remaining == 10000


class TeamTestAuthentication:
    user = None

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.user = self.user
        return self.get_response(request)


def test_me_http_team_subscription_opt_in(recurring_team_sale, settings, client, monkeypatch):
    from dataclasses import replace
    from django_core_micha.billing.team_billing import TeamContext, confirm_binding
    attempt, _, payload = recurring_team_sale("month")
    assert apply_delivery(payload) == "applied"
    package = TeamPackage.objects.get()
    context = TeamContext("sample", attempt.team_uuid, attempt.user_id, True, package.pk, 1, True,
                          can_purchase=True, environment="test")
    confirm_binding(attempt.user, context, ceilings={})
    settings.ROOT_URLCONF = "django_core_micha.billing.urls"
    settings.MIDDLEWARE = [f"{__name__}.TeamTestAuthentication"]
    monkeypatch.setattr(TeamTestAuthentication, "user", attempt.user)
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: context
    legacy = client.get("/me/").json()
    assert "team_subscription" not in legacy
    assert "plans" not in legacy or all(p["kind"] != "team_subscription" for p in legacy["plans"])
    response = client.get("/me/", {"team_subscriptions": "1"})
    assert response.status_code == 200
    body = response.json()
    assert any(p["kind"] == "team_subscription" for p in body["plans"])
    assert body["team_subscription"]["contract"]["reference"] == Contract.objects.get().reference
    for invalid in (None, replace(context, active_member=False), replace(context, authority=False),
                    replace(context, revision=2), replace(context, environment="other")):
        settings.DCM_BILLING_TEAM_CONTEXT = lambda request, value=invalid: value
        response = client.get("/me/", {"team_subscriptions": "1"})
        assert response.status_code == 200
        body = response.json()
        assert "team_subscription" not in body
        assert all(p["kind"] != "team_subscription" for p in body["plans"])
