"""Expiry of subscription, trial and package tokens and the order in which a debit takes them."""
from datetime import timedelta

import pytest
from django.utils import timezone

from django_core_micha.billing.models import TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import debit_tokens, expire_tokens, token_balance
from django_core_micha.billing.tests.purchase_support import make_user, purchase, setup_central, travel
from django_core_micha.billing.trial import activate_trial

pytestmark = pytest.mark.django_db


@pytest.fixture
def buyer(monkeypatch, settings, tmp_path):
    """A user holding 200 package tokens, 100 subscription tokens (30 days) and 50 trial tokens (7 days)."""
    central = setup_central(monkeypatch, settings, tmp_path)
    user = make_user()
    start = timezone.now()
    central.purchases = [purchase(user, "pack", kind="token_package", tokens=200),
                         purchase(user, "sub", start=start, end=start + timedelta(days=30))]
    sync_purchases()
    activate_trial(user)
    return user


def _remaining(user):
    entries = TokenEntry.objects.filter(account__user=user, kind__in=("grant", "purchase"))
    return {("package" if e.kind == "purchase" else "trial" if e.purpose == "trial" else "subscription"): e.remaining
            for e in entries}


@pytest.mark.parametrize("days,balance,expired,left", [
    (8, 300, 1, {"trial": 0, "subscription": 100, "package": 200}),
    (33, 200, 2, {"trial": 0, "subscription": 0, "package": 200}),  # two days after the period's end
])
def test_subscription_and_trial_tokens_are_gone_after_their_end(buyer, monkeypatch, days, balance, expired, left):
    assert token_balance(buyer) == 350
    travel(monkeypatch, timedelta(days=days))
    assert token_balance(buyer) == balance
    assert expire_tokens() == expired
    assert _remaining(buyer) == left
    assert token_balance(buyer) == balance
    assert expire_tokens() == 0


def test_debit_takes_the_earliest_expiring_tokens_first(buyer):
    debit_tokens(buyer, 70, purpose="use", reference="d-1")
    assert _remaining(buyer) == {"trial": 0, "subscription": 80, "package": 200}
    debit_tokens(buyer, 90, purpose="use", reference="d-2")
    assert _remaining(buyer) == {"trial": 0, "subscription": 0, "package": 190}
