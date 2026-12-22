"""The guard checks are identical when django_core_micha.billing is not installed.

Needs the settings of an app with only ai_policy installed:
pytest --ds=tests.settings_ai_policy_only tests/test_ai_guard_without_billing.py
"""

import pytest
from django.apps import apps
from rest_framework.test import APIClient

from django_core_micha.ai_policy.ai_guard import AIUsageDenied, release, reserve, settle, usage_state
from django_core_micha.ai_policy.checks import selling_requires_billing_check
from django_core_micha.ai_policy.tests.ai_config_support import SELLING, caps, store_config

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(apps.is_installed("django_core_micha.billing"),
                       reason="needs --ds=tests.settings_ai_policy_only (billing not installed)"),
]

CALL = {"max_input_tokens": 1000, "max_output_tokens": 1000}  # 12000 USD micros at the test price card


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user("member")


def denied(user, reference, model="m-std"):
    with pytest.raises(AIUsageDenied) as error:
        reserve(user, reference=reference, purpose="chat", model=model, **CALL)
    return error.value.code


def test_served_release_and_cap_are_enforced_without_billing(user):
    store_config(served=False)
    assert denied(user, "a") == "not_served"
    store_config(groups=caps(user=0.024))
    assert denied(user, "b", model="unreleased") == "model_not_released"
    reserve(user, reference="c", purpose="chat", model="m-std", **CALL)
    reserve(user, reference="d", purpose="chat", model="m-std", **CALL)
    assert denied(user, "e") == "monthly_cap_reached"
    settle("c", input_tokens=1000, output_tokens=1000)
    assert usage_state(user)["used_usd"] == 0.024
    release("d", reason="nothing reached the provider")
    assert usage_state(user)["used_usd"] == 0.012


def test_a_user_that_must_pay_tokens_is_denied_without_billing_and_the_check_fails(user):
    store_config(catalogue=SELLING)
    assert denied(user, "paid") == "insufficient_tokens"
    assert [error.id for error in selling_requires_billing_check(None)] == ["dcm_ai_policy.E002"]
    store_config(catalogue=[])
    assert selling_requires_billing_check(None) == []


def test_group_api_is_reachable_with_only_ai_policy_installed(django_user_model):
    admin = django_user_model.objects.create_superuser("admin", password="x")
    client = APIClient()
    client.force_authenticate(user=admin)
    response = client.get("/api/ai-policy/groups/")
    assert response.status_code == 200 and response.json() == {str(admin.pk): "operator"}
