"""Receipt reading passes ``ai_policy.ai_guard`` through the extraction service, once per call."""

import pytest
from django.test import override_settings

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.extraction import service
from django_core_micha.extraction.errors import REQUEST_FAILED, DocumentExtractionError, ExtractionDenied
from django_core_micha.receipts import reader
from django_core_micha.receipts.consent import grant
from django_core_micha.receipts.errors import ReceiptError
from django_core_micha.ai_policy.tests.ai_config_support import store_config

from .test_receipts import fake_result, image_bytes, payload, user

pytestmark = pytest.mark.django_db


@pytest.fixture
def guarded():
    store_config()
    with override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_SOURCES={"acct-1": {"credential_setting": "RECEIPT_KEY"}},
                           RECEIPT_KEY="receipt-secret", DCM_RECEIPTS_EFFORT="low"):
        account = user()
        grant(account)
        yield account


def test_a_successful_read_reserves_and_settles_one_reservation(guarded, monkeypatch):
    calls = []
    monkeypatch.setattr(service.openai_driver, "extract", lambda *a, **k: calls.append(k) or fake_result(payload()))
    assert reader.read_receipts(guarded, image_bytes())[0]["merchant"] == "Cafe"
    assert len(calls) == 1 and calls[0]["api_key"] == "receipt-secret" and calls[0]["model"] == "m-std"
    row = AIGuardReservation.objects.get()
    assert (row.purpose, row.model, row.status) == ("receipts", "m-std", "settled")
    assert row.reference.startswith("extraction:")


def test_a_denial_makes_no_provider_call_and_hides_internal_codes(guarded, monkeypatch):
    calls = []
    monkeypatch.setattr(service.openai_driver, "extract", lambda *a, **k: calls.append(k) or fake_result(payload()))
    store_config(served=False)
    with pytest.raises(ReceiptError) as error:
        reader.read_receipts(guarded, image_bytes())
    assert error.value.code == "provider_unavailable" and error.value.status == 503
    assert calls == [] and not AIGuardReservation.objects.exists()


@pytest.mark.parametrize("code,expected,status", [
    ("monthly_cap_reached", "monthly_cap_reached", 429),
    ("insufficient_tokens", "insufficient_tokens", 429),
    ("not_served", "provider_unavailable", 503),
    ("model_not_released", "provider_unavailable", 503),
    ("unpriced_route", "provider_unavailable", 503),
])
def test_only_the_cap_and_token_denials_reach_the_client_by_code(guarded, monkeypatch, code, expected, status):
    def deny(*args, **kwargs):
        raise ExtractionDenied(code)

    monkeypatch.setattr(reader, "extract_document", deny)
    with pytest.raises(ReceiptError) as error:
        reader.read_receipts(guarded, image_bytes())
    assert (error.value.code, error.value.status) == (expected, status)


def test_a_failure_before_the_provider_call_releases_the_reservation(guarded, monkeypatch):
    def refuse(*args, **kwargs):
        raise DocumentExtractionError(REQUEST_FAILED, "not sent", 500)

    monkeypatch.setattr(service.openai_driver, "extract", refuse)
    with pytest.raises(ReceiptError, match="provider_unavailable"):
        reader.read_receipts(guarded, image_bytes())
    assert AIGuardReservation.objects.get().status == "released"


def test_a_failure_after_the_provider_call_settles_with_estimated_usage(guarded, monkeypatch):
    def fail_after_sending(*args, **kwargs):
        raise DocumentExtractionError(REQUEST_FAILED, "no answer", 502, provider_request_started=True)

    monkeypatch.setattr(service.openai_driver, "extract", fail_after_sending)
    with pytest.raises(ReceiptError, match="provider_unavailable"):
        reader.read_receipts(guarded, image_bytes())
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is True
