"""The receipt reader, through the real extraction service and Anthropic driver, sends Claude a valid request."""
import json
import sys
from types import SimpleNamespace

import pytest
from django.test import override_settings

from django_core_micha.ai_policy.tests.ai_config_support import PRICE, store_config
from django_core_micha.receipts import reader
from django_core_micha.receipts.consent import grant

from .test_receipts import image_bytes, payload, user

pytestmark = pytest.mark.django_db

CLAUDE_MODEL = {"id": "claude-m", "family": "claude", "tier": "standard", "efforts": ["low", "high"], "default_effort": "low"}


class _Endpoint:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class _Files:
    def __init__(self):
        self.uploads = []
        self.deleted = []

    def upload(self, **kwargs):
        self.uploads.append(kwargs)
        return SimpleNamespace(id="file-1")

    def delete(self, file_id):
        self.deleted.append(file_id)


@pytest.fixture
def client(monkeypatch):
    response = SimpleNamespace(
        content=[SimpleNamespace(type="text", text=json.dumps(payload()))],
        stop_reason="end_turn",
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )
    fake = SimpleNamespace(
        messages=_Endpoint(response),
        beta=SimpleNamespace(messages=_Endpoint(response), files=_Files()),
    )
    # The real driver builds its client from the SDK; hand it the fake instead of replacing any function.
    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=lambda api_key: fake))
    return fake


@pytest.fixture
def account(client):
    store_config(models=[CLAUDE_MODEL], default_model="claude-m", providers={"claude": "claude-acct"},
                 prices={"claude-m": dict(PRICE)})
    with override_settings(
        DCM_AI_POLICY_ENABLED=True,
        DCM_AI_POLICY_SOURCES={"claude-acct": {"credential_setting": "CLAUDE_RECEIPT_KEY"}},
        CLAUDE_RECEIPT_KEY="claude-receipt-secret",
        DCM_RECEIPTS_PROVIDER="anthropic",
        DCM_RECEIPTS_EFFORT="low",
    ):
        person = user()
        grant(person)
        yield person


def test_an_image_reading_sends_no_thinking_and_the_default_token_limit(account, client):
    assert reader.read_receipts(account, image_bytes())[0]["merchant"] == "Cafe"
    call = client.messages.calls[0]
    assert "thinking" not in call
    assert call["max_tokens"] == 8000
    assert call["model"] == "claude-m"
    assert call["output_config"]["effort"] == "low"
    assert client.beta.messages.calls == []


def test_a_pdf_upload_reading_sends_no_thinking_and_the_default_token_limit(account, client):
    assert reader.read_receipts(account, b"%PDFlooks like a pdf")[0]["merchant"] == "Cafe"
    call = client.beta.messages.calls[0]
    assert "thinking" not in call
    assert call["max_tokens"] == 8000
    assert call["betas"] == ["files-api-2025-04-14"]
    assert client.messages.calls == []
    assert client.beta.files.deleted == ["file-1"]


@pytest.mark.parametrize("content", [image_bytes(), b"%PDFlooks like a pdf"])
def test_an_app_value_for_the_token_limit_is_kept(account, client, content):
    with override_settings(DCM_RECEIPTS_MAX_OUTPUT_TOKENS=1234):
        reader.read_receipts(account, content)
    used, unused = (client.messages, client.beta.messages) if content == image_bytes() else (client.beta.messages, client.messages)
    assert len(used.calls) == 1 and unused.calls == []  # no double dispatch
    call = used.calls[0]
    assert call["max_tokens"] == 1234
    assert "thinking" not in call
