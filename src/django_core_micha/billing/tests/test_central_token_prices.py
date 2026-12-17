from copy import deepcopy
from decimal import Decimal
from io import StringIO
import hashlib
import json
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from django_core_micha.ai_prices import (
    get_price_table, price_audio_usage, price_usage, price_usage_with_basis,
)
from django_core_micha.ai_policy.transport import CostPolicyMissing
from django_core_micha.billing.central_token_prices import PATH, snapshot_scope, sync
from django_core_micha.billing.fx import accept_fx_snapshot
from django_core_micha.billing.metering import reserve_ai_cost
from django_core_micha.billing.metering_prices import pin_duration_tariff, pin_tariff
from django_core_micha.billing.metering_settlement import settle_ai_reservation
from django_core_micha.billing.models import CentralTokenPricePolicy
from django_core_micha.billing.services import grant_tokens, record_ai_call, settle_ai_usage

pytestmark = pytest.mark.django_db
MODEL = "claude-haiku-5-5"


@pytest.fixture(autouse=True)
def enrolled(settings):
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_AI_POLICY_APP_ID = "test-app"
    settings.DCM_BILLING_APP = "test-app"
    settings.DCM_AI_POLICY_BASE_URL = ""
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = ""


def data():
    return {"monthly_limit_chf": None, "request_limit_chf": None, "warning_threshold_chf": None,
            "tariffs": [{"model": MODEL, "revision": 2, "currency": "USD",
                         "input_per_million": "3", "output_per_million": "7",
                         "cache_read_per_million": "1", "cache_write_per_million": "5"}]}


def envelope(payload=None, revision=5):
    payload = data() if payload is None else payload
    identity = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=True, allow_nan=False).encode("utf-8")).hexdigest()
    return {"app_id": "test-app", "revision": revision, "identity": identity, "data": payload}


def transport(response):
    return Mock(_request=Mock(return_value=response))


def stored():
    return CentralTokenPricePolicy.objects.values().get(pk=1)


def test_command_imports_valid_policy_and_sends_last_accepted_revision():
    response = envelope()
    client = transport(response)
    output = StringIO()
    with patch("django_core_micha.billing.central_token_prices.EnrollmentTransport", return_value=client):
        call_command("sync_ai_prices", stdout=output)
    assert "policy revision 5" in output.getvalue()
    assert client._request.call_args.args == ("GET", PATH + "?revision=0&identity=")
    snapshot = stored()
    assert snapshot["data"] == response["data"]
    assert snapshot["identity"] == response["identity"]
    sync(client)
    query = parse_qs(urlsplit(client._request.call_args.args[1]).query)
    assert query == {"revision": ["5"], "identity": [response["identity"]]}
    assert stored() == snapshot


@pytest.mark.parametrize("case", [
    "lower_policy_revision", "wrong_app", "wrong_identity", "equal_revision_conflict",
    "non_usd", "negative", "missing_input", "missing_output", "changed_price",
    "changed_cache", "lower_tariff_revision", "duplicate", "tiers", "nan", "boolean",
    "null_cache", "fractional_revision", "missing_data", "invalid_second_row",
])
def test_invalid_publication_retains_entire_snapshot(case):
    sync(transport(envelope()))
    before = stored()
    payload = deepcopy(before["data"])
    row = payload["tariffs"][0]
    revision = 6
    if case == "lower_policy_revision": revision = 4
    elif case == "equal_revision_conflict":
        revision = 5
        payload["monthly_limit_chf"] = "1"
    elif case == "non_usd": row["currency"] = "EUR"
    elif case == "negative": row["input_per_million"] = "-1"
    elif case == "missing_input": del row["input_per_million"]
    elif case == "missing_output": del row["output_per_million"]
    elif case == "changed_price": row["input_per_million"] = "4"
    elif case == "changed_cache": row["cache_read_per_million"] = "2"
    elif case == "lower_tariff_revision": row["revision"] = 1
    elif case == "duplicate": payload["tariffs"].append(deepcopy(row))
    elif case == "tiers": row["tiers"] = []
    elif case == "nan": row["output_per_million"] = "NaN"
    elif case == "boolean": row["output_per_million"] = True
    elif case == "null_cache": row["cache_read_per_million"] = None
    elif case == "fractional_revision": row["revision"] = 2.5
    elif case == "missing_data": payload = None
    elif case == "invalid_second_row":
        payload["tariffs"].append({**row, "model": "another", "output_per_million": "-2"})
    response = envelope(payload, revision)
    if case == "missing_data": response["data"] = None
    elif case == "wrong_app": response["app_id"] = "other-app"
    elif case == "wrong_identity": response["identity"] = "0" * 64
    with pytest.raises(ValueError):
        sync(transport(response))
    assert stored() == before
    assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 30


def test_transport_refusal_is_sanitized_and_keeps_snapshot():
    sync(transport(envelope()))
    before = stored()
    # Synthetic marker proves transport detail is never exposed by the command.
    client = Mock(_request=Mock(side_effect=RuntimeError("private-transport-detail")))
    with patch("django_core_micha.billing.central_token_prices.EnrollmentTransport", return_value=client):
        with pytest.raises(CommandError, match="^Central AI token prices could not be imported.$") as exc:
            call_command("sync_ai_prices")
    assert "private-transport-detail" not in str(exc.value)
    assert exc.value.__suppress_context__
    assert stored() == before


def test_missing_cost_policy_ends_successfully_and_keeps_snapshot():
    sync(transport(envelope()))
    before = stored()
    client = Mock(_request=Mock(side_effect=CostPolicyMissing("cost_policy_missing")))
    output = StringIO()
    with patch("django_core_micha.billing.central_token_prices.EnrollmentTransport", return_value=client):
        call_command("sync_ai_prices", stdout=output)
    assert output.getvalue() == "No central AI cost policy is published for this app yet.\n"
    assert client._request.call_args.args == ("GET", PATH + f"?revision=5&identity={before['identity']}")
    assert stored() == before
    assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 30


def test_missing_cost_policy_without_snapshot_creates_none():
    client = Mock(_request=Mock(side_effect=CostPolicyMissing("cost_policy_missing")))
    output = StringIO()
    with patch("django_core_micha.billing.central_token_prices.EnrollmentTransport", return_value=client):
        call_command("sync_ai_prices", stdout=output)
    assert "No central AI cost policy is published" in output.getvalue()
    assert not CentralTokenPricePolicy.objects.exists()


def test_generic_transport_failure_still_fails_the_command():
    sync(transport(envelope()))
    before = stored()
    client = Mock(_request=Mock(side_effect=RuntimeError("policy_transport_error")))
    with patch("django_core_micha.billing.central_token_prices.EnrollmentTransport", return_value=client):
        with pytest.raises(CommandError, match="^Central AI token prices could not be imported.$"):
            call_command("sync_ai_prices")
    assert stored() == before


def test_removed_models_keep_revision_history_and_valid_price_changes_apply():
    sync(transport(envelope()))
    sync(transport(envelope({"tariffs": []}, revision=6)))
    before = stored()
    payload = data()
    payload["tariffs"][0].update(revision=1)
    with pytest.raises(ValueError): sync(transport(envelope(payload, revision=7)))
    payload["tariffs"][0].update(revision=2, input_per_million="4")
    with pytest.raises(ValueError): sync(transport(envelope(payload, revision=7)))
    assert stored() == before
    payload["tariffs"][0]["revision"] = 3
    sync(transport(envelope(payload, revision=7)))
    assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 40


def test_central_price_includes_cache_rates_and_never_builtin_tiers():
    sync(transport(envelope()))
    counts = dict(input_tokens=200001, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4)
    assert price_usage(MODEL, **counts) == 600040
    assert pin_tariff(MODEL)["rates"]["tiers"] == []
    assert pin_tariff(MODEL)["rates"]["cache_read"] == "1"
    payload = data()
    row = payload["tariffs"][0]
    row["revision"] = 3
    del row["cache_read_per_million"], row["cache_write_per_million"]
    sync(transport(envelope(payload, revision=6)))
    assert price_usage(MODEL, input_tokens=0, output_tokens=0, cache_read_tokens=1, cache_write_tokens=1) == 6
    assert pin_tariff(MODEL)["rates"]["cache_write"] == "3"


def test_builtin_fallback_without_snapshot_and_for_unlisted_model():
    counts = dict(input_tokens=100, output_tokens=10)
    assert price_usage(MODEL, **counts) == 15
    before = pin_tariff("gpt-6-astra")
    sync(transport(envelope()))
    assert price_usage("gpt-6-astra", **counts) == 1500
    assert pin_tariff("gpt-6-astra") == before
    assert before["rates"]["price_basis"] == {"source": "built_in"}
    row = record_ai_call(user=None, provider="test", model="gpt-6-astra", purpose="test", reference="fallback", **counts)
    assert row.price_basis == {"source": "built_in"}
    row.price_basis = {}  # Existing records predate the additive basis field.
    row.save(update_fields=("price_basis",))
    replay = record_ai_call(user=None, provider="test", model="gpt-6-astra", purpose="test", reference="fallback", **counts)
    assert replay.pk == row.pk and replay.price_basis == {}


def test_non_enrolled_app_ignores_snapshot_without_database_reads(settings, django_assert_num_queries):
    sync(transport(envelope()))
    settings.DCM_AI_POLICY_ENABLED = False
    with django_assert_num_queries(0):
        assert price_usage(MODEL, input_tokens=100, output_tokens=10) == 15
        assert not pin_tariff(MODEL)["tariff_version"].startswith("central:")
    with pytest.raises(ValueError): sync(transport(envelope()))


def test_other_app_snapshot_cannot_supply_prices(settings):
    sync(transport(envelope()))
    settings.DCM_AI_POLICY_APP_ID = settings.DCM_BILLING_APP = "other-app"
    assert price_usage(MODEL, input_tokens=100, output_tokens=10) == 15
    response = envelope(revision=6)
    response["app_id"] = "other-app"
    before = stored()
    with pytest.raises(ValueError): sync(transport(response))
    assert stored() == before


def test_wrapper_keeps_dynamic_audio_routes_and_live_central_tokens(settings):
    class SpeechPriceTable(dict):
        def get(self, key, default=None):
            if key == "speech":
                return {"unit": "audio_second", "price_per_audio_second": "0.01", "version": "speech-v1"}
            return super().get(key, default)

    table = SpeechPriceTable(get_price_table())
    settings.AI_MODEL_PRICES_USD_PER_MILLION = table
    sync(transport(envelope()))
    assert get_price_table() is table
    assert price_audio_usage("speech", "2") == 20000
    assert pin_duration_tariff("speech")["tariff_version"] == "speech-v1"
    assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 30
    payload = data()
    payload["tariffs"][0].update(revision=3, input_per_million="4")
    sync(transport(envelope(payload, revision=6)))
    assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 40
    assert price_usage("gpt-6-astra", input_tokens=10, output_tokens=0) == 100
    assert price_audio_usage("speech", "2") == 20000
    with pytest.raises(ValueError, match="unit_mismatch"):
        price_usage("speech", input_tokens=1, output_tokens=0)


def test_usage_records_and_settlement_retain_central_basis_after_refresh():
    response = envelope()
    sync(transport(response))
    basis = {"source": "central", "policy_revision": 5, "tariff_revision": 2,
             "policy_identity": response["identity"]}
    counts = dict(input_tokens=10, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4)
    assert price_usage_with_basis(MODEL, **counts) == (67, basis)
    row = record_ai_call(user=None, provider="test", model=MODEL, purpose="test", **counts)
    row.refresh_from_db()
    assert row.cost_usd_micros == 67 and row.price_basis == basis
    user = get_user_model().objects.create_user(username="central-token-meter")
    grant_tokens(user, 2, reference="initial", purpose="test")
    now = timezone.now()
    accept_fx_snapshot({"provider": "test", "base": "USD", "quote_date": now.date().isoformat(),
        "published_at": now.isoformat(), "effective_at": now.isoformat(), "revision": 1,
        "rates": {"CHF": "0.9", "EUR": "0.8"}}, now=now)
    hold = reserve_ai_cost(user, reference="central", purpose="test", model=MODEL,
        max_input_tokens=100, max_output_tokens=100, now=now)
    payload = data()
    payload["tariffs"][0].update(revision=3, input_per_million="4")
    sync(transport(envelope(payload, revision=6)))
    settled = settle_ai_reservation(user, "central", **counts, now=now)
    assert Decimal(settled.source_amount) == Decimal("0.000067")
    assert settled.reservation.pinned_rates["price_basis"] == basis
    assert settled.reservation.tariff_version == f"central:5:2:{response['identity'][:16]}"
    assert hold.pk == settled.reservation_id


def test_reference_replay_retains_recorded_cost_after_central_refresh():
    sync(transport(envelope()))
    call = dict(user=None, provider="test", model=MODEL, purpose="test", reference="replay",
                input_tokens=10, output_tokens=2)
    row = record_ai_call(**call)
    original_basis = row.price_basis
    payload = data()
    payload["tariffs"][0].update(revision=3, input_per_million="4")
    sync(transport(envelope(payload, revision=6)))
    replay = record_ai_call(**call)
    assert replay.pk == row.pk
    row.refresh_from_db()
    assert replay.cost_usd_micros == row.cost_usd_micros == 44
    assert replay.price_basis == row.price_basis == original_basis
    # A different snapshot permits a price difference, never different usage.
    assert record_ai_call(**{**call, "input_tokens": 11}) is None


def test_reference_replay_refuses_different_cost_with_unchanged_central_basis():
    sync(transport(envelope()))
    call = dict(user=None, provider="test", model=MODEL, purpose="test", reference="same-basis",
                input_tokens=10, output_tokens=2, extra_cost_usd_micros=11)
    row = record_ai_call(**call)
    assert record_ai_call(**call).pk == row.pk
    assert record_ai_call(**{**call, "extra_cost_usd_micros": 12}) is None
    row.refresh_from_db()
    assert row.cost_usd_micros == 55


def test_catalogue_computation_reads_snapshot_once_and_scope_does_not_cache_outside():
    from django_core_micha.assistant.views import _shape

    payload = data()
    payload["tariffs"].append({**payload["tariffs"][0], "model": "gpt-6-astra"})
    sync(transport(envelope(payload)))
    rows = [{"driver": "openai_api", "model": model, "billing": "usage",
             "efforts": ["low", "medium", "high", "max"]} for model in (MODEL, "gpt-6-astra")]
    with patch("django_core_micha.assistant.views._catalogue_hook", return_value=lambda user, cost: cost), \
            patch("django_core_micha.assistant.views._average_cost", return_value=0), \
            patch("django_core_micha.assistant.execution.model_supports_execution", return_value=False):
        with CaptureQueriesContext(connection) as queries:
            shaped = _shape(Mock(user=None), rows, 10)
    assert len(shaped) == 2
    assert all(row["estimate"]["medium"] == {"min": 2830, "max": 11230, "unit": "tokens"}
               for row in shaped)
    assert len(queries) == 1
    assert "SELECT" in queries[0]["sql"]
    assert CentralTokenPricePolicy._meta.db_table in queries[0]["sql"]
    # Nested scopes share the snapshot, and reset even when the computation raises.
    with pytest.raises(RuntimeError), snapshot_scope():
        payload["tariffs"][0].update(revision=3, input_per_million="4")
        sync(transport(envelope(payload, revision=6)))
        with CaptureQueriesContext(connection) as queries, snapshot_scope():
            assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 30
        assert len(queries) == 0
        raise RuntimeError("end computation")
    with CaptureQueriesContext(connection) as queries:
        assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 40
        assert price_usage(MODEL, input_tokens=10, output_tokens=0) == 40
    assert len(queries) == 2


@pytest.mark.parametrize("refresh", [False, True])
@pytest.mark.parametrize("stored_cost", [False, True])
def test_chat_usage_settlement_uses_recorded_total_and_basis(settings, refresh, stored_cost):
    from django_core_micha.assistant.models import AssistantChat, AssistantTurn

    sync(transport(envelope()))
    user = get_user_model().objects.create_user(username="central-chat-meter")
    chat = AssistantChat.objects.create(owner=user)
    turn = AssistantTurn.objects.create(chat=chat, sender=user, sequence=1, user_text="Test",
        model=MODEL, source_id="test-source", usage={"execution_usd_micros": 11})
    settings.DCM_ASSISTANT_USAGE_HOOK = None
    counts = dict(input_tokens=10, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4)
    row = record_ai_call(user=user, provider="test", model=MODEL, purpose="chat",
        reference=str(turn.pk), source_id=turn.source_id, extra_cost_usd_micros=11, **counts)
    assert row.settlement_status == "pending"
    assert row.cost_usd_micros == 78
    original_basis = row.price_basis
    if not stored_cost:
        row.cost_usd_micros = None
        row.save(update_fields=("cost_usd_micros",))
    if refresh:
        payload = data()
        payload["tariffs"][0].update(revision=3, input_per_million="4")
        sync(transport(envelope(payload, revision=6)))
    hook = Mock()
    settings.DCM_ASSISTANT_USAGE_HOOK = hook
    assert settle_ai_usage(row.pk)
    row.refresh_from_db()
    turn.refresh_from_db()
    expected_cost, expected_basis = ((78, original_basis) if stored_cost else
        (price_usage(MODEL, **counts) + 11, price_usage_with_basis(MODEL, **counts)[1]))
    assert row.settlement_status == "settled"
    assert row.cost_usd_micros == (78 if stored_cost else None)
    assert row.price_basis == original_basis
    assert turn.usage_reported
    assert turn.usage == {**counts, "execution_usd_micros": 11,
                          "cost_usd_micros": expected_cost, "price_basis": expected_basis}
    hook.assert_called_once_with(chat, user, turn, {"kind": "reply", **turn.usage})
    assert settle_ai_usage(row.pk)
    assert hook.call_count == 1
