"""``me/`` tells the price and refund of a purchase, also of one stored before its price, and the speech prices."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone

from django_core_micha.ai_policy import ai_guard
from django_core_micha.billing.models import CentralPurchase
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_end, token_balance
from django_core_micha.billing.tests.purchase_support import (
    CATALOGUE, PREFIX, make_user, purchase, setup_central, stored_team, use_billing_urls,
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


FAILED = "2026-12-01T10:00:00+00:00"


def test_me_gives_the_failed_renewal_and_the_end_of_access_in_every_entry(central):
    user = make_user()
    end = timezone.now() - timedelta(days=1)  # in the grace
    central.purchases = [purchase(user, end=end, renewal_failed_at=FAILED),
                         purchase(user, "p-2", kind="token_package", renewal_failed_at=FAILED)]
    sync_purchases()
    rows = {row["id"]: row for row in _me(user)["purchases"]}
    assert rows["p-1"]["renewal_failed_at"] == FAILED
    assert rows["p-1"]["access_until"] == access_end("active", end).isoformat()  # the grace is the existing rule
    assert rows["p-1"]["period_end"] == end.isoformat()
    assert (rows["p-2"]["renewal_failed_at"], rows["p-2"]["access_until"]) == (None, None)


@pytest.mark.parametrize("status,until", [("active", 32), ("cancel_scheduled", 30), ("pending", None),
                                          ("ended", None), ("refunded", None)])
def test_access_until_follows_the_existing_rule_and_is_null_when_nothing_runs(central, status, until):
    user = make_user()
    start = timezone.now()
    central.purchases = [purchase(user, status=status, start=start, end=start + timedelta(days=30),
                                  renewal_failed_at=FAILED)]
    sync_purchases()
    row = _me(user)["purchases"][0]
    assert row["access_until"] == (None if until is None else (start + timedelta(days=until)).isoformat())
    assert row["renewal_failed_at"] == (FAILED if status in ("active", "cancel_scheduled") else None)


@pytest.mark.parametrize("value", [None, "", "yesterday", "2026-13-45T00:00:00+00:00", "2026-12-01T10:00:00",
                                   "9999-12-31T23:59:59-12:00", 5, {"at": 1}],
                         ids=["null", "empty", "text", "impossible", "naive", "out-of-range", "number", "object"])
def test_a_missing_or_unusable_failed_renewal_is_null_and_the_state_still_applies(central, value):
    user = make_user()
    central.purchases = [purchase(user, renewal_failed_at=value)]
    counts = sync_purchases()
    assert (counts["applied"], counts["invalid"]) == (1, 0)
    assert _me(user)["purchases"][0]["renewal_failed_at"] is None
    assert token_balance(user) == 100


def test_an_older_central_service_without_the_field_keeps_working(central):
    user = make_user()
    item = purchase(user)
    assert "renewal_failed_at" not in item
    central.purchases = [item]
    assert sync_purchases()["applied"] == 1
    assert _me(user)["purchases"][0]["renewal_failed_at"] is None


def test_the_failed_renewal_is_cleared_when_the_service_reports_null(central):
    user = make_user()
    central.purchases = [purchase(user, renewal_failed_at=FAILED)]
    sync_purchases()
    assert _me(user)["purchases"][0]["renewal_failed_at"] == FAILED
    central.purchases = [dict(central.purchases[0], renewal_failed_at=None)]  # same update time
    sync_purchases()
    assert _me(user)["purchases"][0]["renewal_failed_at"] is None


def test_a_refund_and_an_end_take_the_failed_renewal_away(central):
    user = make_user()
    central.purchases = [purchase(user, renewal_failed_at=FAILED), purchase(user, "p-2", renewal_failed_at=FAILED)]
    sync_purchases()
    central.purchases = [dict(central.purchases[0], status="refunded", renewal_failed_at=FAILED),
                         dict(central.purchases[1], status="ended", renewal_failed_at=FAILED)]
    sync_purchases()
    assert [row.renewal_failed_at for row in CentralPurchase.objects.all()] == [None, None]
    assert {row["access_until"] for row in _me(user)["purchases"]} == {None}


def test_a_team_member_learns_nothing_of_the_payment_of_the_payer(central):
    payer, member = make_user("payer"), make_user("member")
    stored_team(payer, member)
    CentralPurchase.objects.update(renewal_failed_at=timezone.now())
    assert _me(member)["purchases"] == []
    assert _me(payer)["purchases"][0]["renewal_failed_at"] is not None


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
