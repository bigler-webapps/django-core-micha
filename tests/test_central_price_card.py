import pytest
from django.contrib.auth import get_user_model

from django_core_micha.ai_prices import get_price_basis, get_price_row
from django_core_micha.billing.models import AICostRecord
from django_core_micha.billing.services import record_ai_call
from django_core_micha.ai_policy.tests.ai_config_support import PRICE, store_config

pytestmark = pytest.mark.django_db


def _user():
    return get_user_model().objects.create_user(username="price-card-user")


def test_price_row_comes_from_the_state_price_card():
    store_config()
    row = get_price_row("m-std")
    assert (row["input"], row["output"], row["currency"]) == (2, 10, "USD")
    basis = get_price_basis(row)
    assert basis["source"] == "central" and basis["card"]["usd_per_million_input"] == 2


def test_call_is_priced_from_the_card_and_replay_after_a_price_refresh_is_idempotent():
    user = _user()
    store_config()
    first = record_ai_call(user=user, provider="openai", model="m-std", input_tokens=1_000_000,
                           output_tokens=0, purpose="chat", reference="turn-1")
    assert first.cost_usd_micros == 2_000_000 and first.price_basis["source"] == "central"

    store_config(prices={"m-std": {**PRICE, "usd_per_million_input": 4}})
    replay = record_ai_call(user=user, provider="openai", model="m-std", input_tokens=1_000_000,
                            output_tokens=0, purpose="chat", reference="turn-1")
    assert replay is not None and replay.pk == first.pk
    assert AICostRecord.objects.filter(operation_reference="turn-1").count() == 1
    assert AICostRecord.objects.get(operation_reference="turn-1").cost_usd_micros == 2_000_000


def test_replay_with_different_usage_after_a_price_refresh_is_still_refused():
    user = _user()
    store_config()
    record_ai_call(user=user, provider="openai", model="m-std", input_tokens=1_000_000,
                   output_tokens=0, purpose="chat", reference="turn-2")
    store_config(prices={"m-std": {**PRICE, "usd_per_million_input": 4}})
    assert record_ai_call(user=user, provider="openai", model="m-std", input_tokens=2_000_000,
                          output_tokens=0, purpose="chat", reference="turn-2") is None
    assert AICostRecord.objects.get(operation_reference="turn-2").cost_usd_micros == 2_000_000
