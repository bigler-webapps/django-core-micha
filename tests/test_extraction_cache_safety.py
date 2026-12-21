"""Cache pricing and provider passthrough boundaries for extraction."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from django.test import override_settings

from django_core_micha.ai_prices import price_usage
from django_core_micha.extraction.cost_guard import _reservation_estimate, estimate_cost_cents
from django_core_micha.extraction.drivers import anthropic_driver, openai_driver
from django_core_micha.extraction.drivers._common import usage_from_response
from django_core_micha.extraction.errors import DocumentExtractionError
from tests.test_extraction import _anthropic_client, _openai_client, _request


@pytest.mark.parametrize("provider,body", [
    ("openai", {"prompt_cache_retention": "24h", "input": [], "text": {}}),
    ("anthropic", {"cache_control": {"type": "ephemeral", "ttl": "1h"}, "messages": [], "output_config": {}}),
])
@pytest.mark.parametrize("upload", [False, True])
def test_extra_body_cannot_bypass_prefix_boundaries(provider, body, upload):
    client = _openai_client() if provider == "openai" else _anthropic_client()
    driver = openai_driver if provider == "openai" else anthropic_driver
    request = replace(_request(upload_mime="application/pdf" if upload else None), cacheable_prefix="authorized")
    with pytest.raises(DocumentExtractionError) as error:
        driver.extract(request, api_key="key", model="model", client=client, extra_body=body)
    assert error.value.status_code == 400
    endpoint = client.responses if provider == "openai" else client.beta.messages if upload else client.messages
    assert endpoint.calls == []
    files = client.files if provider == "openai" else client.beta.files
    assert not files.create_calls and not files.upload_calls
    driver.extract(replace(request, cacheable_prefix=None), api_key="key", model="model", client=client,
                   extra_body=body)
    assert endpoint.calls[0]["extra_body"] == body


@pytest.mark.django_db  # the price lookup reads the stored app-config state first; none stored falls back
@pytest.mark.parametrize("usage,expected", [
    ({"input_tokens": 1000, "output_tokens": 200, "input_tokens_details": {"cached_tokens": 800}}, 3840),
    ({"input_tokens": 200, "output_tokens": 200, "cache_read_input_tokens": 800}, 3840),
    ({"input_tokens": 200, "output_tokens": 200, "cache_creation_input_tokens": 800}, 6600),
])
def test_billing_prices_normalized_provider_usage_without_double_counting(usage, expected):
    normalized = usage_from_response(SimpleNamespace(usage=usage))
    assert price_usage("claude-sonnet-5", input_tokens=normalized.input_tokens,
                       output_tokens=normalized.output_tokens, cache_read_tokens=normalized.cache_read_tokens,
                       cache_write_tokens=normalized.cache_write_tokens, provider_cache_rates=True) == expected


@pytest.mark.django_db
@override_settings(AI_MODEL_PRICES_USD_PER_MILLION={}, AI_MODEL_COST_TABLE_CENTS_PER_1K={
    "custom": {"input": 2, "output": 3, "cache_read": 0.5, "cache_write": 4}})
def test_billing_fallback_preserves_configured_cache_rates_and_prices_unknown_write():
    assert price_usage("custom", input_tokens=10, output_tokens=20, cache_read_tokens=30, cache_write_tokens=40, provider_cache_rates=True) == 2550
    assert price_usage("unknown", input_tokens=0, output_tokens=0, cache_write_tokens=1000) == 15000


@override_settings(AI_MODEL_COST_TABLE_CENTS_PER_1K={})
def test_long_system_and_unknown_write_price_are_estimated_pessimistically():
    request = replace(_request(), system_prompt="s" * 12000, cacheable_prefix="prefix")
    assert _reservation_estimate(request, "unknown") > 10


@pytest.mark.django_db
@override_settings(AI_MODEL_PRICES_USD_PER_MILLION={"custom": {"input": 2, "output": 3}},
                   AI_MODEL_COST_TABLE_CENTS_PER_1K={"custom": {"input": 2, "output": 3}})
def test_missing_write_rate_uses_input_rate_for_actual_usage():
    assert price_usage("custom", input_tokens=10, output_tokens=10,
                       cache_read_tokens=10, cache_write_tokens=10) == 90
    assert estimate_cost_cents(model="custom", input_tokens=0, output_tokens=0,
                               cache_write_tokens=1000) == 2


@pytest.mark.parametrize("mode", ["image", "upload"])
def test_anthropic_modality_content_has_no_cache_directive(mode):
    client = _anthropic_client()
    request = replace(_request(image=mode == "image", upload_mime="application/pdf" if mode == "upload" else None),
                      cacheable_prefix="authorized")
    anthropic_driver.extract(request, api_key="key", model="model", client=client)
    endpoint = client.beta.messages if mode == "upload" else client.messages
    assert all("cache_control" not in block for block in endpoint.calls[0]["messages"][0]["content"])


@pytest.mark.django_db
@override_settings(AI_MODEL_PRICES_USD_PER_MILLION={}, AI_MODEL_COST_TABLE_CENTS_PER_1K={
    "custom": {"input": 2, "output": 3, "cache_read": 0.5, "cache_write": 3}})
def test_shared_price_usage_keeps_legacy_fallback_rates():
    assert price_usage("custom", input_tokens=100, output_tokens=100,
                       cache_read_tokens=8000) == 165000
    assert price_usage("custom", input_tokens=100, output_tokens=100,
                       cache_read_tokens=8000, provider_cache_rates=True) == 45000

