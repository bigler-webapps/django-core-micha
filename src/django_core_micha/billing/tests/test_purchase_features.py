"""Features come from the catalogue entry of a purchase or trial; every sync run declares them centrally."""
from datetime import timedelta

import pytest
from django.core.management import call_command

from django_core_micha.ai_policy import transport
from django_core_micha.ai_policy.groups import set_group
from django_core_micha.billing.effective import resolve_effective_billing
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests.purchase_support import (
    APP, FEATURES, make_user, purchase, setup_central, travel,
)
from django_core_micha.billing.trial import activate_trial

pytestmark = pytest.mark.django_db

ALL_FEATURES = {"export", "reports", "voice"}


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


@pytest.fixture
def declarations(monkeypatch):
    """The requests of the enrollment transport, recorded instead of sent."""
    calls = []

    class RecordingTransport(transport.EnrollmentTransport):
        def _request(self, method, path, body=None, **kwargs):
            calls.append((method, path, body))

    monkeypatch.setattr(transport, "EnrollmentTransport", RecordingTransport)
    return calls


def _features(user):
    return set(resolve_effective_billing(app=APP, user=user).features)


@pytest.mark.parametrize("status", ["active", "cancel_scheduled"])
def test_running_purchase_gives_exactly_the_declared_keys_of_its_entry(central, status):
    user = make_user()
    assert _features(user) == set()
    central.purchases = [purchase(user, status=status)]
    sync_purchases()
    assert _features(user) == {"export"}  # "undeclared" is in the entry but not declared by the app


@pytest.mark.parametrize("status", ["pending", "ended", "refunded"])
def test_purchase_that_does_not_entitle_gives_no_feature(central, status):
    user = make_user()
    central.purchases = [purchase(user, status=status)]
    sync_purchases()
    assert _features(user) == set()


def test_trial_and_purchase_features_add_up_and_end(central, monkeypatch):
    user = make_user()
    activate_trial(user)
    assert _features(user) == {"reports"}
    central.purchases = [purchase(user)]
    sync_purchases()
    assert _features(user) == {"export", "reports"}
    travel(monkeypatch, timedelta(days=8))
    assert _features(user) == {"export"}
    travel(monkeypatch, timedelta(days=30))
    assert _features(user) == set()


def test_privileged_and_operator_get_every_declared_feature(central):
    privileged = make_user("privileged")
    set_group(privileged, "privileged")
    assert _features(privileged) == ALL_FEATURES
    assert _features(make_user("operator", is_superuser=True)) == ALL_FEATURES


def test_every_run_sends_the_declaration_also_when_unchanged(central, declarations):
    call_command("billing_sync_purchases")
    call_command("billing_sync_purchases")
    assert declarations == [("PUT", "/api/app-config/features/", {"features": FEATURES})] * 2


def test_command_fails_when_the_declaration_does_not_arrive(central, monkeypatch):
    from django.core.management.base import CommandError

    class Failing(transport.EnrollmentTransport):
        def _request(self, *args, **kwargs):
            raise RuntimeError("policy_transport_error")

    monkeypatch.setattr(transport, "EnrollmentTransport", Failing)
    with pytest.raises(CommandError):
        call_command("billing_sync_purchases")


def test_an_unusable_setting_is_never_sent_as_the_declaration(central, declarations, settings):
    from django.core.management.base import CommandError
    settings.DCM_BILLING_FEATURES = [{"key": "export", "label": "Export"}, {"key": "broken"}]
    with pytest.raises(CommandError):
        call_command("billing_sync_purchases")
    assert declarations == []


def test_command_fails_on_an_invalid_purchase_item(central, declarations):
    from django.core.management.base import CommandError
    central.purchases = [{"id": "broken"}]
    with pytest.raises(CommandError):
        call_command("billing_sync_purchases")


def test_a_set_but_unusable_declaration_is_a_system_error(settings):
    from django_core_micha.billing.purchase_catalogue import features_setting_problem
    settings.DCM_BILLING_FEATURES = [{"key": "export", "label": "Export"}]
    assert features_setting_problem() == ""
    for broken in ("export", [{"key": "export"}], ["export"],
                   [{"key": "a", "label": "A"}, {"key": "a", "label": "B"}]):
        settings.DCM_BILLING_FEATURES = broken
        assert features_setting_problem()
    del settings.DCM_BILLING_FEATURES
    assert features_setting_problem() == ""


def test_declaration_is_sent_when_the_purchase_list_is_unavailable(central, declarations):
    central.down = True
    call_command("billing_sync_purchases")
    assert central.paths == [("GET", "/v1/purchases/")]
    assert declarations == [("PUT", "/api/app-config/features/", {"features": FEATURES})]
