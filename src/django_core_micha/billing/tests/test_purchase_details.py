"""``me/`` tells the price and refund of a purchase, also of one stored before its price, and the speech prices."""
from types import SimpleNamespace

import pytest
from django.test import Client

from django_core_micha.ai_policy import ai_guard
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import token_balance
from django_core_micha.billing.tests.purchase_support import (
    CATALOGUE, PREFIX, make_user, purchase, setup_central, use_billing_urls,
)
from django_core_micha.ai_policy.tests.ai_config_support import PRICE, store_config

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    use_billing_urls(settings)
    return setup_central(monkeypatch, settings, tmp_path)


def _me(user):
    client = Client()
    client.force_login(user)
    return client.get(PREFIX + "me/").json()


@pytest.mark.parametrize("fields", [
    {},
    {"currency": None, "amount_minor": None},
    {"currency": 756, "amount_minor": "1000"},
    {"currency": "francs", "amount_minor": -1},
    {"currency": "c\x00f", "amount_minor": True},
    {"currency": "", "amount_minor": 2**63},
], ids=["absent", "null", "wrong_types", "unusable_values", "nul_and_bool", "empty_and_too_big"])
def test_a_missing_or_unusable_price_is_null_and_the_purchase_still_applies(central, fields):
    user = make_user()
    central.purchases = [purchase(user, **fields)]
    counts = sync_purchases()
    assert (counts["applied"], counts["invalid"]) == (1, 0)
    row = _me(user)["purchases"][0]
    assert (row["currency"], row["amount_minor"], row["refunded_at"]) == (None, None, None)
    assert token_balance(user) == 100


@pytest.mark.parametrize("status", ["active", "refunded"])
def test_a_purchase_stored_without_a_price_receives_it_later(central, status):
    user = make_user()
    central.purchases = [purchase(user, status=status)]
    sync_purchases()
    before = _me(user)["purchases"][0]
    assert (before["refunded_at"] is None) == (status == "active")

    central.purchases = [dict(central.purchases[0], currency="chf", amount_minor=1000)]  # same update time
    sync_purchases()
    assert _me(user)["purchases"][0] == {**before, "currency": "chf", "amount_minor": 1000}
    assert token_balance(user) == (100 if status == "active" else 0)


def test_me_lists_the_speech_prices_apart_from_the_price_card(central):
    user = make_user()
    assert _me(user)["price_card_audio"] == {}

    audio = {"usd_per_audio_second": 0.001, "tokens_per_audio_second": 2}
    store_config(catalogue=list(CATALOGUE), prices={"m-std": dict(PRICE), "stt": dict(audio)})
    body = _me(user)
    assert body["price_card_audio"] == {"stt": audio}
    assert body["price_card"] == {"m-std": PRICE}


def test_the_speech_prices_carry_only_their_two_price_keys(monkeypatch):
    audio = {"usd_per_audio_second": 0.001, "tokens_per_audio_second": 2}
    # The configuration loader drops unknown keys itself, so the entry is handed to the card directly.
    config = SimpleNamespace(prices={"stt": {**audio, "internal_note": "x"}})
    monkeypatch.setattr(ai_guard, "current_config", lambda: config)
    assert ai_guard.audio_price_card() == {"stt": audio}
