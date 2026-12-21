import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied

from django_core_micha.billing.metering import reserve_ai_cost, release_ai_reservation
from django_core_micha.billing.metering_settlement import settle_ai_reservation
from django_core_micha.billing.services import credit_purchase, token_balance

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {"chat"} if plan == "free" else {"chat", "paid"}
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"test": {"input": "10000", "output": "0", "currency": "CHF"}}
    user = get_user_model().objects.create_user(username="synthetic")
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


def test_paid_subscription_plan_resolves_features(actor):
    from datetime import timedelta
    from django.utils import timezone
    from django_core_micha.billing.effective import resolve_effective_billing
    from django_core_micha.billing.models import Subscription
    now = timezone.now()
    Subscription.objects.create(user=actor, plan_key="paid", stripe_subscription_id="synthetic-paid",
        status="active", current_period_end=now + timedelta(days=1))
    policy = resolve_effective_billing(app="synthetic", user=actor, paid_plan="free", now=now)
    assert policy.plan == "paid" and "paid" in policy.features and policy.monthly_chf is None


def test_team_metering_does_not_apply_personal_policy(actor, settings):
    from datetime import timedelta
    from django.utils import timezone
    from django_core_micha.billing.models import TeamPackage
    now = timezone.now()
    team = TeamPackage.objects.create(owner=actor, plan_key="team", seats=1,
        starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1), stripe_ref="synthetic-team")
    credit_purchase(team, 2, reference="team-purchase")
    assert reserve(team, "team-hold").internal_usage is False
    assert reserve(actor, "personal-hold").internal_usage is False
    settings.DCM_BILLING_PLAN_FEATURES = None
    assert reserve(actor, "legacy-hold").internal_usage is False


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
    from datetime import timedelta
    from django.utils import timezone
    from django_core_micha.billing.effective import resolve_effective_billing
    from django_core_micha.billing.models import Subscription, TeamPackage, TeamSeat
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
        "free", frozenset({"chat"}), None, None)
    assert require_purchase_permission(app="synthetic", user=actor).purchase_allowed
    with pytest.raises(PermissionDenied):
        reserve(actor, "feature-denied", feature="paid")
    reserve(actor, "metered")
    settlement = settle_ai_reservation(actor, "metered", input_tokens=1, output_tokens=0)
    assert settlement.charged_pico == TOKEN_PICO
    assert token_balance(actor) == 3
