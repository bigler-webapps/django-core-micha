import pytest
from asgiref.sync import async_to_sync

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, turns
from django_core_micha.assistant.disclosure import ProtectedCategory, ProtectedPayload
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.masking import MaskingDetector
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit
from django_core_micha.assistant.tests.test_protected_provider_disclosure import CapturingProvider, protected_setup

pytestmark = pytest.mark.django_db
MESSAGE = "synthetic-private-message"
STATIC = "Static instructions person@example.org"


@pytest.mark.parametrize("protected,fail_second", [(True, False), (False, False), (True, True)])
def test_input_masking_context_static_paths(chat_setup, monkeypatch, protected, fail_second):
    user, chat = chat_setup
    input_category = ProtectedCategory("input")
    context_category = ProtectedCategory("context", {("nested", "rows", "*", "text"): "static_text"})

    def profile(category):
        config = context_category if category == "context" else input_category
        return config, MaskingProfile(config.profile, 1, 1, {"email": False}, category != "context")

    monkeypatch.setattr(disclosure, "_profile", profile)
    calls = []

    async def detect(self, text, types):
        calls.append(text)
        if fail_second and "plain-prefix" in text:
            raise ValueError("detector failed")
        spans = []
        start = 0
        while (index := text.find(MESSAGE, start)) != -1:
            spans.append({"start": index, "end": index + len(MESSAGE), "type": "email"})
            start = index + len(MESSAGE)
        return {"schema": 1, "spans": spans}

    monkeypatch.setattr(MaskingDetector, "detect", detect)
    payload = {"nested": {"rows": [{"text": STATIC}, {"text": STATIC + " second"}]},
               "data": "field-prefix " + MESSAGE}
    context = {"plain": "plain-prefix " + MESSAGE + " " + STATIC,
               "payload": ProtectedPayload("context", "context-release", "v1", payload)} if protected else "plain-prefix " + MESSAGE
    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: context)
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))

    if fail_second:
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            async_to_sync(turns.run_turn)(chat, user, MESSAGE, emit)
        assert not client.requests
        assert any("plain-prefix" in call for call in calls)
        return

    async_to_sync(turns.run_turn)(chat, user, MESSAGE, emit)
    request = str(client.requests)
    assert MESSAGE not in request
    assert "plain-prefix [MASKED]" in request
    if protected:
        assert STATIC in request and STATIC + " second" in request
        assert "field-prefix [MASKED]" in request
        # No fragment of the declared static text reaches the detector; the same text in a plain part does.
        assert not any("second" in call for call in calls)
        static_calls = [call for call in calls if "Static instructions" in call]
        assert static_calls and all("plain-prefix" in call for call in static_calls)
