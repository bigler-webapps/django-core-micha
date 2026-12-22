"""The free trial: tokens and features for its duration, once per account, without a central call."""
import json
from datetime import timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing import views
from django_core_micha.billing.effective import resolve_effective_billing
from django_core_micha.billing.models import TokenEntry, TrialActivation
from django_core_micha.billing.services import access_state, token_balance
from django_core_micha.billing.tests.purchase_support import (
    APP, PACKAGE, SUBSCRIPTION, make_user, setup_central, travel,
)
from django_core_micha.billing.trial import TrialError, activate_trial, trial_state

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


def test_activation_grants_tokens_and_features_for_the_duration(central, monkeypatch):
    user = make_user()
    before = timezone.now()
    activation = activate_trial(user)
    assert before + timedelta(days=7) <= activation.ends_at <= timezone.now() + timedelta(days=7)
    grant = TokenEntry.objects.get(account__user=user)
    assert (grant.amount, grant.expires_at) == (50, activation.ends_at)
    assert token_balance(user) == 50
    assert set(resolve_effective_billing(app=APP, user=user).features) == {"reports"}
    state = access_state(user)
    assert (state.status, state.source, state.ends_at) == ("active", "trial", activation.ends_at)
    assert trial_state(user)["state"] == "active"
    assert central.calls == []

    travel(monkeypatch, timedelta(days=7, minutes=1))
    assert token_balance(user) == 0
    assert resolve_effective_billing(app=APP, user=user).features == frozenset()
    assert access_state(user).status == "read_only"
    assert trial_state(user) == {"state": "used"}


@pytest.mark.parametrize("days", [0, 8])
def test_second_activation_is_refused_also_after_expiry(central, monkeypatch, days):
    user = make_user()
    activate_trial(user)
    travel(monkeypatch, timedelta(days=days))
    with pytest.raises(TrialError) as error:
        activate_trial(user)
    assert (error.value.code, error.value.status) == ("trial_already_used", 409)
    assert TrialActivation.objects.count() == 1
    assert TokenEntry.objects.filter(account__user=user, kind="grant").count() == 1
    assert central.calls == []


def test_catalogue_without_a_trial_entry_answers_404(monkeypatch, settings, tmp_path):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=[SUBSCRIPTION, PACKAGE])
    request = RequestFactory().post("/trial/", data="{}", content_type="application/json")
    request.user = make_user()
    response = views.trial(request)
    assert (response.status_code, json.loads(response.content)) == (404, {"detail": "no_trial"})
    assert not TrialActivation.objects.exists()
    assert central.calls == []
