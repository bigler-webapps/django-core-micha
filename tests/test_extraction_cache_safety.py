"""Cache pricing and provider passthrough boundaries for extraction."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.test import override_settings

from django_core_micha.ai_prices import price_usage
from django_core_micha.extraction.cost_guard import (
    AICostLimitExceeded, _reservation_estimate, current_user_spend_cents,
    estimate_cost_cents,
)
from django_core_micha.extraction.drivers._common import usage_from_response
from django_core_micha.extraction.errors import DocumentExtractionError
from django_core_micha.extraction.service import extract_document
from tests.test_extraction import _anthropic_client, _openai_client, _request


@pytest.mark.parametrize("provider,body", [
    ("openai", {"prompt_cache_retention": "24h", "input": [], "text": {}}),
    ("anthropic", {"cache_control": {"type": "ephemeral", "ttl": "1h"}, "messages": [], "output_config": {}}),
])
@pytest.mark.parametrize("upload", [False, True])
def test_extra_body_cannot_bypass_prefix_boundaries(provider, body, upload):
    client = _openai_client() if provider == "openai" else _anthropic_client()
    request = replace(_request(upload_mime="application/pdf" if upload else None), cacheable_prefix="authorized")
    with pytest.raises(DocumentExtractionError) as error:
        extract_document(request, provider=provider, api_key="key", model="model", user_id=None,
                         client=client, extra_body=body)
    assert error.value.status_code == 400
    endpoint = client.responses if provider == "openai" else client.beta.messages if upload else client.messages
    assert endpoint.calls == []
    files = client.files if provider == "openai" else client.beta.files
    assert not files.create_calls and not files.upload_calls
    extract_document(replace(request, cacheable_prefix=None), provider=provider, api_key="key", model="model",
                     user_id=None, client=client, extra_body=body)
    assert endpoint.calls[0]["extra_body"] == body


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


@override_settings(AI_MODEL_PRICES_USD_PER_MILLION={}, AI_MODEL_COST_TABLE_CENTS_PER_1K={
    "custom": {"input": 2, "output": 3, "cache_read": 0.5, "cache_write": 4}})
def test_billing_fallback_preserves_configured_cache_rates_and_prices_unknown_write():
    assert price_usage("custom", input_tokens=10, output_tokens=20, cache_read_tokens=30, cache_write_tokens=40, provider_cache_rates=True) == 2550
    assert price_usage("unknown", input_tokens=0, output_tokens=0, cache_write_tokens=1000) == 15000


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@override_settings(AI_COST_LIMIT_ENABLED=True, AI_DAILY_COST_LIMIT_CENTS=10,
                   AI_MODEL_COST_TABLE_CENTS_PER_1K={})
def test_long_system_and_unknown_write_price_are_reserved_before_provider(provider):
    cache.clear()
    request = replace(_request(), system_prompt="s" * 12000, cacheable_prefix="prefix")
    assert _reservation_estimate(request, "unknown") > 10
    client = _openai_client() if provider == "openai" else _anthropic_client()
    with pytest.raises(AICostLimitExceeded):
        extract_document(request, provider=provider, api_key="key", model="unknown", user_id=717, client=client)
    assert (client.responses if provider == "openai" else client.messages).calls == []
    cache.clear()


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
    extract_document(request, provider="anthropic", api_key="key", model="model", user_id=None, client=client)
    endpoint = client.beta.messages if mode == "upload" else client.messages
    assert all("cache_control" not in block for block in endpoint.calls[0]["messages"][0]["content"])


@pytest.mark.django_db
@pytest.mark.parametrize("usage,expected_cost,expected_cents", [
    ({"input_tokens": 200, "output_tokens": 200, "cache_read_input_tokens": 800}, 3840, 1),
    ({"input_tokens": 200, "output_tokens": 200, "cache_creation_input_tokens": 800}, 6600, 1),
    # Large cache volumes: the cache-specific rates (0.03 / 0.375 cents per 1K) differ from the
    # default input-rate fallback (0.3), so a missing provider_cache_rates changes the cents.
    ({"input_tokens": 200, "output_tokens": 200, "cache_read_input_tokens": 100000}, 33600, 4),
    ({"input_tokens": 200, "output_tokens": 200, "cache_creation_input_tokens": 100000}, 378600, 38),
    (None, None, 0),
])
@override_settings(AI_COST_LIMIT_ENABLED=True, AI_DAILY_COST_LIMIT_CENTS=100,
                   DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="test-app",
                   DCM_AI_POLICY_ENVIRONMENT="test")
def test_prefix_provider_usage_reaches_billing_and_budget_settlement(usage, expected_cost, expected_cents):
    from django_core_micha.ai_policy.policy import apply_policy
    from django_core_micha.billing.models import AICostRecord
    from django_core_micha.extraction.cost_guard import _reservation_buckets, _reservation_key, _today_key
    import time

    apply_policy({"app_id": "test-app", "environment": "test", "revision": 1,
                  "allowed": {"test-source": ["claude-sonnet-5"]},
                  "standard": {"source_id": "test-source", "model_id": "claude-sonnet-5"}})
    cache.clear()
    client = _anthropic_client()
    client.messages.response.usage = usage
    result = extract_document(replace(_request(), cacheable_prefix="authorized"), provider="anthropic",
                              api_key="key", model="claude-sonnet-5", user_id=717, client=client,
                              reference="prefix-billing")
    record = AICostRecord.objects.get(reference="prefix-billing")
    assert record.cost_usd_micros == expected_cost
    assert record.usage_status == ("reported" if usage is not None else "unresolved")
    assert result.usage.reported is (usage is not None)
    assert current_user_spend_cents(717) == expected_cents
    reserved = sum(cache.get(_reservation_key(717, _today_key(), bucket), 0)
                   for bucket in _reservation_buckets(time.time(), 30 * 60))
    assert (reserved > 0) is (usage is None)
    assert len(client.messages.calls) == 1
    cache.clear()


@pytest.mark.django_db
@pytest.mark.parametrize("prefix", [None, "authorized"])
@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("cache_field,expected_opt_in", [
    ("cache_read_input_tokens", 45000),
    ("cache_creation_input_tokens", 245000),
])
@override_settings(AI_COST_LIMIT_ENABLED=True, AI_DAILY_COST_LIMIT_CENTS=1000,
                   AI_MODEL_PRICES_USD_PER_MILLION={},
                   AI_MODEL_COST_TABLE_CENTS_PER_1K={
                       "custom": {"input": 2, "output": 3, "cache_read": 0.5, "cache_write": 3}})
def test_prefix_pricing_and_legacy_pricing_on_success_and_error(prefix, failed, cache_field, expected_opt_in):
    from django_core_micha.billing.models import AICostRecord

    cache.clear()
    client = _anthropic_client()
    client.messages.response.usage = {"input_tokens": 100, "output_tokens": 100, cache_field: 8000}
    if failed:
        client.messages.response.stop_reason = "max_tokens"
    kwargs = dict(provider="anthropic", api_key="key", model="custom", user_id=717,
                  client=client, reference="cache-path")
    request = replace(_request(), cacheable_prefix=prefix)
    if failed:
        with pytest.raises(DocumentExtractionError):
            extract_document(request, **kwargs)
    else:
        extract_document(request, **kwargs)
    record = AICostRecord.objects.get(reference="cache-path")
    assert record.cost_usd_micros == (expected_opt_in if prefix else 165000)
    assert current_user_spend_cents(717) == (
        (5 if cache_field == "cache_read_input_tokens" else 25) if prefix
        else (5 if cache_field == "cache_read_input_tokens" else 25))
    cache.clear()


@override_settings(AI_MODEL_PRICES_USD_PER_MILLION={}, AI_MODEL_COST_TABLE_CENTS_PER_1K={
    "custom": {"input": 2, "output": 3, "cache_read": 0.5, "cache_write": 3}})
def test_shared_price_usage_keeps_legacy_fallback_rates():
    assert price_usage("custom", input_tokens=100, output_tokens=100,
                       cache_read_tokens=8000) == 165000
    assert price_usage("custom", input_tokens=100, output_tokens=100,
                       cache_read_tokens=8000, provider_cache_rates=True) == 45000

