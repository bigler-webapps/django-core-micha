from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import protected_delivery, turns
from django_core_micha.assistant.disclosure import ProtectedPayload
from django_core_micha.assistant.hooks import AfterTurnResult

from .test_protected_turn_flow import TOKEN, Session, setup  # noqa: F401

pytestmark = pytest.mark.django_db


def _protected_turn(setup, monkeypatch, raw, hook_text, hook_frames=()):
    user, chat = setup

    class RawDriver:
        async def stream(self, **kwargs):
            session = kwargs.get("disclosure")
            if session:
                await session.recheck()
            yield {"type": "delta", "text": raw}

    monkeypatch.setattr(turns, "_make_driver", lambda *_: RawDriver())
    monkeypatch.setattr(turns, "build_turn_context",
                        lambda *_, **__: ProtectedPayload("person", "release", "v1", "Alice Example"))
    monkeypatch.setattr(turns, "process_after_turn", lambda *_: AfterTurnResult(text=hook_text, frames=list(hook_frames)))
    frames = []

    async def emit(frame):
        frames.append(frame)

    row = async_to_sync(turns.run_turn)(chat, user, "question", emit)
    row.refresh_from_db()
    return row, frames


def test_escaped_reply_is_stored_and_sent_readable(setup, monkeypatch):
    reply = 'He said "hi"\nSecond line \u00e9'
    raw = r'{"reply": "He said \"hi\"\nSecond line \u00e9", "count": 1}'
    row, frames = _protected_turn(setup, monkeypatch, raw, reply)
    assert row.assistant_text == reply
    assert frames[-1]["type"] == "turn" and frames[-1]["turn"]["assistant_text"] == reply


@pytest.mark.parametrize("hook_text", [
    'not a value of the answer "x"',
    'deep "nested"\nvalue',
    'ke"y',
    'top "level',
], ids=["foreign-text", "nested-value", "key", "part-of-value"])
def test_other_hook_text_leaves_the_raw_answer(setup, monkeypatch, hook_text):
    raw = r'{"ke\"y": "top \"level\"", "meta": {"inner": "deep \"nested\"\nvalue"}}'
    row, frames = _protected_turn(setup, monkeypatch, raw, hook_text)
    assert row.assistant_text == raw
    assert frames[-1]["turn"]["assistant_text"] == raw


@pytest.mark.parametrize("raw, hook_text", [
    (r'["a \"q\""]', 'a "q"'),
    (r'{"reply": "a \"q\"",', 'a "q"'),
    (r'{"reply": "a\u0000b"}', "a\x00b"),
    (r'{"reply": "a\ud800b"}', "a\ud800b"),
], ids=["array-root", "invalid-json", "nul-escape", "lone-surrogate-escape"])
def test_undecodable_or_unstorable_value_keeps_the_raw_answer(setup, monkeypatch, raw, hook_text):
    row, frames = _protected_turn(setup, monkeypatch, raw, hook_text)
    assert row.assistant_text == raw
    assert frames[-1]["turn"]["assistant_text"] == raw


def test_recursion_error_while_parsing_refuses_the_value(monkeypatch):
    # Raised by hand: how deep a document must be to raise it depends on the Python version.
    def too_deep(*_):
        raise RecursionError

    monkeypatch.setattr(protected_delivery, "json", SimpleNamespace(loads=too_deep))
    assert protected_delivery.model_wrote_text('a "q"', r'{"reply": "a \"q\""}') is False


def test_surrogate_pair_escape_is_accepted(setup, monkeypatch):
    row, frames = _protected_turn(setup, monkeypatch, r'{"reply": "\ud83d\ude00 hi"}', "\U0001f600 hi")
    assert row.assistant_text == "\U0001f600 hi"
    assert frames[-1]["turn"]["assistant_text"] == "\U0001f600 hi"


def test_known_name_written_with_json_escapes_is_masked(setup, monkeypatch):
    raw = r'{"reply": "Hi \u0041lice Example, \"welcome\""}'
    row, frames = _protected_turn(setup, monkeypatch, raw, 'Hi Alice Example, "welcome"')
    masked = f'Hi {TOKEN}, "welcome"'
    assert row.assistant_text == masked
    assert frames[-1]["turn"]["assistant_text"] == masked
    assert "Alice Example" not in str(frames)


def test_accepted_reply_emits_no_app_frames(setup, monkeypatch):
    reply = 'He said "hi"'
    app_frames = [{"name": "demo", "payload": {"a": 1}}]
    row, frames = _protected_turn(setup, monkeypatch, r'{"reply": "He said \"hi\""}', reply, app_frames)
    assert row.assistant_text == reply
    assert not [frame for frame in frames if frame["type"] == "app"]
