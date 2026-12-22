"""What an app sees once the legacy payment path is gone: its inputs, routes, access sources and models."""
import json

import pytest
from django.core.exceptions import FieldDoesNotExist
from django.test import Client
from django.urls import NoReverseMatch, Resolver404, resolve, reverse

from django_core_micha.billing import models
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_state
from django_core_micha.billing.tests.purchase_support import (
    PREFIX, make_user, purchase, setup_central, use_billing_urls,
)
from django_core_micha.billing.tests.test_billing_migrations_legacy_removal import REMOVED_MODELS
from django_core_micha.billing.trial import activate_trial


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    fake = setup_central(monkeypatch, settings, tmp_path)
    use_billing_urls(settings)
    return fake


@pytest.mark.django_db
@pytest.mark.parametrize("body,code", [
    ({"plan_key": "personal"}, "plan_key_not_supported"),
    ({"plan_key": "personal", "product_id": "personal", "currency": "chf"}, "plan_key_not_supported"),
    ({}, "product_id_required"),
    ({"currency": "chf"}, "product_id_required"),
])
def test_checkout_takes_a_product_id_and_no_plan_key(central, body, code):
    client = Client()
    client.force_login(make_user())
    response = client.post(PREFIX + "checkout/", data=json.dumps(body), content_type="application/json")
    assert (response.status_code, response.json()) == (400, {"detail": code})
    assert not models.CheckoutAttempt.objects.exists()
    assert central.calls == []


@pytest.mark.parametrize("name,args", [
    ("billing-webhook", ()),
    ("billing-public-declarations-csrf", ()),
    ("billing-public-declarations", ()),
    ("billing-public-declarations-confirm", ()),
    ("billing-operator-declarations", ()),
    ("billing-operator-free-access", (1,)),
])
def test_removed_route_names_no_longer_reverse(settings, name, args):
    use_billing_urls(settings)
    assert reverse("billing-checkout") == PREFIX + "checkout/"  # the billing URLs really are served
    with pytest.raises(NoReverseMatch):
        reverse(name, args=args)


@pytest.mark.parametrize("path", [
    "webhook/", "public/declarations/csrf/", "public/declarations/", "public/declarations/confirm/",
    "operator/declarations/", "operator/accounts/1/free-access/",
])
def test_removed_paths_no_longer_resolve(settings, path):
    use_billing_urls(settings)
    with pytest.raises(Resolver404):
        resolve(PREFIX + path)


@pytest.mark.django_db
def test_access_without_a_purchase_or_trial_is_read_only(central):
    state = access_state(make_user())
    assert (state.status, state.source, state.ends_at) == ("read_only", None, None)


@pytest.mark.django_db
def test_access_from_a_central_subscription(central):
    user = make_user()
    central.purchases = [purchase(user)]
    sync_purchases()
    state = access_state(user)
    row = models.CentralPurchase.objects.get(user=user, kind="personal_monthly")
    assert (state.status, state.source, state.ends_at) == ("active", "subscription", row.period_end)


@pytest.mark.django_db
def test_access_from_a_running_trial(central):
    user = make_user()
    activation = activate_trial(user)
    state = access_state(user)
    assert (state.status, state.source, state.ends_at) == ("active", "trial", activation.ends_at)


def test_the_removed_models_and_the_team_package_owner_are_gone():
    assert [name for name in REMOVED_MODELS if hasattr(models, name)] == []
    with pytest.raises(FieldDoesNotExist):
        models.TokenAccount._meta.get_field("team_package")
