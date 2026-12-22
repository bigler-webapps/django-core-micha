import json
from datetime import timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests.purchase_support import CATALOGUE, make_user, purchase, setup_central
from django_core_micha.billing.views import checkout
from django_core_micha.privacy.models import PrivacyChoice, PrivacyDecision, PrivacyReceipt
from django_core_micha.ai_policy.tests.ai_config_support import store_config


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("managed", [False, True])
def test_sale_lifecycle_preserves_privacy_and_masking(tmp_path, settings, monkeypatch, managed):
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

    fake = setup_central(monkeypatch, settings, tmp_path)
    if managed:
        store_config(app_id="sample", catalogue=list(CATALOGUE))  # the stored state of the managed app
    user = make_user()
    request = RequestFactory().post("/checkout", data=json.dumps({"product_id": "personal", "currency": "chf"}), content_type="application/json")
    request.user = user
    assert checkout(request).status_code == 200
    fake.purchases = [purchase(user)]
    assert sync_purchases()["applied"] == 1
    fake.purchases[0]["status"] = "refunded"
    assert sync_purchases()["applied"] == 1
    assert before == [list(model.objects.values()) for model in privacy_models]
    assert getattr(settings, "DCM_ASSISTANT_MASKING_CAPABILITY", None) == capability
