from datetime import timedelta

import pytest
from django.utils import timezone

from django_core_micha.billing import stripe_service
from django_core_micha.billing.models import TeamPackage
from django_core_micha.billing.services import (InsufficientTokens, credit_purchase, debit_tokens, token_balance)

pytestmark = pytest.mark.django_db


def test_purchase_spending_does_not_charge_or_transfer(monkeypatch, django_user_model):
    user = django_user_model.objects.create_user(username="buyer")
    other = django_user_model.objects.create_user(username="other")
    now = timezone.now()
    team = TeamPackage.objects.create(owner=user, plan_key="team", seats=1, starts_at=now,
                                      ends_at=now + timedelta(days=1), stripe_ref="team-test")
    monkeypatch.setattr(stripe_service, "_stripe", lambda: pytest.fail("unexpected Stripe call"))
    credit_purchase(user, 10, reference="purchase-test")
    for owner in (other, team):
        with pytest.raises(InsufficientTokens):
            debit_tokens(owner, 1, purpose="feature", reference="other-debit")
    debit_tokens(user, 7, purpose="feature", reference="free-feature")
    with pytest.raises(InsufficientTokens):
        debit_tokens(user, 4, purpose="feature", reference="exhausted")
    assert token_balance(user) == 3
