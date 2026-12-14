from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from django_core_micha.billing.effective import resolve_effective_billing, store_billing_snapshot
from django_core_micha.billing.metering import reserve_ai_cost
from django_core_micha.billing.metering_settlement import settle_ai_reservation
from django_core_micha.billing.models import FreeAccess, Subscription

pytestmark = pytest.mark.django_db


def store(scope, key, payload, revision=1):
    store_billing_snapshot(app="synthetic", scope_type=scope, scope_key=key,
                           revision=revision, revoked=False, payload=payload)


def test_privilege_adds_to_paid_and_free_access_until_expiry(settings):
    now = timezone.now()
    user = get_user_model().objects.create_user(username="synthetic-corrections")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {plan}
    Subscription.objects.create(user=user, plan_key="paid", stripe_subscription_id="synthetic-corrections",
                                status="active", current_period_end=now + timedelta(days=2))
    FreeAccess.objects.create(user=user, granted_by_label="synthetic", reason="synthetic", granted_at=now)
    store("group", "user", {"monthly_tokens": 8, "monthly_chf": 9, "request_chf": 4})
    store("group", "privileged", {"plan": "special", "monthly_tokens": 2, "monthly_chf": 3,
                                  "request_chf": 1, "caps": {"monthly_chf": 7}})
    store("account", str(user.pk), {"group": "privileged", "expires_at": (now + timedelta(seconds=1)).isoformat()})
    active = resolve_effective_billing(app="synthetic", user=user, now=now + timedelta(microseconds=1))
    assert active.features == {"paid", "special", "free"}
    assert (active.monthly_tokens, active.monthly_chf, active.request_chf) == (8, 7, 4)
    expired = resolve_effective_billing(app="synthetic", user=user, now=now + timedelta(seconds=1))
    assert expired.features == {"paid", "free"}
    assert (expired.plan, expired.monthly_tokens, expired.monthly_chf, expired.request_chf) == ("paid", 8, 9, 4)


def test_operator_and_personal_usage_are_independent(settings):
    user = get_user_model().objects.create_user(username="synthetic-usage")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {"chat"}
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"test": {"input": "10000", "output": "0", "currency": "CHF"}}
    operator = [False]
    settings.DCM_BILLING_OPERATOR_ATTESTATION = lambda app, actor: operator[0]
    store("group", "user", {"monthly_tokens": 1, "monthly_chf": 1, "request_chf": 1})
    store("group", "operator", {"plan": "free", "monthly_chf": 1, "request_chf": 1})
    store("account", str(user.pk), {"group": "user"})
    def use(ref):
        hold = reserve_ai_cost(user, reference=ref, purpose="chat", model="test", max_input_tokens=1, max_output_tokens=1)
        result = settle_ai_reservation(user, ref, input_tokens=1, output_tokens=0)
        return hold, result
    operator[0] = True
    use("operator-first")
    operator[0] = False
    hold, result = use("personal")
    assert hold.allowance_pico == result.allowance_pico == 10**10
    assert result.charged_pico == result.overrun_pico == 0
    with pytest.raises(PermissionDenied, match="monthly"):
        use("personal-exhausted")
    operator[0] = True
    with pytest.raises(PermissionDenied, match="monthly"):
        use("operator-exhausted")


@pytest.mark.parametrize("state", ["missing", "revoked", "expired"])
def test_paid_privilege_requires_active_user_rule(settings, state):
    now = timezone.now()
    user = get_user_model().objects.create_user(username="synthetic-base")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {plan}
    Subscription.objects.create(user=user, plan_key="paid", stripe_subscription_id="synthetic-base",
                                status="active", current_period_end=now + timedelta(days=1))
    store("group", "privileged", {"plan": "special", "monthly_tokens": 5})
    store("account", str(user.pk), {"group": "privileged"})
    if state == "revoked":
        store_billing_snapshot(app="synthetic", scope_type="group", scope_key="user",
                               revision=1, revoked=True, payload={})
    elif state == "expired":
        store("group", "user", {"expires_at": now.isoformat()})
    assert resolve_effective_billing(app="synthetic", user=user, now=now) is None


@pytest.mark.parametrize("caps, expected", [({}, (None, None)),
                                           ({"monthly_chf": 7, "request_chf": 3}, (7, 3))])
def test_unlimited_paid_cost_limits_survive_privilege(settings, caps, expected):
    now = timezone.now()
    user = get_user_model().objects.create_user(username="synthetic-unlimited")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {plan}
    Subscription.objects.create(user=user, plan_key="paid", stripe_subscription_id="synthetic-unlimited",
                                status="active", current_period_end=now + timedelta(days=1))
    store("group", "user", {"monthly_tokens": 5, "warning": 2})
    store("group", "privileged", {"plan": "special", "monthly_tokens": 9, "monthly_chf": 4,
                                  "request_chf": 2, "warning": 1, "caps": caps})
    store("account", str(user.pk), {"group": "privileged"})
    result = resolve_effective_billing(app="synthetic", user=user, now=now)
    assert (result.monthly_chf, result.request_chf) == expected
    assert (result.monthly_tokens, result.warning) == (9, 1)


def test_higher_privilege_limits_apply_without_raising_warning(settings):
    now = timezone.now()
    user = get_user_model().objects.create_user(username="synthetic-higher")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {plan}
    Subscription.objects.create(user=user, plan_key="paid", stripe_subscription_id="synthetic-higher",
                                status="active", current_period_end=now + timedelta(days=1))
    store("group", "user", {"monthly_tokens": 5, "monthly_chf": 4, "request_chf": 2, "warning": 9})
    store("group", "privileged", {"plan": "special", "monthly_tokens": 9, "monthly_chf": 8,
                                  "request_chf": 6, "warning": 3})
    store("account", str(user.pk), {"group": "privileged"})
    result = resolve_effective_billing(app="synthetic", user=user, now=now)
    assert (result.monthly_tokens, result.monthly_chf, result.request_chf, result.warning) == (9, 8, 6, 3)


@pytest.mark.parametrize("grant_state", ["revoked", "future"])
def test_inactive_free_grant_does_not_add_features(settings, grant_state):
    now = timezone.now()
    user = get_user_model().objects.create_user(username="synthetic-grant")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {plan}
    Subscription.objects.create(user=user, plan_key="paid", stripe_subscription_id="synthetic-grant",
                                status="active", current_period_end=now + timedelta(days=1))
    FreeAccess.objects.create(user=user, granted_by_label="synthetic", reason="synthetic",
                              granted_at=now + timedelta(days=1) if grant_state == "future" else now,
                              revoked_at=now if grant_state == "revoked" else None)
    store("group", "user", {})
    store("account", str(user.pk), {"group": "user"})
    assert resolve_effective_billing(app="synthetic", user=user, now=now).features == {"paid"}


@pytest.mark.parametrize("first_operator", [True, False])
def test_open_holds_remain_in_their_role_pool_after_switch(settings, first_operator):
    user = get_user_model().objects.create_user(username="synthetic-holds")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {"chat"}
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"test": {"input": "10000", "output": "0", "currency": "CHF"}}
    operator = [first_operator]
    settings.DCM_BILLING_OPERATOR_ATTESTATION = lambda app, actor: operator[0]
    store("group", "user", {"monthly_tokens": 1, "monthly_chf": 1, "request_chf": 1})
    store("group", "operator", {"plan": "free", "monthly_chf": 1, "request_chf": 1})
    store("account", str(user.pk), {"group": "user"})

    def reserve(ref):
        return reserve_ai_cost(user, reference=ref, purpose="chat", model="test",
                               max_input_tokens=1, max_output_tokens=1)

    first = reserve("first")
    operator[0] = not first_operator
    second = reserve("second")
    assert first.internal_usage == first_operator
    assert second.internal_usage != first_operator
    assert (second if not second.internal_usage else first).allowance_pico == 10**10
    with pytest.raises(PermissionDenied, match="monthly"):
        reserve("second-exhausted")
    operator[0] = first_operator
    with pytest.raises(PermissionDenied, match="monthly"):
        reserve("first-exhausted")
