from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from django_core_micha.billing.effective_usage import managed_policy
from django_core_micha.billing.metering import reserve_ai_cost, release_ai_reservation
from django_core_micha.billing.metering_settlement import settle_ai_reservation
from django_core_micha.billing.models import CentralPurchase
from django_core_micha.billing.services import credit_purchase, token_balance
from django_core_micha.billing.tests.central_fakes import declare_features, seed_entries, subscription_entry

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    settings.DCM_BILLING_APP = "synthetic"
    declare_features(settings, "chat", "paid")
    seed_entries(subscription_entry("personal", features=["chat"]),
                 subscription_entry("paid", features=["chat", "paid"]))
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"test": {"input": "10000", "output": "0", "currency": "CHF"}}
    user = get_user_model().objects.create_user(username="synthetic")
    now = timezone.now()
    CentralPurchase.objects.create(user=user, app="synthetic", purchase_id="synthetic-purchase",
        product_id="personal", kind="personal_monthly", status="active",
        period_start=now - timedelta(days=1), period_end=now + timedelta(days=30))
    credit_purchase(user, 4, reference="purchase")
    return user


def reserve(user, reference, **kwargs):
    return reserve_ai_cost(user, reference=reference, purpose="chat", model="test",
                           max_input_tokens=1, max_output_tokens=1, **kwargs)


def make_operator(user):
    user.is_superuser = True
    user.save()


def test_feature_denial_preserves_purchase_and_usage_is_unlimited(actor):
    with pytest.raises(PermissionDenied):
        reserve(actor, "denied", feature="paid")
    assert token_balance(actor) == 4
    reserve(actor, "one")
    reserve(actor, "two")
    reserve(actor, "three")
    release_ai_reservation(actor, "two", reason="cancelled")
    settled = settle_ai_reservation(actor, "one", input_tokens=1, output_tokens=0)
    assert settled.allowance_pico == 0


def test_operator_internal_usage_does_not_debit(actor):
    make_operator(actor)
    hold = reserve(actor, "internal")
    assert hold.internal_usage
    result = settle_ai_reservation(actor, "internal", input_tokens=1, output_tokens=0)
    assert result.charged_pico == 0 and result.overrun_pico == 0
    assert token_balance(actor) == 4


def test_purchased_product_resolves_plan_and_features(actor):
    from django_core_micha.billing.effective import resolve_effective_billing
    CentralPurchase.objects.filter(user=actor).update(product_id="paid")
    policy = resolve_effective_billing(app="synthetic", user=actor)
    assert policy.plan == "paid" and policy.features == {"chat", "paid"} and policy.monthly_chf is None


def test_team_metering_does_not_apply_personal_policy(actor, settings):
    from django_core_micha.billing.models import TeamPackage
    now = timezone.now()
    team = TeamPackage.objects.create(owner=actor, plan_key="team", seats=1,
        starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1), stripe_ref="synthetic-team")
    credit_purchase(team, 2, reference="team-purchase")
    assert reserve(team, "team-hold").internal_usage is False
    assert reserve(actor, "personal-hold").internal_usage is False
    settings.DCM_BILLING_FEATURES = []
    assert reserve(actor, "undeclared-hold").internal_usage is False


def test_internal_hold_does_not_reserve_purchased_credit(actor):
    from django_core_micha.billing.services import debit_tokens
    make_operator(actor)
    reserve(actor, "internal-open")
    debit_tokens(actor, 4, purpose="synthetic", reference="ordinary")
    assert token_balance(actor) == 0


def test_retry_remains_idempotent(actor):
    hold = reserve(actor, "retry")
    with pytest.raises(PermissionDenied):
        reserve(actor, "different", feature="paid")
    assert reserve(actor, "retry").pk == hold.pk


def test_underlying_plan_team_seat_owned_and_subscription(actor):
    from django_core_micha.billing.effective import resolve_effective_billing
    from django_core_micha.billing.models import Subscription, TeamPackage, TeamSeat
    CentralPurchase.objects.filter(user=actor).delete()
    now = timezone.now()
    other = get_user_model().objects.create_user(username="synthetic-owner")
    owned = TeamPackage.objects.create(owner=actor, plan_key="owned", seats=1, starts_at=now-timedelta(days=1), ends_at=now+timedelta(days=1), stripe_ref="owned")
    def plan():
        return resolve_effective_billing(app="synthetic", user=actor, now=now).plan
    assert plan() == "owned"
    held = TeamPackage.objects.create(owner=other, plan_key="seat", seats=1, starts_at=now-timedelta(days=1), ends_at=now+timedelta(days=2), stripe_ref="held")
    TeamSeat.objects.create(package=held, user=actor)
    assert plan() == "seat"
    Subscription.objects.create(user=actor, plan_key="paid", stripe_subscription_id="precedence", status="active", current_period_end=now+timedelta(days=1))
    assert plan() == "paid"


def test_effective_billing_keeps_entitlements_purchase_permission_and_metering(actor):
    from django_core_micha.billing.effective import require_purchase_permission, resolve_effective_billing
    from django_core_micha.billing.metering import TOKEN_PICO

    policy = resolve_effective_billing(app="synthetic", user=actor)
    assert (policy.plan, policy.features, policy.monthly_chf, policy.request_chf) == (
        "personal", frozenset({"chat"}), None, None)
    assert require_purchase_permission(app="synthetic", user=actor).purchase_allowed
    with pytest.raises(PermissionDenied):
        reserve(actor, "feature-denied", feature="paid")
    reserve(actor, "metered")
    settlement = settle_ai_reservation(actor, "metered", input_tokens=1, output_tokens=0)
    assert settlement.charged_pico == TOKEN_PICO
    assert token_balance(actor) == 3


def test_enrolled_app_without_feature_declaration_is_not_checked(actor, settings):
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic-credential"
    settings.DCM_BILLING_FEATURES = []
    CentralPurchase.objects.filter(user=actor).delete()
    assert managed_policy(actor, "chat", None, timezone.now()) is None


def test_plain_user_without_purchase_is_rejected_when_a_feature_is_declared(actor):
    CentralPurchase.objects.filter(user=actor).delete()
    with pytest.raises(PermissionDenied):
        managed_policy(actor, "chat", None, timezone.now())


@pytest.mark.parametrize("group", ["privileged", "operator"])
def test_unlimited_groups_pass_with_all_declared_features_without_purchase(actor, group):
    from django_core_micha.ai_policy.models import UserBillingGroup
    CentralPurchase.objects.filter(user=actor).delete()
    if group == "operator":
        make_operator(actor)
    else:
        UserBillingGroup.objects.create(user=actor, group="privileged")
    policy = managed_policy(actor, "paid", None, timezone.now())
    assert (policy.group, policy.features) == (group, frozenset({"chat", "paid"}))
