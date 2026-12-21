import asyncio

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

pytestmark = pytest.mark.django_db

ROWS = [
    {"driver": "openai_api", "model": "m", "efforts": ["low", "medium"], "billing": "pay_per_use", "default": True},
    {"driver": "claude_cli", "model": "c", "efforts": ["low"], "billing": "subscription"},
]


@pytest.fixture(autouse=True)
def catalogue():
    with override_settings(DCM_ASSISTANT_CATALOGUE=ROWS):
        yield


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="completion-user", password="pw")


def test_completion_returns_text_usage_and_passes_the_calling_user(user, monkeypatch):
    from django_core_micha.assistant import completion

    seen, credentials = {}, []

    class Driver:
        async def stream(self, **kwargs):
            seen.update(kwargs)
            yield {"type": "delta", "text": "ok"}
            yield {"type": "usage", "usage": {"input_tokens": 2, "output_tokens": 1}}

    monkeypatch.setattr(completion, "resolve_credential",
                        lambda u, d: (credentials.append((u.pk, d)) or ("secret", "deployment")))
    monkeypatch.setattr(completion, "_make_driver", lambda *args: Driver())
    result = async_to_sync(completion.acomplete)(user, prompt="p", driver="openai_api", model="m")
    assert result.text == "ok"
    assert result.usage == {"input_tokens": 2, "output_tokens": 1}
    assert credentials == [(user.pk, "openai_api")]
    assert seen["user"] == user and seen["credential"] == "secret"


def test_completion_timeout_maps_to_driver_error(user, monkeypatch):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError

    class Slow:
        async def stream(self, **kwargs):
            await asyncio.sleep(1)
            yield {"type": "delta", "text": "late"}

    monkeypatch.setattr(completion, "resolve_credential", lambda *args: ("key", "deployment"))
    monkeypatch.setattr(completion, "_make_driver", lambda *args: Slow())
    real = completion.get_limit
    monkeypatch.setattr(completion, "get_limit", lambda name: 0.01 if name == "provider_timeout" else real(name))
    with pytest.raises(DriverError) as error:
        async_to_sync(completion.acomplete)(user, prompt="p", driver="openai_api", model="m")
    assert error.value.code == "timeout"


@pytest.mark.parametrize("mode", ["error", "timeout"])
def test_cli_session_directory_is_removed_after_error_or_timeout(user, monkeypatch, tmp_path, mode):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant.drivers.claude_cli import _session_dirs

    created = []

    class Failing:
        async def stream(self, **kwargs):
            created.append(_session_dirs(kwargs["chat"].pk, create=True)[0])
            if mode == "timeout":
                await asyncio.sleep(1)
            else:
                raise RuntimeError("provider failure")
            yield {"type": "delta", "text": "late"}

    monkeypatch.setattr(completion, "resolve_credential", lambda *args: ("", "subscription"))
    monkeypatch.setattr(completion, "_make_driver", lambda *args: Failing())
    real = completion.get_limit
    monkeypatch.setattr(completion, "get_limit", lambda name: 0.05 if name == "provider_timeout" else real(name))
    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path):
        with pytest.raises(DriverError):
            async_to_sync(completion.acomplete)(user, prompt="p", driver="claude_cli", model="c")
    assert len(created) == 1 and not created[0].exists()
