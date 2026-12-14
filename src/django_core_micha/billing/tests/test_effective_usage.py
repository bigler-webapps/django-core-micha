import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied

from django_core_micha.billing.effective import store_billing_snapshot
from django_core_micha.billing.metering import reserve_ai_cost, release_ai_reservation
from django_core_micha.billing.metering_settlement import settle_ai_reservation, reverse_ai_settlement
from django_core_micha.billing.services import credit_purchase, token_balance

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {"chat"} if plan == "free" else {"chat", "paid"}
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"test": {"input": "10000", "output": "0", "currency": "CHF"}}
    user = get_user_model().objects.create_user(username="synthetic")
    store("group", "user", {"monthly_chf": 2, "monthly_tokens": 2, "request_chf": 1})
    store("account", str(user.pk), {"group": "user"})
    credit_purchase(user, 4, reference="purchase")
    return user


def store(scope, key, payload, revision=1, revoked=False):
    return store_billing_snapshot(app="synthetic", scope_type=scope, scope_key=key,
                                  revision=revision, revoked=revoked, payload=payload)


def reserve(user, reference, **kwargs):
    return reserve_ai_cost(user, reference=reference, purpose="chat", model="test",
                           max_input_tokens=1, max_output_tokens=1, **kwargs)


def test_feature_and_pending_limits_preserve_purchase(actor):
    with pytest.raises(PermissionDenied):
        reserve(actor, "denied", feature="paid")
    assert token_balance(actor) == 4
    reserve(actor, "one")
    reserve(actor, "two")
    with pytest.raises(PermissionDenied, match="monthly"):
        reserve(actor, "three")
    release_ai_reservation(actor, "two", reason="cancelled")
    settle_ai_reservation(actor, "one", input_tokens=1, output_tokens=0)
    reserve(actor, "three")
    assert token_balance(actor) == 4


def test_zero_cap_and_role_change_do_not_reset_usage(actor):
    reserve(actor, "one")
    store("group", "privileged", {"plan": "free", "monthly_tokens": 1, "monthly_chf": 1}, revision=1)
    store("account", str(actor.pk), {"group": "privileged"}, revision=2)
    with pytest.raises(PermissionDenied, match="monthly"):
        reserve(actor, "two")
    store("account", str(actor.pk), {"group": "user", "request_chf": 0}, revision=3)
    with pytest.raises(PermissionDenied, match="request"):
        reserve(actor, "three")


def test_operator_internal_usage_does_not_debit(actor, settings):
    settings.DCM_BILLING_OPERATOR_ATTESTATION = lambda app, user: user.pk == actor.pk
    store("group", "operator", {"plan": "free", "monthly_chf": 2, "request_chf": 1})
    hold = reserve(actor, "internal")
    assert hold.internal_usage
    result = settle_ai_reservation(actor, "internal", input_tokens=1, output_tokens=0)
    assert result.charged_pico == 0 and result.overrun_pico == 0
    assert token_balance(actor) == 4


def test_paid_database_plan_null_override_and_expiry(actor):
    from datetime import timedelta
    from django.utils import timezone
    from django_core_micha.billing.effective import resolve_effective_billing
    from django_core_micha.billing.models import Subscription
    now = timezone.now()
    Subscription.objects.create(user=actor, plan_key="paid", stripe_subscription_id="synthetic-paid",
        status="active", current_period_end=now + timedelta(days=1))
    store("account", str(actor.pk), {"group": "user", "monthly_chf": None}, revision=2)
    policy = resolve_effective_billing(app="synthetic", user=actor, paid_plan="free", now=now)
    assert policy.plan == "paid" and "paid" in policy.features and policy.monthly_chf == 2
    store("group", "privileged", {"plan": "free", "expires_at": now.isoformat()})
    store("account", str(actor.pk), {"group": "privileged", "monthly_chf": 0}, revision=3)
    policy = resolve_effective_billing(app="synthetic", user=actor, now=now)
    assert policy.group == "user" and policy.plan == "paid" and policy.monthly_chf == 2


def test_allowance_is_not_a_spending_cap(actor):
    store("group", "user", {"monthly_tokens": 0, "monthly_chf": 2, "request_chf": 1}, revision=2)
    reserve(actor, "purchased-after-allowance")
    assert token_balance(actor) == 4


def test_operator_requires_active_user_and_explicit_cost_limits(actor, settings):
    from django_core_micha.billing.effective import resolve_effective_billing
    settings.DCM_BILLING_OPERATOR_ATTESTATION = lambda app, user: True
    store("group", "operator", {"plan": "free", "monthly_chf": 2})
    assert resolve_effective_billing(app="synthetic", user=actor) is None
    store("group", "operator", {"plan": "free", "monthly_chf": 2, "request_chf": 1}, revision=2)
    actor.is_active = False
    assert resolve_effective_billing(app="synthetic", user=actor).group == "user"


def test_team_metering_does_not_apply_personal_policy(actor, settings):
    from datetime import timedelta
    from django.utils import timezone
    from django_core_micha.billing.models import TeamPackage
    now = timezone.now()
    team = TeamPackage.objects.create(owner=actor, plan_key="team", seats=1,
        starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1), stripe_ref="synthetic-team")
    credit_purchase(team, 2, reference="team-purchase")
    store("account", str(actor.pk), {"group": "user", "request_chf": 0}, revision=2)
    assert reserve(team, "team-hold").internal_usage is False
    with pytest.raises(PermissionDenied):
        reserve(actor, "personal-hold")
    settings.DCM_BILLING_PLAN_FEATURES = None
    assert reserve(actor, "legacy-hold").internal_usage is False


def test_allowance_holds_settlement_reversal_and_role_change(actor):
    from django_core_micha.billing.metering import TOKEN_PICO
    store("group", "user", {"monthly_tokens": 1, "monthly_chf": 10, "request_chf": 2}, revision=2)
    first = reserve(actor, "allowance-first")
    second = reserve(actor, "allowance-second")
    assert first.allowance_pico == TOKEN_PICO and second.allowance_pico == 0
    settled = settle_ai_reservation(actor, "allowance-first", input_tokens=1, output_tokens=0)
    assert settled.allowance_pico == TOKEN_PICO and settled.charged_pico == 0
    release_ai_reservation(actor, "allowance-second", reason="cancelled")
    store("group", "privileged", {"plan": "free", "monthly_tokens": 1, "monthly_chf": 10, "request_chf": 2})
    store("account", str(actor.pk), {"group": "privileged"}, revision=2)
    assert reserve(actor, "after-role").allowance_pico == 0
    release_ai_reservation(actor, "after-role", reason="cancelled")
    reverse_ai_settlement(actor, "allowance-first", reason="synthetic")
    assert reserve(actor, "after-reversal").allowance_pico == TOKEN_PICO
    assert token_balance(actor) == 4


def test_internal_hold_does_not_reserve_purchased_credit(actor, settings):
    from django_core_micha.billing.services import debit_tokens
    settings.DCM_BILLING_OPERATOR_ATTESTATION = lambda app, user: True
    store("group", "operator", {"plan": "free", "monthly_chf": 10, "request_chf": 2})
    reserve(actor, "internal-open")
    debit_tokens(actor, 4, purpose="synthetic", reference="ordinary")
    assert token_balance(actor) == 0


def test_retry_remains_idempotent_after_revocation(actor):
    hold = reserve(actor, "retry")
    store("account", str(actor.pk), {}, revision=2, revoked=True)
    store("group", "user", {}, revision=2, revoked=True)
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


def test_settled_monthly_limit_and_reversal(actor):
    store("group", "user", {"monthly_tokens": 0, "monthly_chf": 1, "request_chf": 1}, revision=2)
    reserve(actor, "spent")
    settle_ai_reservation(actor, "spent", input_tokens=1, output_tokens=0)
    with pytest.raises(PermissionDenied, match="monthly"):
        reserve(actor, "blocked")
    reverse_ai_settlement(actor, "spent", reason="synthetic")
    assert reserve(actor, "after-reversal").reference == "after-reversal"


def test_allowance_only_covers_reserved_part_and_reversal_restores_only_payment(actor):
    from django_core_micha.billing.metering import TOKEN_PICO
    store("group", "user", {"monthly_tokens": 1, "monthly_chf": 10, "request_chf": 3}, revision=2)
    hold = reserve_ai_cost(actor, reference="split", purpose="chat", model="test",
        max_input_tokens=2, max_output_tokens=1)
    assert hold.allowance_pico == TOKEN_PICO
    settlement = settle_ai_reservation(actor, "split", input_tokens=2, output_tokens=0)
    assert settlement.allowance_pico == TOKEN_PICO
    assert settlement.charged_pico == TOKEN_PICO and settlement.overrun_pico == 0
    assert token_balance(actor) == 3
    reverse_ai_settlement(actor, "split", reason="synthetic")
    assert token_balance(actor) == 4
    reverse_ai_settlement(actor, "split", reason="synthetic")
    assert token_balance(actor) == 4


@pytest.mark.parametrize("group_only", [False, True])
def test_group_only_setting_preserves_billing_entitlements_and_metering(actor, settings, group_only):
    from django_core_micha.billing.effective import require_purchase_permission, resolve_effective_billing
    from django_core_micha.billing.metering import TOKEN_PICO

    settings.DCM_AI_POLICY_GROUP_ONLY = group_only
    store("group", "user", {"monthly_tokens": 0, "monthly_chf": 1,
                             "request_chf": 1, "purchase_allowed": True}, revision=2)
    policy = resolve_effective_billing(app="synthetic", user=actor)
    assert (policy.plan, policy.features, policy.monthly_chf, policy.request_chf) == (
        "free", frozenset({"chat"}), 1, 1)
    assert require_purchase_permission(app="synthetic", user=actor).purchase_allowed
    with pytest.raises(PermissionDenied):
        reserve(actor, "feature-denied", feature="paid")
    reserve(actor, "metered")
    settlement = settle_ai_reservation(actor, "metered", input_tokens=1, output_tokens=0)
    assert settlement.charged_pico == TOKEN_PICO
    assert token_balance(actor) == 3
    with pytest.raises(PermissionDenied, match="monthly"):
        reserve(actor, "limit-denied")
    store("account", str(actor.pk), {}, revision=2, revoked=True)
    with pytest.raises(PermissionDenied):
        require_purchase_permission(app="synthetic", user=actor)
    store("group", "user", {}, revision=3, revoked=True)
    with pytest.raises(PermissionDenied):
        reserve(actor, "managed-denied")
