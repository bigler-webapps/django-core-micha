"""The subscription route decides on the stored account when the chat socket hands over its lazy user.

The user that channels ``AuthMiddlewareStack`` puts into ``scope["user"]`` is a ``UserLazyObject``: its type is
not the account class, it only reports that class. Synthetic data only; a fake CLI process records what it is given.
"""
import json

import pytest
from asgiref.sync import async_to_sync
from asgiref.testing import ApplicationCommunicator
from channels.auth import AuthMiddlewareStack, UserLazyObject
from channels.routing import URLRouter
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.auth.models import AnonymousUser
from django.urls import re_path

from django_core_micha.assistant import subscription_route, turns
from django_core_micha.assistant.consumers import ChatConsumer
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.models import AssistantChat, AssistantTurn
from django_core_micha.assistant.subscription_route import REVISION, check_subscription_evidence, route_open

from .release_support import CLAUDE_MODEL, install_release, model_row, superuser
from .subscription_support import APP_ID, FakeCli, cli_ready, declare

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def switch_on(settings):
    install_release(settings, models=[model_row(CLAUDE_MODEL, tier="schnell")], operator_subscription=True,
                    app_id=APP_ID)


def lazy(user):
    """What the middleware hands over: the lazy object around a user loaded earlier (it is not refreshed)."""
    held = UserLazyObject()
    held._wrapped = user
    return held


def refused(call):
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        call()


def test_a_lazy_active_superuser_is_allowed_for_chat_and_completion():
    operator = superuser()
    chat = AssistantChat.objects.create(owner=operator)
    held = lazy(operator)
    assert type(held) is UserLazyObject
    assert route_open(held) is True
    assert check_subscription_evidence(held, "chat", chat) == REVISION
    assert check_subscription_evidence(held, "completion") == REVISION


@pytest.mark.parametrize("change", ["demoted", "deactivated", "deleted"])
def test_the_same_held_lazy_user_is_refused_once_the_stored_account_changed(change):
    operator = superuser()
    chat = AssistantChat.objects.create(owner=operator)
    held = lazy(operator)
    assert check_subscription_evidence(held, "chat", chat) == REVISION
    users = get_user_model().objects.filter(pk=operator.pk)
    if change == "demoted":
        users.update(is_superuser=False)
    elif change == "deactivated":
        users.update(is_active=False)
    else:
        chat.delete()
        users.delete()
    assert route_open(held) is False
    refused(lambda: check_subscription_evidence(held, "completion"))
    refused(lambda: check_subscription_evidence(held, "chat", chat))


def test_a_lazy_anonymous_user_is_refused():
    held = lazy(AnonymousUser())
    assert route_open(held) is False
    refused(lambda: check_subscription_evidence(held, "completion"))
    refused(lambda: check_subscription_evidence(held, "chat"))


@pytest.mark.django_db(transaction=True)  # the socket path closes old connections, as in production
def test_a_whole_turn_on_claude_cli_completes_behind_the_auth_middleware(settings, monkeypatch, tmp_path):
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.cache"
    settings.DCM_ASSISTANT_CLI_ROOT = str(tmp_path)
    # With masking declared the turn opens the subscription guard with the socket's user; without it, it never does.
    declare(settings, {"chat": cli_ready("standard")})
    monkeypatch.setattr(turns, "build_system_prompt", lambda _chat: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda _chat: [])
    fake = FakeCli(monkeypatch)
    monkeypatch.setattr(turns, "_make_driver", lambda name, _credential: fake.driver())
    checked = []  # the types of the users the guard was asked about, so a turn that skips it cannot pass
    real_check = subscription_route.check_subscription_evidence

    def spy(user, *args, **kwargs):
        checked.append(type(user))
        return real_check(user, *args, **kwargs)

    monkeypatch.setattr(subscription_route, "check_subscription_evidence", spy)
    operator = superuser()
    chat = AssistantChat.objects.create(owner=operator, selected_driver="claude_cli", selected_model=CLAUDE_MODEL,
                                        selected_effort="medium", title_source="user")

    from importlib import import_module
    session = import_module(settings.SESSION_ENGINE).SessionStore()
    session[SESSION_KEY] = str(operator.pk)
    session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
    session[HASH_SESSION_KEY] = operator.get_session_auth_hash()
    session.save()

    application = AuthMiddlewareStack(URLRouter([
        re_path(r"^ws/chat/(?P<chat_id>[^/]+)/$", ChatConsumer.as_asgi())]))
    cookie = f"{settings.SESSION_COOKIE_NAME}={session.session_key}".encode()

    scope = {"type": "websocket", "path": f"/ws/chat/{chat.pk}/", "raw_path": f"/ws/chat/{chat.pk}/".encode(),
             "query_string": b"", "headers": [(b"cookie", cookie)], "subprotocols": []}

    async def receive_json(socket):
        message = await socket.receive_output(timeout=10)
        assert message["type"] == "websocket.send", message
        return json.loads(message["text"])

    async def drive():
        socket = ApplicationCommunicator(application, scope)
        await socket.send_input({"type": "websocket.connect"})
        accepted = await socket.receive_output(timeout=10)
        assert accepted["type"] == "websocket.accept", accepted
        seen = []
        try:
            assert (await receive_json(socket))["type"] == "history"
            await socket.send_input({"type": "websocket.receive",
                                     "text": json.dumps({"type": "send", "message": "question"})})
            while True:
                frame = await receive_json(socket)
                seen.append(frame)
                if frame["type"] in ("turn", "error"):
                    return seen
        finally:
            await socket.send_input({"type": "websocket.disconnect", "code": 1000})
            await socket.wait(timeout=10)

    frames = async_to_sync(drive)()
    assert frames[-1]["type"] == "turn", frames
    row = AssistantTurn.objects.get(chat=chat)
    assert row.state == "completed" and row.driver == "claude_cli"
    assert fake.calls == 1
    assert UserLazyObject in checked
