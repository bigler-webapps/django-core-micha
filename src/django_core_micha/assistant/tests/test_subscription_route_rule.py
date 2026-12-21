"""The subscription route rule: open to a superuser while the stored state's operator switch is on."""
import pytest
from django.contrib.auth import get_user_model

from django_core_micha.ai_policy.models import AIConfigState
from django_core_micha.assistant import model_choice
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.subscription_route import REVISION, check_subscription_evidence, route_open
from django_core_micha.assistant.tests.subscription_support import Switch, store_state

from .release_support import CLAUDE_MODEL, superuser

pytestmark = pytest.mark.django_db


@pytest.fixture
def switch(settings):
    store_state(settings)  # the switch is on
    return Switch(settings)


def test_the_route_is_open_to_a_superuser_while_the_switch_is_on(switch):
    operator = superuser()
    chat = AssistantChat.objects.create(owner=operator)
    assert route_open(operator) is True
    assert check_subscription_evidence(operator, "chat", chat) == REVISION
    assert check_subscription_evidence(operator, "completion") == REVISION


def test_the_route_is_closed_with_the_switch_off(switch):
    operator = superuser()
    switch.off()
    assert route_open(operator) is False
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        check_subscription_evidence(operator, "completion")


def test_the_route_is_closed_to_a_user_who_is_not_a_superuser(switch):
    user = get_user_model().objects.create_user(username="plain-user", password="pw")
    chat = AssistantChat.objects.create(owner=user)
    assert route_open(user) is False
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        check_subscription_evidence(user, "chat", chat)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        check_subscription_evidence(user, "completion")


def test_the_route_is_closed_to_an_inactive_superuser_and_without_a_stored_state(switch):
    operator = superuser()
    type(operator).objects.filter(pk=operator.pk).update(is_active=False)
    operator.refresh_from_db()
    assert route_open(operator) is False
    type(operator).objects.filter(pk=operator.pk).update(is_active=True)
    operator.refresh_from_db()
    assert route_open(operator) is True
    AIConfigState.objects.all().delete()
    assert route_open(operator) is False


def test_a_claude_model_takes_the_subscription_route_only_while_the_route_is_open(switch):
    operator = superuser()
    plain = get_user_model().objects.create_user(username="plain-user", password="pw")
    assert model_choice.resolve(operator, CLAUDE_MODEL).driver == "claude_cli"
    assert model_choice.resolve(plain, CLAUDE_MODEL).driver == "anthropic_api"
    switch.off()
    assert model_choice.resolve(operator, CLAUDE_MODEL).driver == "anthropic_api"
