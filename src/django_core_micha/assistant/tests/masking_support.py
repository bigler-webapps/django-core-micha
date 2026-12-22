"""Chat fixture for the Standard masking tests: a category that selects two fields and a recording detector.

Masking is Standard only, so a field is masked exactly when a rule selects it. The ``selected`` fixture needs the
``chat_setup`` fixture of ``test_protected_input`` (the importing test module brings it along).
"""
import pytest

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, turns
from django_core_micha.assistant.disclosure import ProtectedCategory
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.masking_detector import MaskingDetector

PRIVATE = "Synthetic Alice"


@pytest.fixture
def selected(chat_setup, settings, monkeypatch):
    from .test_protected_provider_disclosure import CapturingProvider
    category = ProtectedCategory("baseline", {("selected",): "free_text", ("date",): "birth_date"})
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": category}
    profile = MaskingProfile("baseline", 5, 1, {"person_name": False, "birth_date": False}, True)
    monkeypatch.setattr(disclosure, "_profile", lambda _: (settings.DCM_ASSISTANT_PROTECTED_CATEGORIES["test-source"], profile))
    disclosure._cache.clear()
    calls = []

    async def detect(_, text, types):
        calls.append((text, types))
        spans = []
        start = text.find(PRIVATE)
        while start >= 0:
            spans.append({"start": start, "end": start + len(PRIVATE), "type": "person_name"})
            start = text.find(PRIVATE, start + len(PRIVATE))
        return {"schema": 1, "spans": spans}

    monkeypatch.setattr(MaskingDetector, "detect", detect)
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    return chat_setup, client, calls
