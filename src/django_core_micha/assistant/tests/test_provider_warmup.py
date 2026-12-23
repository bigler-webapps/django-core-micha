"""A server process loads the provider packages in the background of its start."""
import asyncio
import os
import sys
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync
from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.assistant import completion, turns, warmup
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.models import AssistantChat

from .release_support import OPENAI_MODEL, release  # noqa: F401


@pytest.fixture(autouse=True)
def configured(settings, monkeypatch):
    settings.DCM_AI_POLICY_SOURCES = {"acct-claude": {"credential_setting": "ANTHROPIC_API_KEY",
                                                      "driver": "anthropic_api"}}
    settings.ANTHROPIC_API_KEY = "sk-test"
    monkeypatch.setattr(warmup, "_thread", None)


def _start_process(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", list(argv))
    apps.get_app_config("dcm_assistant").ready()


def _record_imports(monkeypatch, gate=None):
    imported = []

    def import_module(name):
        if gate is not None:
            assert gate.wait(5)
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        imported.append((name, threading.current_thread()))

    monkeypatch.setattr(warmup, "importlib", SimpleNamespace(import_module=import_module))
    return imported


def test_a_server_start_loads_once_without_holding_up_the_event_loop(monkeypatch):
    gate = threading.Event()
    imported = _record_imports(monkeypatch, gate)

    async def serve():
        _start_process(monkeypatch, "/usr/local/bin/daphne", "backend.asgi:application")
        thread = warmup._thread
        _start_process(monkeypatch, "/usr/local/bin/daphne", "backend.asgi:application")
        assert warmup._thread is thread and imported == []  # the start returned while the import still waits
        call = asyncio.create_task(warmup.wait_for_route("anthropic_api"))
        await asyncio.sleep(0.05)
        assert not call.done()  # the call waits, the loop goes on
        gate.set()
        await call
        thread.join(5)

    asyncio.run(serve())
    by_warmup = [name for name, thread in imported if thread is warmup._thread]
    assert by_warmup == ["anthropic", "anthropic.resources.messages"]
    assert threading.current_thread() not in [thread for _, thread in imported]


def test_a_completion_during_the_loading_does_not_block_the_event_loop(monkeypatch):
    gate = threading.Event()
    _record_imports(monkeypatch, gate)
    made = []

    class Provider:
        async def stream(self, **kwargs):
            yield {"type": "delta", "text": "ok"}

    def make_driver(*_):
        made.append(True)
        return Provider()

    monkeypatch.setattr(completion, "_make_driver", make_driver)
    resolved = SimpleNamespace(driver="anthropic_api", model="model-test", effort=None, credential="sk-test")

    async def serve():
        _start_process(monkeypatch, "/usr/local/bin/daphne", "backend.asgi:application")
        call = asyncio.create_task(completion.acomplete(None, prompt="question", resolved=resolved))
        await asyncio.sleep(0.05)
        assert not call.done() and made == []  # the completion waits before its driver is made, the loop goes on
        gate.set()
        assert (await call).text == "ok"
        warmup._thread.join(5)

    asyncio.run(serve())


@pytest.mark.parametrize("argv", [("manage.py", "migrate"), ("manage.py", "runserver"),
                                  ("/usr/local/bin/django-admin", "check"), ("/usr/local/bin/pytest",)])
def test_other_processes_load_nothing(monkeypatch, argv):
    imported = _record_imports(monkeypatch)
    _start_process(monkeypatch, *argv)
    assert warmup._thread is None and imported == []


def test_a_server_started_as_a_module_is_recognised(monkeypatch):
    _record_imports(monkeypatch)
    _start_process(monkeypatch, "/site-packages/daphne/__main__.py", "backend.asgi:application")
    warmup._thread.join(5)
    assert not warmup._thread.is_alive()


def test_gunicorn_loads_in_its_workers_and_not_in_a_preloading_master(monkeypatch):
    imported = _record_imports(monkeypatch)
    hooks = []
    monkeypatch.setattr(warmup.os, "register_at_fork", lambda **kwargs: hooks.append(kwargs), raising=False)
    _start_process(monkeypatch, "/usr/local/bin/gunicorn", "backend.asgi:application")
    assert warmup._thread is None and len(hooks) == 1

    master = os.getpid()
    monkeypatch.setattr(warmup.os, "getppid", lambda: master + 1)  # not a direct child of the master
    hooks[0]["after_in_child"]()
    assert warmup._thread is None and imported == []
    monkeypatch.setattr(warmup.os, "getppid", lambda: master)
    hooks[0]["after_in_child"]()
    warmup._thread.join(5)
    assert [name for name, _ in imported] == ["anthropic", "anthropic.resources.messages"]
    monkeypatch.setattr(warmup, "_thread", None)

    worker = {"__name__": "gunicorn.workers.base", "load": lambda: _start_process(monkeypatch, "gunicorn")}
    exec("def init_process():\n    load()\ninit_process()", worker)
    assert warmup._thread is not None and len(hooks) == 1
    warmup._thread.join(5)
    assert not warmup._thread.is_alive()


def test_a_failing_import_leaves_the_call_to_report_its_own_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)  # every import of it raises ImportError
    _start_process(monkeypatch, "/usr/local/bin/uvicorn", "backend.asgi:application")
    warmup._thread.join(5)
    asyncio.run(warmup.wait_for_route("anthropic_api"))
    with pytest.raises(DriverError) as caught:
        turns._make_driver("anthropic_api", "sk-test")
    assert caught.value.code == "not_configured"
    assert isinstance(caught.value.__cause__, ImportError)


@pytest.mark.parametrize("source, routes", [
    ({"credential_setting": "ANTHROPIC_API_KEY", "enabled": False}, ()),
    ({}, ()),
    ({"credential_setting": ""}, ()),
    ({"credential_setting": "UNSET_PROVIDER_KEY"}, ()),
    ({"credential_setting": "EMPTY_PROVIDER_KEY"}, ()),
    ({"credential_setting": "ANTHROPIC_API_KEY"}, ("openai_api", "anthropic_api")),
])
def test_only_a_source_with_a_credential_makes_its_routes_usable(settings, source, routes):
    settings.EMPTY_PROVIDER_KEY = ""
    settings.DCM_AI_POLICY_SOURCES = {"account": source}
    assert warmup.usable_routes() == routes


def test_a_server_without_a_usable_route_starts_no_loading(settings, monkeypatch):
    settings.ANTHROPIC_API_KEY = ""
    imported = _record_imports(monkeypatch)
    _start_process(monkeypatch, "/usr/local/bin/daphne", "backend.asgi:application")
    assert warmup._thread is None and imported == []


@pytest.mark.django_db
def test_access_lost_while_a_turn_waits_for_the_loading_stops_the_provider_call(monkeypatch, release):
    release()
    user = get_user_model().objects.create_user(username="warmup-user", password="secret")
    chat = AssistantChat.objects.create(owner=user, scope="research", selected_driver="openai_api",
                                        selected_model=OPENAI_MODEL)
    waited, called = [], []

    async def wait_for_route(route):
        waited.append(route)

    class Provider:
        async def stream(self, **kwargs):
            called.append(True)
            yield {"type": "delta", "text": "never"}

    monkeypatch.setattr(turns, "wait_for_route", wait_for_route)
    monkeypatch.setattr(turns, "build_system_prompt", lambda *_: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: Provider())

    async def run():
        with pytest.raises(turns.AccessLost):
            await turns.run_turn(chat, user, "question", AsyncMock())

    # Access holds until the turn has waited for the loading, and is gone from then on.
    with override_settings(DCM_ASSISTANT_SCOPE_PERMISSION=lambda *_: not waited):
        async_to_sync(run)()
    assert waited == ["openai_api"] and called == []
