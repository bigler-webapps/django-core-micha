import asyncio

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from .release_support import CLAUDE_MODEL, CREDENTIALS, OPENAI_MODEL, release, superuser  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _release(release):
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], operator_subscription=True)


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="completion-user", password="pw")


def test_completion_returns_text_usage_and_passes_the_calling_user(user, monkeypatch):
    from django_core_micha.assistant import completion

    seen = {}

    class Driver:
        async def stream(self, **kwargs):
            seen.update(kwargs)
            yield {"type": "delta", "text": "ok"}
            yield {"type": "usage", "usage": {"input_tokens": 2, "output_tokens": 1}}

    names = []
    monkeypatch.setattr(completion, "_make_driver", lambda *args: names.append(args) or Driver())
    result = async_to_sync(completion.acomplete)(user, prompt="p", model=OPENAI_MODEL)
    assert result.text == "ok"
    assert result.usage == {"input_tokens": 2, "output_tokens": 1}
    assert names == [("openai_api", CREDENTIALS["OPENAI_API_KEY"])]
    assert seen["user"] == user and seen["credential"] == CREDENTIALS["OPENAI_API_KEY"]
    assert seen["model"] == OPENAI_MODEL and seen["effort"] == "medium"


def test_completion_without_a_model_uses_the_default_model(user, monkeypatch):
    from django_core_micha.assistant import completion

    seen = {}

    class Driver:
        async def stream(self, **kwargs):
            seen.update(kwargs)
            yield {"type": "delta", "text": "ok"}

    monkeypatch.setattr(completion, "_make_driver", lambda *args: Driver())
    async_to_sync(completion.acomplete)(user, prompt="p", effort="low")
    assert seen["model"] == OPENAI_MODEL and seen["effort"] == "low"


def test_completion_refuses_a_model_that_is_not_released(user, monkeypatch):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError

    monkeypatch.setattr(completion, "_make_driver", lambda *args: pytest.fail("no driver for an unreleased model"))
    with pytest.raises(DriverError) as error:
        async_to_sync(completion.acomplete)(user, prompt="p", model="unreleased")
    assert error.value.code == "model_not_released"


def test_completion_timeout_maps_to_driver_error(user, monkeypatch):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError

    class Slow:
        async def stream(self, **kwargs):
            await asyncio.sleep(1)
            yield {"type": "delta", "text": "late"}

    monkeypatch.setattr(completion, "_make_driver", lambda *args: Slow())
    real = completion.get_limit
    monkeypatch.setattr(completion, "get_limit", lambda name: 0.01 if name == "provider_timeout" else real(name))
    with pytest.raises(DriverError) as error:
        async_to_sync(completion.acomplete)(user, prompt="p", model=OPENAI_MODEL)
    assert error.value.code == "timeout"


@pytest.mark.parametrize("mode", ["error", "timeout"])
def test_cli_session_directory_is_removed_after_error_or_timeout(monkeypatch, tmp_path, mode):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant.drivers.claude_cli import _session_dirs

    operator = superuser("completion-operator")
    created, drivers = [], []

    class Failing:
        async def stream(self, **kwargs):
            created.append(_session_dirs(kwargs["chat"].pk, create=True)[0])
            if mode == "timeout":
                await asyncio.sleep(1)
            else:
                raise RuntimeError("provider failure")
            yield {"type": "delta", "text": "late"}

    monkeypatch.setattr(completion, "_make_driver", lambda *args: drivers.append(args[0]) or Failing())
    real = completion.get_limit
    monkeypatch.setattr(completion, "get_limit", lambda name: 0.05 if name == "provider_timeout" else real(name))
    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path):
        with pytest.raises(DriverError):
            async_to_sync(completion.acomplete)(operator, prompt="p", model=CLAUDE_MODEL)
    assert drivers == ["claude_cli"]
    assert len(created) == 1 and not created[0].exists()
