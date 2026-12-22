"""Every extraction call passes ``ai_policy.ai_guard``: reserve, then settle or release, once per reference."""

import pytest

from django_core_micha.ai_policy import ai_guard
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.billing.services import debit_tokens, grant_tokens, token_balance
from django_core_micha.billing.team_service import bind
from django_core_micha.billing.tests.purchase_support import TEAM_CATALOGUE, setup_central
from django_core_micha.billing.tests.team_support import join, paid_team, person
from django_core_micha.extraction import service
from django_core_micha.extraction.errors import REQUEST_FAILED, DocumentExtractionError, ExtractionDenied
from django_core_micha.extraction.service import extract_document
from django_core_micha.ai_policy.tests.ai_config_support import store_config
from tests.test_extraction import _anthropic_client, _openai_client, _request

pytestmark = pytest.mark.django_db

CALL = {"provider": "openai", "api_key": "key", "model": "m-std"}


@pytest.fixture
def account(django_user_model):
    store_config()
    return django_user_model.objects.create_user("extractor")


@pytest.fixture
def guard_calls(monkeypatch):
    calls = []
    for name in ("reserve", "settle", "release"):
        real = getattr(ai_guard, name)

        def spy(*args, _name=name, _real=real, **kwargs):
            calls.append((_name, args[1:] if _name == "reserve" else args, kwargs))
            return _real(*args, **kwargs)

        monkeypatch.setattr(ai_guard, name, spy)
    return calls


def test_a_successful_call_reserves_and_settles_once_per_reference(account, guard_calls):
    client = _openai_client()
    extract_document(_request(), user_id=account.pk, client=client, reference="extraction:one", **CALL)
    assert len(client.responses.calls) == 1
    assert [name for name, *_ in guard_calls] == ["reserve", "settle"]
    assert guard_calls[0][2]["reference"] == "extraction:one" and guard_calls[0][2]["purpose"] == "extraction"
    assert guard_calls[1][1] == ("extraction:one",)
    row = AIGuardReservation.objects.get(reference="extraction:one")
    assert row.status == "settled" and row.usage_estimated is False
    assert (row.usage["input_tokens"], row.usage["output_tokens"]) == (10, 5)


@pytest.mark.parametrize("provider,fake_client", [("openai", _openai_client), ("anthropic", _anthropic_client)])
@pytest.mark.parametrize("case,mode,fallback", [
    ("member", "pool", False), ("short_pool", "tokens", True), ("outsider", "tokens", False)])
def test_the_team_pool_of_the_project_pays_an_extraction(case, mode, fallback, provider, fake_client, monkeypatch,
                                                         settings, tmp_path):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    team = paid_team(central, person("payer"))
    bind(team, team.payer, "project-1")
    user = person("caller")
    grant_tokens(user, 100, reference="own-caller", purpose="test")
    if case != "outsider":
        join(team, user)
    if case == "short_pool":
        debit_tokens(team, token_balance(team), purpose="use", reference="drain")

    result = extract_document(_request(), user_id=user.pk, client=fake_client(), team="project-1",
                              **{**CALL, "provider": provider})

    row = AIGuardReservation.objects.get()
    assert (row.mode, row.pool_team_id, row.pool_fallback) == (mode, team.pk if mode == "pool" else None, fallback)
    assert result.pool_fallback is fallback


def test_each_call_uses_its_own_reference(account):
    for _ in range(2):
        extract_document(_request(), user_id=account.pk, client=_openai_client(), **CALL)
    references = list(AIGuardReservation.objects.values_list("reference", flat=True))
    assert len(references) == 2 and len(set(references)) == 2
    assert all(reference.startswith("extraction:") for reference in references)


def test_a_denial_makes_no_provider_call_and_carries_the_code(account):
    store_config(served=False)
    client = _openai_client()
    with pytest.raises(ExtractionDenied) as error:
        extract_document(_request(), user_id=account.pk, client=client, **CALL)
    assert error.value.code == "not_served"
    assert client.responses.calls == []
    assert not AIGuardReservation.objects.exists()


def test_a_failure_before_the_provider_call_releases_the_reservation(account, monkeypatch):
    def refuse(*args, **kwargs):
        raise DocumentExtractionError(REQUEST_FAILED, "not sent", 500)

    monkeypatch.setattr(service.openai_driver, "extract", refuse)
    with pytest.raises(DocumentExtractionError):
        extract_document(_request(), user_id=account.pk, reference="extraction:early", **CALL)
    assert AIGuardReservation.objects.get(reference="extraction:early").status == "released"


def test_a_failure_after_the_provider_call_settles_with_estimated_usage(account, monkeypatch):
    def fail_after_sending(*args, **kwargs):
        raise DocumentExtractionError(REQUEST_FAILED, "no answer", 502, provider_request_started=True)

    monkeypatch.setattr(service.openai_driver, "extract", fail_after_sending)
    with pytest.raises(DocumentExtractionError):
        extract_document(_request(), user_id=account.pk, reference="extraction:late", **CALL)
    row = AIGuardReservation.objects.get(reference="extraction:late")
    assert row.status == "settled" and row.usage_estimated is True
    assert row.usage["input_tokens"] > 0 and row.usage["output_tokens"] == _request().max_output_tokens


def test_a_reference_that_was_already_settled_is_refused_before_the_provider(account):
    extract_document(_request(), user_id=account.pk, client=_openai_client(), reference="extraction:twice", **CALL)
    client = _openai_client()
    with pytest.raises(ValueError, match="ai_guard_reference_reused"):
        extract_document(_request(), user_id=account.pk, client=client, reference="extraction:twice", **CALL)
    assert client.responses.calls == []


def test_a_reference_that_was_already_released_is_refused_before_the_provider(account, monkeypatch):
    def refuse(*args, **kwargs):
        raise DocumentExtractionError(REQUEST_FAILED, "not sent", 500)

    monkeypatch.setattr(service.openai_driver, "extract", refuse)
    with pytest.raises(DocumentExtractionError):
        extract_document(_request(), user_id=account.pk, reference="extraction:freed", **CALL)
    assert AIGuardReservation.objects.get(reference="extraction:freed").status == "released"
    client = _openai_client()
    monkeypatch.undo()
    with pytest.raises(ValueError, match="ai_guard_reference_released"):
        extract_document(_request(), user_id=account.pk, client=client, reference="extraction:freed", **CALL)
    assert client.responses.calls == []


def test_a_removed_source_id_option_is_refused(account):
    client = _openai_client()
    with pytest.raises(TypeError, match=r"'source_id'.*DCM-BILL-32"):
        extract_document(_request(), user_id=account.pk, client=client, source_id="acct-1", **CALL)
    with pytest.raises(TypeError, match=r"'managed_selection'.*DCM-BILL-27"):
        extract_document(_request(), user_id=account.pk, client=client, managed_selection=object(), **CALL)
    assert client.responses.calls == [] and not AIGuardReservation.objects.exists()


def test_a_successful_call_leaves_one_cost_record_with_the_reported_usage(account, monkeypatch):
    from django_core_micha.billing.models import AICostRecord
    from django_core_micha.extraction.types import ExtractionResult, TokenUsage

    usage = TokenUsage(input_tokens=100, output_tokens=40, total_tokens=167, cache_read_tokens=20,
                       cache_write_tokens=7)
    monkeypatch.setattr(service.openai_driver, "extract",
                        lambda *a, **k: ExtractionResult(raw_text="{}", raw_response=None, usage=usage))
    extract_document(_request(), user_id=account.pk, reference="extraction:costed", purpose="invoices", **CALL)
    record = AICostRecord.objects.get(reference="extraction:costed")
    assert AICostRecord.objects.filter(reference="extraction:costed").count() == 1
    assert (record.purpose, record.model, record.user_id) == ("invoices", "m-std", account.pk)
    assert (record.input_tokens, record.output_tokens, record.cache_read_tokens, record.cache_write_tokens) == (
        100, 40, 20, 7)
    assert record.usage_status == "reported"


def test_a_definitively_unbilled_client_error_releases_the_reservation(account, monkeypatch, guard_calls):
    def rejected(*args, **kwargs):
        raise DocumentExtractionError(REQUEST_FAILED, "bad request", 400, provider_request_started=True)

    monkeypatch.setattr(service.openai_driver, "extract", rejected)
    with pytest.raises(DocumentExtractionError):
        extract_document(_request(), user_id=account.pk, reference="extraction:rejected", **CALL)
    assert AIGuardReservation.objects.get(reference="extraction:rejected").status == "released"
    assert [name for name, *_ in guard_calls] == ["reserve", "release"]


def test_an_error_carrying_the_provider_response_settles_its_reported_usage(account, monkeypatch):
    from types import SimpleNamespace

    answer = SimpleNamespace(usage=SimpleNamespace(input_tokens=77, output_tokens=21))

    def truncated(*args, **kwargs):
        raise DocumentExtractionError(REQUEST_FAILED, "truncated", 502, response=answer,
                                      provider_request_started=True)

    monkeypatch.setattr(service.openai_driver, "extract", truncated)
    with pytest.raises(DocumentExtractionError):
        extract_document(_request(), user_id=account.pk, reference="extraction:cut", **CALL)
    row = AIGuardReservation.objects.get(reference="extraction:cut")
    assert row.status == "settled" and row.usage_estimated is False
    assert (row.usage["input_tokens"], row.usage["output_tokens"]) == (77, 21)


def test_the_reservation_exists_before_the_provider_is_called(account, monkeypatch):
    seen = []

    def spy(*args, **kwargs):
        seen.append(AIGuardReservation.objects.get(reference="extraction:order").status)
        return _real_driver(*args, **kwargs)

    _real_driver = service.openai_driver.extract
    monkeypatch.setattr(service.openai_driver, "extract", spy)
    extract_document(_request(), user_id=account.pk, client=_openai_client(), reference="extraction:order", **CALL)
    assert seen == ["reserved"]
    assert AIGuardReservation.objects.get(reference="extraction:order").status == "settled"


def test_without_stored_state_extraction_is_denied_not_served(account, settings):
    from django_core_micha.ai_policy.models import AIConfigState

    AIConfigState.objects.all().delete()
    settings.DCM_AI_POLICY_ENABLED = False
    client = _openai_client()
    with pytest.raises(ExtractionDenied) as error:
        extract_document(_request(), user_id=account.pk, client=client, **CALL)
    assert error.value.code == "not_served"
    assert client.responses.calls == [] and not AIGuardReservation.objects.exists()
