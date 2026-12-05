import copy
from io import BytesIO

import pytest
from django.db import transaction
from django.test import override_settings

from django_core_micha.ai_policy.policy import (
    PolicyError, apply_policy, operator_chat_route, policy_dict, refresh_policy, validate_policy,
)
from django_core_micha.ai_policy.transport import EnrollmentTransport
from tests.test_ai_policy import managed_settings, operator_policy, policy
from tests.test_operator_policy_regressions import Transport

pytestmark = pytest.mark.django_db


def v2(revision=1, route=True):
    payload = operator_policy(revision)
    payload["operator_route"] = {"contract_version": 2, "route": (
        {"source_id": "acct-b", "model_id": "same", "provider": "openai", "family": "sol"}
        if route else None)}
    return payload


def test_round_trip_separate_source_and_ordinary_default(managed_settings):
    with managed_settings:
        payload = v2(5)
        assert apply_policy(payload)
        assert policy_dict()["operator_route"] == payload["operator_route"]
        assert operator_chat_route() == {**payload["operator_route"]["route"], "revision": 5, "contract_version": 2}
        assert policy_dict()["standard"] == payload["standard"]
        assert policy_dict()["families"][0]["source_id"] == "acct-a"
        assert policy_dict()["default_family"] == payload["default_family"]
        assert not apply_policy(payload)
        assert apply_policy(v2(6, False))
        assert operator_chat_route() is None


@pytest.mark.parametrize("field,value", [
    ("source_id", "missing"), ("model_id", "missing"), ("provider", "claude"),
    ("family", "unknown"), ("source_id", ""), ("model_id", ""),
])
def test_invalid_route_fields(managed_settings, field, value):
    with managed_settings:
        payload = v2()
        payload["operator_route"]["route"][field] = value
        with pytest.raises(PolicyError, match="invalid_operator_route"):
            validate_policy(payload)


@pytest.mark.parametrize("config", [
    {"driver": "anthropic_api"}, {"driver": "openai_api", "enabled": False},
    {"driver": "openai_api", "eligible": False}, "credential",
])
def test_invalid_source_configuration(managed_settings, config):
    with managed_settings:
        from django.conf import settings
        sources = copy.deepcopy(settings.DCM_AI_POLICY_SOURCES)
        sources["acct-b"] = config
        with override_settings(DCM_AI_POLICY_SOURCES=sources):
            with pytest.raises(PolicyError, match="invalid_operator_route"):
                validate_policy(v2())


def test_contract_version_and_v1_regression(managed_settings):
    with managed_settings:
        payload = v2()
        payload["operator_route"]["contract_version"] = 3
        with pytest.raises(PolicyError, match="invalid_operator_contract"):
            validate_policy(payload)
        original = operator_policy()
        assert validate_policy(original).operator_route == original["operator_route"]
        invalid = operator_policy()
        invalid["operator_route"]["route"]["source_id"] = "acct-b"
        with pytest.raises(PolicyError, match="invalid_operator_route"):
            validate_policy(invalid)
        apply_policy(original)
        assert operator_chat_route() == {**original["operator_route"]["route"], "revision": 1, "contract_version": 1}


def test_revision_conflict_stale_and_active_version_change(managed_settings):
    with managed_settings:
        apply_policy(v2(4))
        assert not apply_policy(v2(3))
        with pytest.raises(PolicyError, match="conflicting_revision"):
            apply_policy(v2(4, False))
        with pytest.raises(PolicyError, match="invalid_operator_contract"):
            apply_policy(policy(5))
        assert operator_chat_route()["revision"] == 4
        assert apply_policy(operator_policy(5))
        assert operator_chat_route()["contract_version"] == 1
        apply_policy(operator_policy(6, False))
        assert operator_chat_route() is None
        assert apply_policy(operator_policy(7))


def test_ack_after_commit_and_rollback(managed_settings, django_capture_on_commit_callbacks):
    with managed_settings:
        transport = Transport(v2(7))
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
            assert transport.calls == []
        assert transport.calls == [(7, {"operator_contract_version": 2})]
        transport.calls.clear()
        with django_capture_on_commit_callbacks(execute=True):
            with pytest.raises(RuntimeError):
                with transaction.atomic():
                    transport.payload = v2(8)
                    refresh_policy(transport=transport, force=True)
                    raise RuntimeError("rollback")
        assert transport.calls == []
        assert operator_chat_route()["revision"] == 7


def test_capability_header():
    class Opener:
        def open(self, request, timeout):
            self.request = request
            return BytesIO(b"{}")

    opener = Opener()
    with override_settings(DCM_AI_POLICY_BASE_URL="https://example.test", DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="test"):
        EnrollmentTransport(opener=opener).get()
    assert opener.request.get_header("X-dcm-operator-route-versions") == "1,2"


@pytest.mark.parametrize("mutation", ["missing_model", "missing_source", "extra", "non_string"])
def test_invalid_v2_route_shape(managed_settings, mutation):
    with managed_settings:
        payload = v2()
        route = payload["operator_route"]["route"]
        if mutation == "missing_model":
            del route["model_id"]
        elif mutation == "missing_source":
            del route["source_id"]
        elif mutation == "extra":
            route["extra"] = "value"
        else:
            route["model_id"] = 42
        with pytest.raises(PolicyError, match="invalid_operator_route"):
            validate_policy(payload)
