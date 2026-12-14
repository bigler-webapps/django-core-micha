import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.db import transaction
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
from django_core_micha.assistant.models import AssistantConfig
from django_core_micha.billing import stripe_service
from django_core_micha.billing.installments import issue_due_installments
from django_core_micha.billing.models import AnnualInstallment, PublishedPriceIdentity, Refund, Subscription
from django_core_micha.billing.tests.test_annual_installments import annual, dt, paid
from django_core_micha.billing.tests.test_installment_refund_terms import contract_and_payment
from django_core_micha.billing.views import checkout
from django_core_micha.privacy.models import PrivacyChoice, PrivacyDecision, PrivacyReceipt


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("managed", [False, True])
def test_sale_lifecycle_preserves_privacy_and_masking(annual, settings, monkeypatch, managed):
    if managed:
        settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
        settings.DCM_AI_POLICY_APP_ID = "sample"
        settings.DCM_AI_POLICY_ENVIRONMENT = "test"
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "sample", "test", {
            "chat": WorkloadMasking(True, "standard", True),
            "completion": WorkloadMasking(True, "context", True),
        })
    else:
        settings.DCM_ASSISTANT_MASKING_CONTRACT = "legacy"
    AssistantConfig.objects.create(pk=1, disabled_entries=["synthetic"], default_entry="example")
    receipt = PrivacyReceipt.objects.create(receipt_id="synthetic", app="sample", site="test")
    PrivacyChoice.objects.create(receipt=receipt, purpose_id="assistant", purpose_revision=1,
        state="refused", expires_at=timezone.now() + timedelta(days=1))
    PrivacyDecision.objects.create(receipt=receipt, purpose_id="assistant", purpose_revision=1,
        kind="refused", seq=1, locale="en", notice_version="1", channel="settings", request_id="synthetic")
    privacy_models = (AssistantConfig, PrivacyReceipt, PrivacyChoice, PrivacyDecision)
    before = [list(model.objects.values()) for model in privacy_models]
    contract_setting = settings.DCM_ASSISTANT_MASKING_CONTRACT
    capability = getattr(settings, "DCM_ASSISTANT_MASKING_CAPABILITY", None)

    from django_core_micha.billing.tests.central_fakes import FakeCentral
    from django_core_micha.billing import central_payments
    settings.BCO_PAYMENTS_URL = "https://bco.example.test"
    settings.BCO_PAYMENTS_TOKEN = "synthetic-token"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    monkeypatch.setattr(central_payments, "_transport", FakeCentral())
    from django_core_micha.billing.models import CheckoutAttempt
    CheckoutAttempt.objects.filter(reference="checkout-annual").update(stripe_session_id="previous-provider")
    request = RequestFactory().post("/checkout", data=json.dumps({"plan_key": "personal", "term": "year", "currency": "chf", "offer_revision": 1}), content_type="application/json")
    request.user = annual[0]
    from django_core_micha.billing.effective import store_billing_snapshot
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: set()
    store_billing_snapshot(app="sample", scope_type="group", scope_key="user", revision=1,
        revoked=False, payload={"purchase_allowed": True})
    store_billing_snapshot(app="sample", scope_type="account", scope_key=str(request.user.pk), revision=1,
        revoked=False, payload={"group": "user"})
    assert checkout(request).status_code == 200
    paid(annual)
    from django_core_micha.billing.models import PaymentDelivery
    from django_core_micha.billing.payment_delivery import apply_delivery
    issue_due_installments(Subscription.objects.get(), dt(2024, 2, 29))
    assert AnnualInstallment.objects.count() == 2
    payload = dict(PaymentDelivery.objects.get(kind="payment_confirmed").payload)
    payload.update(delivery_id="privacy-refund", sequence=2, kind="refund_confirmed", refund_minor=12000,
                   refund_id="re_privacy", occurred_at=dt(2024, 3, 1).isoformat())
    assert apply_delivery(payload) == "applied"
    assert before == [list(model.objects.values()) for model in privacy_models]
    assert settings.DCM_ASSISTANT_MASKING_CONTRACT == contract_setting
    assert getattr(settings, "DCM_ASSISTANT_MASKING_CAPABILITY", None) == capability
