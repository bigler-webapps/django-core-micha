"""T3: one-shot completion on the Claude subscription route (claude_cli) under the modes contract.

Synthetic data only; a fake CLI process records what it is given.
"""
import asyncio
import json
import logging
import os

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import completion
from django_core_micha.assistant.disclosure import ProtectedPayload
from django_core_micha.assistant.drivers import claude_cli
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.masking_detector import MaskingDetector
from django_core_micha.assistant.subscription_route import SubscriptionEvidence
from django_core_micha.assistant.tests.subscription_support import FakeCli, Grant, cli_ready, declare
from django_core_micha.assistant.tests.test_chat_field_selection import PRIVATE, selected  # noqa: F401
from django_core_micha.assistant.tests.test_protected_input import chat_setup, protected_setup  # noqa: F401
from django_core_micha.billing.models import AICostRecord, AIReservation, AISettlement, TokenEntry

pytestmark = pytest.mark.django_db
REFUSED = "protected_content_unavailable"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
          "additionalProperties": False}


class Run:
    def __init__(self, user, fake, grant, calls, settings):
        self.user, self.fake, self.grant, self.calls, self.settings = user, fake, grant, calls, settings

    def declare(self, mode="standard", **kwargs):
        declare(self.settings, {"completion": cli_ready(mode, **kwargs)})

    def complete(self, prompt=None, **kwargs):
        if prompt is None:
            prompt = ProtectedPayload("test-source", "release", "v1", {
                "selected": PRIVATE, "date": "synthetic date", "other": f"note {PRIVATE}"})
        return async_to_sync(completion.acomplete)(
            self.user, prompt=prompt, driver="claude_cli", model="claude-test", effort="low", **kwargs)

    def body(self):
        return "".join(self.fake.requests).replace("\\", "")


@pytest.fixture
def run(selected, settings, monkeypatch, tmp_path):  # noqa: F811
    (user, _chat), _provider, calls = selected
    settings.DCM_ASSISTANT_CATALOGUE = [{"driver": "claude_cli", "model": "claude-test", "efforts": ["low"],
                                         "billing": "subscription", "default": True}]
    settings.DCM_ASSISTANT_CLI_ROOT = str(tmp_path)
    fake = FakeCli(monkeypatch)
    monkeypatch.setattr(completion, "_make_driver", lambda *_: fake.driver())
    monkeypatch.setattr(completion, "resolve_credential", lambda *_: ("key", "deployment"))
    monkeypatch.setattr(claude_cli, "_supports_json_schema", lambda binary: False)
    harness = Run(user, fake, Grant(settings), calls, settings)
    harness.declare("standard")
    return harness


def no_wallet_entries():
    return not (TokenEntry.objects.exists() or AIReservation.objects.exists() or AISettlement.objects.exists())


# --- Standard and Context ----------------------------------------------------------------------------------

def test_standard_masks_mandatory_fields_and_leaves_ordinary_text(run):
    result = run.complete()
    assert result.text == "Synthetic answer" and run.fake.calls == 1
    body = run.body()
    assert "synthetic date" not in body and "[MASKED]" in body
    assert f"note {PRIVATE}" in body  # Standard scans only what a rule selects
    assert no_wallet_entries()


def test_context_detects_every_string(run):
    run.declare("context")
    run.complete()
    assert PRIVATE not in run.fake.sent() and "synthetic date" not in run.fake.sent()
    assert run.calls, "the detector ran"


def test_completion_alone_runs_without_a_chat_object_and_an_undeclared_route_refuses(run):
    # Declared for completion only: no chat declaration and no chat object are involved.
    assert run.complete("Synthetic plain question").text == "Synthetic answer"
    run.declare("standard", routes=("openai_api", "anthropic_api"))
    with pytest.raises(DriverError, match=REFUSED):
        run.complete("Synthetic plain question")
    assert run.fake.calls == 1


def test_a_plain_prompt_still_needs_the_evidence(run):
    assert run.complete("Synthetic plain question").text == "Synthetic answer"
    run.grant.on = False
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        run.complete("Synthetic plain question")
    assert run.fake.calls == 1


def test_context_completion_is_available_only_on_the_subscription_route(run, settings, monkeypatch):
    run.declare("context", routes=("openai_api", "claude_cli"))
    settings.DCM_ASSISTANT_CATALOGUE.append({"driver": "openai_api", "model": "m", "efforts": ["low"],
                                             "billing": "pay_per_use"})
    with pytest.raises(DriverError, match=REFUSED):
        async_to_sync(completion.acomplete)(run.user, prompt=ProtectedPayload(
            "test-source", "release", "v1", {"selected": PRIVATE}), driver="openai_api", model="m", effort="low")
    assert run.complete().text == "Synthetic answer"


# --- Unavailable capability or evidence --------------------------------------------------------------------

@pytest.mark.parametrize("variant", ["no_evidence", "support_missing", "route_not_declared", "not_reviewed",
                                     "completion_off", "capability_missing"])
def test_unavailable_route_refuses_before_any_cli_call(run, variant):
    before = AICostRecord.objects.count()
    if variant == "no_evidence":
        run.grant.on = False
    elif variant == "support_missing":
        run.declare("standard", support=0)
    elif variant == "route_not_declared":
        run.declare("standard", routes=("openai_api",))
    elif variant == "not_reviewed":
        run.declare("context", reviewed=False)
    elif variant == "completion_off":
        declare(run.settings, {"chat": cli_ready("standard")})
    else:
        run.settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    with pytest.raises(DriverError, match=REFUSED):
        run.complete()
    assert run.fake.calls == 0 and AICostRecord.objects.count() == before and no_wallet_entries()


def test_the_older_contract_still_refuses_the_subscription_route(run):
    run.settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    with pytest.raises(DriverError, match=REFUSED):
        run.complete()
    assert run.fake.calls == 0


def test_evidence_for_another_owner_is_refused(run):
    other = type(run.user).objects.create_user(username="someone-else")
    run.grant.override = lambda user, workload, chat: SubscriptionEvidence(other.pk, workload, "r1", True, other.pk, None)
    with pytest.raises(DriverError, match=REFUSED):
        run.complete()
    assert run.fake.calls == 0


# --- Lapse during the call, structured repair, retries -----------------------------------------------------

def _lapse_on_first_call(run):
    def lapse():
        run.grant.on = False  # the grant lapses once the prompt has been sent
    run.fake.after_prompt = lapse


def test_a_lapse_before_transmission_sends_no_prompt(run):
    original = run.fake.factory

    async def factory(*args, **kwargs):
        process = await original(*args, **kwargs)
        run.grant.on = False  # after the start-up steps, before the prompt is written
        return process
    run.fake.factory = factory
    with pytest.raises(DriverError, match=REFUSED):
        run.complete()
    assert run.fake.requests == [] and no_wallet_entries()


def test_context_completion_refuses_a_plain_text_prompt_and_accepts_a_declared_one(run):
    run.declare("context")
    with pytest.raises(DriverError, match=REFUSED):
        run.complete("Synthetic question that names " + PRIVATE)
    assert run.fake.calls == 0 and not run.calls
    # Trusted system text stays exempt; the declared prompt is examined.
    assert run.complete(system="Trusted instructions").text == "Synthetic answer"
    assert run.fake.calls == 1 and run.calls
    run.declare("standard")
    assert run.complete("Synthetic plain question").text == "Synthetic answer"


def test_context_completion_refuses_a_prompt_that_mixes_a_payload_with_other_text(run):
    run.declare("context")
    payload = ProtectedPayload("test-source", "release", "v1", {"selected": PRIVATE})
    for mixed in ({"document": payload, "additional_note": "Unchecked free text " + PRIVATE},
                  [payload, "Unchecked free text " + PRIVATE]):
        with pytest.raises(DriverError, match=REFUSED):
            run.complete(mixed)
    assert run.fake.requests == [] and not run.calls


def test_a_release_lost_after_the_call_withholds_the_answer(run, protected_setup):  # noqa: F811
    def revoke():
        protected_setup["release_allowed"] = False
    run.fake.after_prompt = revoke
    with pytest.raises(DriverError, match=REFUSED):
        run.complete()
    assert run.fake.calls == 1


def test_an_answer_produced_after_the_grant_lapsed_is_not_returned(run):
    _lapse_on_first_call(run)
    with pytest.raises(DriverError, match=REFUSED):
        run.complete()
    assert run.fake.calls == 1


def test_a_lapse_before_the_repair_round_stops_the_second_call(run):
    run.fake.answers = ["not json"]
    _lapse_on_first_call(run)
    with pytest.raises(DriverError, match=REFUSED):
        run.complete(response_schema=SCHEMA)
    assert run.fake.calls == 1


def test_structured_repair_repeats_the_prepared_prompt_and_never_the_answer(run):
    run.declare("context")
    run.fake.answers = ["first-answer-marker " + PRIVATE, '{"ok": true}']
    result = run.complete(response_schema=SCHEMA)
    assert result.data == {"ok": True} and run.fake.calls == 2
    assert all("first-answer-marker" not in request for request in run.fake.requests)
    assert PRIVATE not in run.fake.sent() and "synthetic date" not in run.fake.sent()
    first, second = (json.loads(request) for request in run.fake.requests)
    assert "did not match the required JSON schema" in second["message"] and "$:" not in second["message"]
    # The prepared prompt is repeated unchanged apart from the appended feedback.
    assert first["system"] == second["system"] and second["message"].startswith(first["message"].split("\n\nAnswer")[0])
    assert "[MASKED]" in second["message"]
    assert no_wallet_entries()


def test_a_schema_that_never_validates_stops_after_the_configured_rounds_without_rerouting(run):
    run.fake.answers = ["not json"]
    with pytest.raises(DriverError, match=REFUSED):
        run.complete(response_schema=SCHEMA)
    assert 1 < run.fake.calls <= 4
    assert all(argv[0] == "claude" for argv in run.fake.argv)


def test_the_cli_is_never_given_a_resumed_or_persisted_session(run):
    run.complete()
    assert all("--resume" not in argv and "--session-id" in argv for argv in run.fake.argv)
    assert all(existed for existed in run.fake.root_existed)
    assert not any(os.path.exists(root) for root in run.fake.roots)


def test_cancellation_stops_the_call_removes_the_directory_and_charges_nothing(run):
    original = run.fake.factory

    async def factory(*args, **kwargs):
        process = await original(*args, **kwargs)

        async def hang():
            await asyncio.sleep(3600)
        process.stdout.readline = hang
        return process
    run.fake.factory = factory

    async def scenario():
        task = asyncio.create_task(completion.acomplete(
            run.user, prompt="Synthetic plain question", driver="claude_cli", model="claude-test", effort="low"))
        await asyncio.sleep(0.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    async_to_sync(scenario)()
    assert run.fake.calls == 1 and not any(os.path.exists(root) for root in run.fake.roots)
    assert no_wallet_entries()


def test_the_ephemeral_directory_is_removed_after_a_refusal(run):
    run.fake.result = {"type": "result", "status": 429}
    with pytest.raises(DriverError):
        run.complete()
    assert not any(os.path.exists(root) for root in run.fake.roots)


# --- Detector failures, diagnostics, accounting ------------------------------------------------------------

@pytest.mark.parametrize("failure", ["outage", "bad_span"])
def test_detector_failures_refuse_before_disclosure(run, monkeypatch, failure):
    run.declare("context")

    async def detect(_, text, types):
        if failure == "outage":
            raise RuntimeError("synthetic detector outage")
        return {"schema": 1, "spans": [{"start": 0, "end": len(text) + 9, "type": "person_name"}]}
    monkeypatch.setattr(MaskingDetector, "detect", detect)
    with pytest.raises(DriverError, match=REFUSED):
        run.complete()
    assert run.fake.calls == 0 and not run.fake.requests


def test_stderr_and_logs_never_carry_the_value(run, caplog):
    run.fake.stderr = f"echoed {PRIVATE}".encode()
    with caplog.at_level(logging.DEBUG):
        run.complete()
    assert PRIVATE not in caplog.text


def test_quota_exhaustion_is_one_call_without_reroute_retry_or_debit(run):
    run.fake.result = {"type": "result", "status": 429}
    with pytest.raises(DriverError, match=f"quota_exceeded|{REFUSED}"):
        run.complete()
    assert run.fake.calls == 1 and no_wallet_entries()


def test_a_subscription_completion_records_usage_but_requires_no_settlement(run):
    run.complete()
    record = AICostRecord.objects.get(provider="claude_cli")
    assert record.settlement_status == "not_required"
    assert no_wallet_entries()
