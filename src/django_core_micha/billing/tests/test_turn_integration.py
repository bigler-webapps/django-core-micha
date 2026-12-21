import pytest
from django.contrib.auth import get_user_model
from django_core_micha.assistant.models import AssistantChat, AssistantTurn
from django_core_micha.assistant import turns
from django_core_micha.billing.models import AICostRecord

@pytest.mark.django_db
def test_finishing_a_turn_writes_no_cost_record_itself(monkeypatch):
    # The cost record of a chat turn is written by the guard's settle per provider request
    # (see assistant/tests/test_turn_guard_bracketing.py), never by _finish.
    user=get_user_model().objects.create_user(username="turn-cost",email="turn@example.com")
    chat=AssistantChat.objects.create(owner=user,selected_driver="openai_api",selected_model="gpt-4o-mini")
    turn=AssistantTurn.objects.create(chat=chat,sender=user,sequence=1,user_text="hello",driver="openai_api",model="gpt-4o-mini")
    assert turns._finish(turn.pk,"ok","completed",usage={"input_tokens":8,"output_tokens":4})
    turn.refresh_from_db()
    assert turn.usage["input_tokens"]==8
    assert AICostRecord.objects.filter(purpose="chat").count()==0
    other=AssistantTurn.objects.create(chat=chat,sender=user,sequence=2,user_text="hello",driver="openai_api",model="gpt-4o-mini")
    from django.apps import apps
    monkeypatch.setattr(apps,"is_installed",lambda name: False)
    assert turns._finish(other.pk,"ok","completed",usage={"input_tokens":3,"output_tokens":2})
    assert AICostRecord.objects.filter(purpose="chat").count()==0

@pytest.mark.django_db
def test_finishing_a_turn_creates_no_metering_rows():
    from django_core_micha.billing.models import AIReservation, AISettlement
    user = get_user_model().objects.create_user(username='unmetered-turn')
    chat = AssistantChat.objects.create(owner=user, selected_driver='openai_api', selected_model='gpt-4o-mini')
    turn = AssistantTurn.objects.create(chat=chat, sender=user, sequence=1, user_text='hello', driver='openai_api', model='gpt-4o-mini')
    assert turns._finish(turn.pk, 'ok', 'completed', usage={'input_tokens': 8, 'output_tokens': 4})
    assert AICostRecord.objects.filter(purpose='chat').count() == 0
    assert not AIReservation.objects.exists() and not AISettlement.objects.exists()
