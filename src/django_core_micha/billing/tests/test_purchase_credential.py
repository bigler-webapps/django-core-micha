"""The payment client authenticates with the enrollment credential; the old settings are reported."""
import pytest
from django.test import override_settings

from django_core_micha.ai_policy.checks import removed_settings_check
from django_core_micha.billing.central_payments import CentralPaymentClient, CentralUnavailable
from django_core_micha.billing.tests.purchase_support import CREDENTIAL, setup_central

pytestmark = pytest.mark.django_db

CALLS = [
    (lambda client: client.create_checkout({"purchase_ref": "ref", "product_id": "personal", "account_ref": "1",
                                            "currency": "chf", "locale": "de", "return_context": "app"}),
     "POST", "/v1/checkouts"),
    (lambda client: client.list_purchases(), "GET", "/v1/purchases/"),
    (lambda client: client.cancel_purchase("p-1"), "POST", "/v1/purchases/p-1/cancel"),
    (lambda client: client.resume_purchase("p-1"), "POST", "/v1/purchases/p-1/resume"),
]


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    fake = setup_central(monkeypatch, settings, tmp_path)
    fake.replies[("POST", "/v1/purchases/p-1/cancel")] = (200, {})
    fake.replies[("POST", "/v1/purchases/p-1/resume")] = (200, {})
    return fake


@pytest.mark.parametrize("call,method,path", CALLS)
def test_every_call_sends_the_enrollment_credential_as_bearer(central, settings, call, method, path):
    settings.BCO_PAYMENTS_TOKEN = "stale-payments-token"
    call(CentralPaymentClient())
    assert central.paths == [(method, path)]
    assert central.calls[0][3]["Authorization"] == f"Bearer {CREDENTIAL}"


@pytest.mark.parametrize("call,method,path", CALLS)
def test_without_the_credential_the_client_is_unavailable(central, settings, call, method, path):
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = ""
    settings.BCO_PAYMENTS_TOKEN = "stale-payments-token"
    with pytest.raises(CentralUnavailable):
        call(CentralPaymentClient())
    assert central.calls == []


@pytest.mark.parametrize("name", ["BCO_PAYMENTS_TOKEN", "DCM_BILLING_PLAN_FEATURES"])
def test_removed_settings_check_names_a_setting_that_is_still_set(name):
    with override_settings(**{name: "still set"}):
        errors = removed_settings_check(None)
    assert [error.id for error in errors] == ["dcm_ai_policy.E001"]
    assert name in errors[0].msg and "DCM-BILL-28" in errors[0].msg
