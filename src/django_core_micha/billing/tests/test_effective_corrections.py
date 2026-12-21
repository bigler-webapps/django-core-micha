from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from django_core_micha.billing.effective import resolve_effective_billing
from django_core_micha.billing.models import FreeAccess, Subscription

pytestmark = pytest.mark.django_db


def test_free_access_adds_features_to_paid_plan(settings):
    now = timezone.now()
    user = get_user_model().objects.create_user(username="synthetic-corrections")
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: {plan}
    Subscription.objects.create(user=user, plan_key="paid", stripe_subscription_id="synthetic-corrections",
                                status="active", current_period_end=now + timedelta(days=2))
    FreeAccess.objects.create(user=user, granted_by_label="synthetic", reason="synthetic", granted_at=now)
    result = resolve_effective_billing(app="synthetic", user=user, now=now + timedelta(microseconds=1))
    assert result.plan == "paid"
    assert result.features == {"paid", "free"}
    assert (result.monthly_tokens, result.monthly_chf, result.request_chf, result.warning) == (None,) * 4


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
    assert resolve_effective_billing(app="synthetic", user=user, now=now).features == {"paid"}
