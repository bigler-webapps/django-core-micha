from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from django_core_micha.billing.models import BillingTeam, CentralPurchase
from django_core_micha.billing.services import (InsufficientTokens, credit_purchase, debit_tokens, token_balance)

pytestmark = pytest.mark.django_db


def test_purchase_spending_does_not_charge_or_transfer(django_user_model):
    user = django_user_model.objects.create_user(username="buyer")
    other = django_user_model.objects.create_user(username="other")
    now = timezone.now()
    purchase = CentralPurchase.objects.create(user=user, app="sample", purchase_id="team-test", product_id="team",
        kind="team_monthly", status="active", period_start=now, period_end=now + timedelta(days=1))
    team = BillingTeam.objects.create(payer=user, purchase=purchase)
    credit_purchase(user, 10, reference="purchase-test")
    with patch("django_core_micha.billing.central_payments._transport", side_effect=AssertionError("payment service called")):
        for owner in (other, team):
            with pytest.raises(InsufficientTokens):
                debit_tokens(owner, 1, purpose="feature", reference="other-debit")
        debit_tokens(user, 7, purpose="feature", reference="free-feature")
        with pytest.raises(InsufficientTokens):
            debit_tokens(user, 4, purpose="feature", reference="exhausted")
    assert token_balance(user) == 3
