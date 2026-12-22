from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from django_core_micha.billing.effective import resolve_effective_billing
from django_core_micha.billing.models import CentralPurchase, FreeAccess
from django_core_micha.billing.tests.central_fakes import declare_features, seed_entries, subscription_entry

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("grant_state", ["open", "revoked", "future"])
def test_free_access_does_not_change_purchased_features(settings, grant_state):
    now = timezone.now()
    user = get_user_model().objects.create_user(username="synthetic-grant")
    settings.DCM_BILLING_APP = "synthetic"
    declare_features(settings, "paid", "free")
    seed_entries(subscription_entry("paid", features=["paid"]))
    CentralPurchase.objects.create(user=user, app="synthetic", purchase_id="synthetic-grant", product_id="paid",
        kind="personal_monthly", status="active", period_start=now - timedelta(days=1),
        period_end=now + timedelta(days=1))
    FreeAccess.objects.create(user=user, granted_by_label="synthetic", reason="synthetic",
                              granted_at=now + timedelta(days=1) if grant_state == "future" else now,
                              revoked_at=now if grant_state == "revoked" else None)
    result = resolve_effective_billing(app="synthetic", user=user, now=now + timedelta(microseconds=1))
    assert result.plan == "paid"
    assert result.features == {"paid"}
    assert (result.monthly_tokens, result.monthly_chf, result.request_chf, result.warning) == (None,) * 4
