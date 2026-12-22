import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django_core_micha.billing.services import record_ai_call
from django_core_micha.billing.models import AICostRecord
from django_core_micha.extraction.types import ExtractionRequest, ExtractionResult, TokenUsage
from django_core_micha.assistant.tests.release_support import OPENAI_MODEL, release  # noqa: F401

def user(): return get_user_model().objects.create_user(username="integrate",email="integrate@example.com")

@pytest.mark.django_db
def test_completion_integration(monkeypatch, release):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
    from django_core_micha.assistant.tests.test_turn_guard_bracketing import Client
    release(models=[OPENAI_MODEL])
    client = Client()
    monkeypatch.setattr(completion, "_make_driver", lambda *_: OpenAIDriver(client))
    async_to_sync(completion.acomplete)(user(), prompt="hi", model=OPENAI_MODEL)
    assert len(client.requests) == 1
    assert AICostRecord.objects.filter(purpose="completion").count() == 1

@pytest.mark.django_db
def test_extraction_integration(monkeypatch):
    from django_core_micha.extraction import service
    from django_core_micha.ai_policy.tests.ai_config_support import store_config
    store_config()
    u=user()
    monkeypatch.setattr(service.openai_driver,"extract",lambda *a,**k:ExtractionResult("ok",{},TokenUsage(4,5,9)))
    request=ExtractionRequest("sys","prompt",{},20,"medium",{})
    service.extract_document(request,provider="openai",api_key="x",model="m-std",user_id=u.pk)
    assert AICostRecord.objects.filter(purpose="extraction",user=u,input_tokens=4).exists()
