import json
from datetime import timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
from django_core_micha.billing.installments import issue_due_installments
from django_core_micha.billing.models import AnnualInstallment, Subscription
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests.central_fakes import install, purchase, seed_entries, subscription_entry
from django_core_micha.billing.tests.test_annual_installments import annual, dt, paid
from django_core_micha.billing.views import checkout
from django_core_micha.privacy.models import PrivacyChoice, PrivacyDecision, PrivacyReceipt


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("managed", [False, True])
def test_sale_lifecycle_preserves_privacy_and_masking(annual, settings, monkeypatch, managed):
    if managed:
        settings.DCM_AI_POLICY_APP_ID = "sample"
        settings.DCM_AI_POLICY_ENVIRONMENT = "test"
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "sample", "test", {
            "chat": WorkloadMasking(True, "standard", True),
            "completion": WorkloadMasking(True, "standard", True),
        })
    receipt = PrivacyReceipt.objects.create(receipt_id="synthetic", app="sample", site="test")
    PrivacyChoice.objects.create(receipt=receipt, purpose_id="assistant", purpose_revision=1,
        state="refused", expires_at=timezone.now() + timedelta(days=1))
    PrivacyDecision.objects.create(receipt=receipt, purpose_id="assistant", purpose_revision=1,
        kind="refused", seq=1, locale="en", notice_version="1", channel="settings", request_id="synthetic")
    privacy_models = (PrivacyReceipt, PrivacyChoice, PrivacyDecision)
    before = [list(model.objects.values()) for model in privacy_models]
    capability = getattr(settings, "DCM_ASSISTANT_MASKING_CAPABILITY", None)

    fake = install(monkeypatch, settings)
    seed_entries(subscription_entry("personal"), app_id="sample")
    request = RequestFactory().post("/checkout", data=json.dumps({"product_id": "personal", "currency": "chf"}), content_type="application/json")
    request.user = annual[0]
    assert checkout(request).status_code == 200
    fake.purchases = [purchase(annual[0])]
    assert sync_purchases()["applied"] == 1
    paid(annual)
    issue_due_installments(Subscription.objects.get(), dt(2024, 2, 29))
    assert AnnualInstallment.objects.count() == 2
    fake.purchases[0]["status"] = "refunded"
    assert sync_purchases()["applied"] == 1
    assert before == [list(model.objects.values()) for model in privacy_models]
    assert getattr(settings, "DCM_ASSISTANT_MASKING_CAPABILITY", None) == capability
