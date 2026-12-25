import pytest
from django.test import override_settings

from django_core_micha.receipts import reader
from django_core_micha.receipts.consent import grant
from django_core_micha.receipts.errors import ReceiptError
from django_core_micha.ai_policy.tests.ai_config_support import store_config

from .test_receipts import fake_result, image_bytes, payload, user

pytestmark=pytest.mark.django_db

OPENAI_MODEL={"id":"managed-receipt-model","family":"openai","tier":"standard","efforts":["high"],"default_effort":"high"}
CLAUDE_MODEL={"id":"claude-receipt","family":"claude","tier":"standard","efforts":["high"],"default_effort":"high"}


def release(models,default,**providers):
    store_config(models=models,default_model=default,providers=providers or {"openai":"central"},prices={})


@pytest.fixture
def managed():
    release([OPENAI_MODEL],OPENAI_MODEL["id"])
    with override_settings(
        DCM_AI_POLICY_ENABLED=True,
        DCM_AI_POLICY_SOURCES={
            "central": {"credential_setting": "CENTRAL_RECEIPT_KEY"},
            "other": {"credential_setting": "OTHER_RECEIPT_KEY"},
            "claude-account": {"credential_setting": "CLAUDE_RECEIPT_KEY"},
        },
        DCM_RECEIPTS_PROVIDER="openai",
        DCM_RECEIPTS_MODEL="legacy-receipt-model",
        DCM_RECEIPTS_EFFORT="high",
        CENTRAL_RECEIPT_KEY="central-receipt-secret",
        OTHER_RECEIPT_KEY="other-receipt-secret",
        CLAUDE_RECEIPT_KEY="claude-receipt-secret",
        OPENAI_API_KEY="legacy-secret",
    ):
        yield


def test_managed_receipt_dispatch_requires_consent_and_disclosure(managed, monkeypatch):
    calls = []
    monkeypatch.setattr(reader, "extract_document", lambda *args, **kwargs: calls.append(True) or fake_result(payload()))
    account = user()
    with pytest.raises(ReceiptError, match="consent_required"):
        reader.read_receipts(account, image_bytes())
    assert calls == []
    grant(account)
    assert reader.read_receipts(account, image_bytes())[0]["merchant"] == "Cafe"
    assert calls == [True]
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=["anthropic"]):
        with pytest.raises(ReceiptError, match="consent_required"):  # the openai-only consent does not cover anthropic
            reader.read_receipts(account, image_bytes())
        assert calls == [True]
        grant(account)  # now covers anthropic, but no released anthropic model is eligible
        with pytest.raises(ReceiptError, match="provider_unavailable"):
            reader.read_receipts(account, image_bytes())
    assert calls == [True]


def test_managed_workload_refuses_an_invalid_disclosed_list(managed):
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=[]):
        with pytest.raises(ReceiptError, match="provider_unavailable"):
            reader._managed_workload(user(), "low")


def test_managed_reader_dispatches_default_model_with_account_credential(managed, monkeypatch):
    calls=[]

    def fake_extract(request,**kwargs):
        calls.append((request,kwargs))
        return fake_result(payload())

    monkeypatch.setattr(reader,"extract_document",fake_extract)
    account=user();grant(account)

    assert reader.read_receipts(account,image_bytes())[0]["merchant"]=="Cafe"
    request,kwargs=calls[0]
    assert kwargs=={"provider":"openai","api_key":"central-receipt-secret","model":"managed-receipt-model",
        "user_id":account.pk,"purpose":"receipts"}
    assert request.effort == "high"

    release([{**OPENAI_MODEL,"id":"other-receipt-model"}],"other-receipt-model",openai="other")
    reader.read_receipts(account, image_bytes())
    assert calls[-1][1] == {
        "provider": "openai", "api_key": "other-receipt-secret",
        "model": "other-receipt-model", "user_id": account.pk, "purpose": "receipts",
    }


def test_managed_reader_refuses_incompatible_effort(managed, monkeypatch):
    from unittest.mock import Mock

    extract = Mock()
    monkeypatch.setattr(reader, "extract_document", extract)
    account = user()
    grant(account)

    with override_settings(DCM_RECEIPTS_EFFORT="low"):
        with pytest.raises(ReceiptError, match="provider_unavailable"):
            reader.read_receipts(account, image_bytes())

    extract.assert_not_called()


def test_missing_account_credential_refuses_before_provider_dispatch(managed,monkeypatch):
    calls=[]
    monkeypatch.setattr(reader,"extract_document",lambda *args,**kwargs:calls.append(kwargs))
    with override_settings(CENTRAL_RECEIPT_KEY=""):
        account=user();grant(account)
        with pytest.raises(ReceiptError) as exc:
            reader.read_receipts(account,image_bytes())
    assert exc.value.code=="provider_unavailable" and calls==[]


def test_consent_refusal_precedes_managed_provider_dispatch(managed,monkeypatch):
    calls=[]
    monkeypatch.setattr(reader,"extract_document",lambda *args,**kwargs:calls.append(kwargs))
    with pytest.raises(ReceiptError) as exc:
        reader.read_receipts(user(),image_bytes())
    assert exc.value.code=="consent_required" and calls==[]


def test_unenrolled_reader_keeps_legacy_provider_and_model(monkeypatch):
    calls=[]

    def fake_extract(request,**kwargs):
        calls.append((request,kwargs))
        return fake_result(payload())

    monkeypatch.setattr(reader,"extract_document",fake_extract)
    with override_settings(
        DCM_AI_POLICY_ENABLED=False,
        DCM_RECEIPTS_PROVIDER="anthropic",
        DCM_RECEIPTS_MODEL="legacy-receipt-model",
        DCM_RECEIPTS_EFFORT="high",
        ANTHROPIC_API_KEY="legacy-anthropic-secret",
    ):
        account=user();grant(account)
        reader.read_receipts(account,image_bytes())
    request,kwargs=calls[0]
    assert kwargs=={"provider":"anthropic","api_key":"legacy-anthropic-secret",
        "model":"legacy-receipt-model","user_id":account.pk,"purpose":"receipts"}
    assert request.effort=="high"


def test_disclosed_second_provider_receives_released_route(managed, monkeypatch):
    calls = []
    monkeypatch.setattr(reader, "extract_document", lambda request, **kwargs: calls.append(kwargs) or fake_result(payload()))
    release([CLAUDE_MODEL], CLAUDE_MODEL["id"], claude="claude-account")
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=["openai", "anthropic"]):
        account = user(); grant(account)
        reader.read_receipts(account, image_bytes())
    assert calls == [{"provider": "anthropic", "api_key": "claude-receipt-secret",
        "model": "claude-receipt", "user_id": account.pk, "purpose": "receipts"}]


def test_a_released_model_of_an_undisclosed_family_is_not_used(managed, monkeypatch):
    from unittest.mock import Mock
    extract = Mock()
    monkeypatch.setattr(reader, "extract_document", extract)
    release([CLAUDE_MODEL], CLAUDE_MODEL["id"], claude="claude-account")
    account = user(); grant(account)
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=["openai"]):
        with pytest.raises(ReceiptError, match="provider_unavailable"):
            reader.read_receipts(account, image_bytes())
    extract.assert_not_called()


@pytest.mark.parametrize("provider,expected", [("openai", "openai_api"), ("anthropic", "anthropic_api")])
def test_unset_disclosure_limits_eligible_drivers(managed, monkeypatch, provider, expected):
    from types import SimpleNamespace
    def resolve(user, *, eligible, **kwargs):
        assert [driver for driver in ("openai_api", "anthropic_api") if eligible(user, {"driver": driver})] == [expected]
        return SimpleNamespace(driver=expected)
    monkeypatch.setattr(reader, "resolve_workload", resolve)
    with override_settings(DCM_RECEIPTS_PROVIDER=provider):
        assert reader._managed_workload(user(), "high").driver == expected


@pytest.mark.parametrize("case", ["undeclared", "unknown", "unavailable"])
def test_disclosure_failures_prevent_dispatch(managed, monkeypatch, case):
    from types import SimpleNamespace
    from unittest.mock import Mock
    extract = Mock()
    monkeypatch.setattr(reader, "extract_document", extract)
    if case == "undeclared":
        monkeypatch.setattr(reader, "resolve_workload", lambda *args, **kwargs: SimpleNamespace(driver="anthropic_api"))
    elif case == "unavailable":
        def unavailable(*args, **kwargs):
            raise ValueError("unavailable")
        monkeypatch.setattr(reader, "resolve_workload", unavailable)
    providers = ["openai", "unknown"] if case == "unknown" else ["openai"]
    expected = "consent_required" if case == "unknown" else "provider_unavailable"  # an invalid list counts as no consent
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=providers):
        account = user(); grant(account)
        with pytest.raises(ReceiptError, match=expected):
            reader.read_receipts(account, image_bytes())
    extract.assert_not_called()


@pytest.mark.parametrize("providers", [[], "openai", None, ["openai", 5]])
def test_invalid_disclosure_prevents_dispatch(managed, monkeypatch, providers):
    from unittest.mock import Mock

    extract = Mock()
    monkeypatch.setattr(reader, "extract_document", extract)
    account = user(); grant(account)
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=providers):
        with pytest.raises(ReceiptError, match="consent_required"):
            reader.read_receipts(account, image_bytes())
    extract.assert_not_called()


def test_two_disclosed_providers_still_require_consent(managed, monkeypatch):
    from unittest.mock import Mock
    extract = Mock()
    monkeypatch.setattr(reader, "extract_document", extract)
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=["openai", "anthropic"]):
        with pytest.raises(ReceiptError, match="consent_required"):
            reader.read_receipts(user(), image_bytes())
    extract.assert_not_called()


@pytest.mark.parametrize(
    "provider,default,disclosed,expected_dispatch",
    [
        ("openai", "claude", None, "openai"),
        ("anthropic", "claude", None, "anthropic"),
        ("openai", "claude", ["openai", "anthropic"], "anthropic"),
        ("openai", "openai", ["openai", "anthropic"], "openai"),
        ("openai", "claude", ["openai"], "openai"),
    ],
)
def test_real_resolver_routes_only_to_disclosed_providers(
    managed, monkeypatch, provider, default, disclosed, expected_dispatch
):
    from unittest.mock import Mock

    ids = {"openai": OPENAI_MODEL["id"], "claude": CLAUDE_MODEL["id"]}
    release([OPENAI_MODEL, CLAUDE_MODEL], ids[default], openai="central", claude="claude-account")
    extract = Mock(return_value=fake_result(payload()))
    monkeypatch.setattr(reader, "extract_document", extract)
    account = user()

    with override_settings(DCM_RECEIPTS_PROVIDER=provider):
        if disclosed is None:
            assert not hasattr(reader.settings, "DCM_RECEIPTS_DISCLOSED_PROVIDERS")
            grant(account)
            reader.read_receipts(account, image_bytes())
        else:
            with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=disclosed):
                grant(account)
                reader.read_receipts(account, image_bytes())

    extract.assert_called_once()
    assert extract.call_args.kwargs == {
        "provider": expected_dispatch,
        "api_key": "central-receipt-secret" if expected_dispatch == "openai" else "claude-receipt-secret",
        "model": OPENAI_MODEL["id"] if expected_dispatch == "openai" else CLAUDE_MODEL["id"],
        "user_id": account.pk,
        "purpose": "receipts",
    }


@pytest.mark.parametrize("default,expected", [
    ("claude-first", "openai-second"),   # a default of an undisclosed family: the first disclosed model in state order
    ("openai-third", "openai-third"),    # a default of a disclosed family wins over the state's order
    ("openai-second", "openai-second"),
])
def test_receipts_use_the_default_or_first_released_model_of_a_disclosed_family(managed, monkeypatch, default, expected):
    from unittest.mock import Mock

    models = [{**CLAUDE_MODEL, "id": "claude-first"}, {**OPENAI_MODEL, "id": "openai-second"},
              {**OPENAI_MODEL, "id": "openai-third"}]
    release(models, default, openai="central", claude="claude-account")
    extract = Mock(return_value=fake_result(payload()))
    monkeypatch.setattr(reader, "extract_document", extract)
    account = user(); grant(account)
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=["openai"]):
        reader.read_receipts(account, image_bytes())
    assert extract.call_args.kwargs["model"] == expected
    assert extract.call_args.kwargs["provider"] == "openai"


def test_real_two_provider_route_still_requires_consent(managed, monkeypatch):
    from unittest.mock import Mock

    release([OPENAI_MODEL, CLAUDE_MODEL], CLAUDE_MODEL["id"], openai="central", claude="claude-account")
    extract = Mock()
    monkeypatch.setattr(reader, "extract_document", extract)

    with override_settings(
        DCM_RECEIPTS_PROVIDER="openai",
        DCM_RECEIPTS_DISCLOSED_PROVIDERS=["openai", "anthropic"],
    ):
        with pytest.raises(ReceiptError, match="consent_required"):
            reader.read_receipts(user(), image_bytes())

    extract.assert_not_called()
