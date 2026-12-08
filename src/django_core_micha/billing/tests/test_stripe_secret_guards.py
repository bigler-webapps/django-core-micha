import hashlib
import hmac
import json
import time
from unittest.mock import patch

import pytest
import yaml
from django.conf import settings
from django.core import checks
from django.test import RequestFactory, override_settings

from django_core_micha.billing.models import StripeEvent, Subscription, TeamPackage, TokenEntry
from django_core_micha.billing.views import webhook


@pytest.mark.django_db
@pytest.mark.parametrize("missing", [False, True], ids=["empty", "unset"])
def test_webhook_rejects_empty_key_signature_without_writes(missing):
    event = {"id": "evt_empty_key", "type": "checkout.session.completed", "data": {"object": {}}}
    payload = json.dumps(event, separators=(",", ":")).encode()
    timestamp = int(time.time())
    signature = hmac.new(b"", str(timestamp).encode() + b"." + payload, hashlib.sha256).hexdigest()
    request = RequestFactory().post("/webhook/", data=payload, content_type="application/json",
                                    HTTP_STRIPE_SIGNATURE=f"t={timestamp},v1={signature}")
    models = (StripeEvent, Subscription, TeamPackage, TokenEntry)
    before = [model.objects.count() for model in models]
    with override_settings(STRIPE_WEBHOOK_SECRET="", STRIPE_SECRET_KEY="sk_test"):
        if missing:
            del settings.STRIPE_WEBHOOK_SECRET
        with patch("django_core_micha.billing.stripe_service._stripe") as stripe:
            response = webhook(request)
        stripe.assert_not_called()
    assert response.status_code == 400
    assert response.content == b""
    assert [model.objects.count() for model in models] == before


@pytest.mark.django_db
def test_webhook_accepts_correctly_signed_event():
    event = {"id": "evt_signed_secret", "type": "unknown.event", "data": {"object": {}}}
    payload = json.dumps(event, separators=(",", ":")).encode()
    timestamp = int(time.time())
    signature = hmac.new(
        b"whsec_test", str(timestamp).encode() + b"." + payload, hashlib.sha256
    ).hexdigest()
    request = RequestFactory().post(
        "/webhook/", data=payload, content_type="application/json",
        HTTP_STRIPE_SIGNATURE=f"t={timestamp},v1={signature}",
    )
    with override_settings(STRIPE_WEBHOOK_SECRET="whsec_test", STRIPE_SECRET_KEY="sk_test_x"):
        response = webhook(request)
    assert response.status_code == 200
    assert StripeEvent.objects.filter(event_id=event["id"], status__in=["processed", "ignored"]).exists()


@pytest.mark.parametrize("environment", ["production", "staging", None, "local", "test"])
@pytest.mark.parametrize("setting,error_id", [
    ("STRIPE_WEBHOOK_SECRET", "dcm_billing.E003"),
    ("STRIPE_SECRET_KEY", "dcm_billing.E004"),
])
@pytest.mark.parametrize("missing", [False, True], ids=["empty", "unset"])
def test_stripe_secrets_system_checks(environment, setting, error_id, missing, tmp_path):
    config = tmp_path / "billing.yaml"
    config.write_text(yaml.safe_dump({"app": "test", "currency": "usd", "plans": [
        {"key": "p", "kind": "subscription", "name": "Plan", "amount_cents": 100,
         "interval": "month", "tax_code": "txcd_1", "available": True}], "token_rates": {}}), encoding="utf-8")
    values = {"ENV_TYPE": environment, "STRIPE_WEBHOOK_SECRET": "whsec_test", "STRIPE_SECRET_KEY": "sk_test",
              "DCM_BILLING_APP": "test", "DCM_BILLING_FILE": str(config)}
    values[setting] = ""
    with override_settings(**values):
        if environment is None:
            del settings.ENV_TYPE
        if missing:
            delattr(settings, setting)
        ids = {message.id for message in checks.run_checks()}
    assert (error_id in ids) == (environment not in {"local", "test"})


@pytest.mark.parametrize("environment", ["production", "staging", None, "local", "test"])
@pytest.mark.parametrize("missing", [False, True], ids=["empty", "unset"])
def test_unavailable_plans_do_not_require_stripe_secrets(environment, missing, tmp_path):
    config = tmp_path / "billing.yaml"
    config.write_text(yaml.safe_dump({"app": "test", "currency": "usd", "plans": [
        {"key": "p", "kind": "subscription", "name": "Plan", "amount_cents": 100,
         "interval": "month", "tax_code": "txcd_1", "available": False}], "token_rates": {}}), encoding="utf-8")
    with override_settings(ENV_TYPE=environment, STRIPE_WEBHOOK_SECRET="", STRIPE_SECRET_KEY="",
                           DCM_BILLING_APP="test", DCM_BILLING_FILE=str(config)):
        if environment is None:
            del settings.ENV_TYPE
        if missing:
            del settings.STRIPE_WEBHOOK_SECRET
            del settings.STRIPE_SECRET_KEY
        ids = {message.id for message in checks.run_checks()}
    assert "dcm_billing.E001" not in ids
    assert not {"dcm_billing.E003", "dcm_billing.E004"} & ids


@pytest.mark.parametrize("environment", ["production", "staging", None, "local", "test"])
def test_unloadable_config_requires_stripe_secrets_outside_local_and_test(environment, tmp_path):
    with override_settings(ENV_TYPE=environment, STRIPE_WEBHOOK_SECRET="", STRIPE_SECRET_KEY="",
                           DCM_BILLING_FILE=str(tmp_path / "missing.yaml")):
        if environment is None:
            del settings.ENV_TYPE
        ids = {message.id for message in checks.run_checks()}
    assert "dcm_billing.E001" in ids
    expected = set() if environment in {"local", "test"} else {"dcm_billing.E003", "dcm_billing.E004"}
    assert {"dcm_billing.E003", "dcm_billing.E004"} & ids == expected


@pytest.mark.parametrize("environment", ["production", "staging", None, "local", "test"])
def test_one_available_plan_among_unavailable_requires_stripe_secrets(environment, tmp_path):
    config = tmp_path / "billing.yaml"
    plan = {"kind": "subscription", "amount_cents": 100, "interval": "month", "tax_code": "txcd_1"}
    config.write_text(yaml.safe_dump({"app": "test", "currency": "usd", "plans": [
        {**plan, "key": "off", "name": "Off", "available": False},
        {**plan, "key": "on", "name": "On", "available": True}], "token_rates": {}}), encoding="utf-8")
    with override_settings(ENV_TYPE=environment, STRIPE_WEBHOOK_SECRET="", STRIPE_SECRET_KEY="",
                           DCM_BILLING_APP="test", DCM_BILLING_FILE=str(config)):
        if environment is None:
            del settings.ENV_TYPE
        ids = {message.id for message in checks.run_checks()}
    assert "dcm_billing.E001" not in ids
    expected = set() if environment in {"local", "test"} else {"dcm_billing.E003", "dcm_billing.E004"}
    assert {"dcm_billing.E003", "dcm_billing.E004"} & ids == expected


@pytest.mark.parametrize("environment", ["production", "staging", None, "local", "test"])
def test_configured_stripe_secrets_pass_system_checks(environment):
    with override_settings(
        ENV_TYPE=environment, STRIPE_WEBHOOK_SECRET="whsec_test", STRIPE_SECRET_KEY="sk_test_x"
    ):
        if environment is None:
            del settings.ENV_TYPE
        ids = {message.id for message in checks.run_checks()}
    assert not {"dcm_billing.E003", "dcm_billing.E004"} & ids
