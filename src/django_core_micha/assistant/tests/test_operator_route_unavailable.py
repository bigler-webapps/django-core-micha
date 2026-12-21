from types import SimpleNamespace

import pytest

from django_core_micha.assistant import operator_route
from django_core_micha.assistant.operator_route import (
    OperatorRouteGrant, OperatorRouteUnavailable, recheck_operator_turn, resolve_operator_route,
)

USER = SimpleNamespace(pk=1)


def _turn(required):
    return SimpleNamespace(chat=SimpleNamespace(pk=1), effort=None, operator_route_required=required)


def test_no_operator_route_can_be_resolved():
    with pytest.raises(OperatorRouteUnavailable):
        resolve_operator_route(USER, OperatorRouteGrant(revision="r1"))


def test_a_turn_that_requires_the_route_fails_closed_with_and_without_a_grant(monkeypatch):
    monkeypatch.setattr(operator_route, "grant_for", lambda chat, user: None)
    with pytest.raises(OperatorRouteUnavailable):
        recheck_operator_turn(_turn(True), USER)
    monkeypatch.setattr(operator_route, "grant_for", lambda chat, user: OperatorRouteGrant(revision="r1"))
    with pytest.raises(OperatorRouteUnavailable):
        recheck_operator_turn(_turn(True), USER)


def test_a_turn_that_does_not_require_the_route_falls_back_to_the_ordinary_route(monkeypatch):
    monkeypatch.setattr(operator_route, "grant_for", lambda chat, user: None)
    assert recheck_operator_turn(_turn(False), USER) is None
    monkeypatch.setattr(operator_route, "grant_for",
                        lambda chat, user: OperatorRouteGrant(revision="r1", required=False))
    assert recheck_operator_turn(_turn(False), USER) is None
