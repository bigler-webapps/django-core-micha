import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied

from django_core_micha.billing.effective import require_purchase_permission, resolve_effective_billing
from django_core_micha.billing.tests.central_fakes import declare_features, seed_entries, subscription_entry

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def billing_settings(settings):
    settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_AI_PAID = True
    declare_features(settings, "chat")
    seed_entries(subscription_entry("personal", features=["chat"]))


def resolve(user):
    return resolve_effective_billing(app="synthetic", user=user)


def test_default_user_may_purchase_and_has_no_limits():
    user = get_user_model().objects.create_user(username="synthetic-default")
    result = resolve(user)
    assert (result.group, result.internal_usage, result.purchase_allowed) == ("user", False, True)
    assert (result.monthly_tokens, result.monthly_chf, result.request_chf, result.warning) == (None,) * 4
    assert (result.expires_at, result.reason) == (None, None)
    assert require_purchase_permission(app="synthetic", user=user).group == "user"


def test_superuser_is_operator_with_internal_usage_and_no_purchase():
    user = get_user_model().objects.create_user(username="synthetic-operator", is_superuser=True)
    result = resolve(user)
    assert (result.group, result.internal_usage, result.purchase_allowed) == ("operator", True, False)
    with pytest.raises(PermissionDenied):
        require_purchase_permission(app="synthetic", user=user)


def test_assigned_user_is_privileged():
    from django_core_micha.ai_policy.models import UserBillingGroup
    user = get_user_model().objects.create_user(username="synthetic-privileged")
    UserBillingGroup.objects.create(user=user, group="privileged")
    result = resolve(user)
    assert (result.group, result.internal_usage, result.purchase_allowed) == ("privileged", False, True)
