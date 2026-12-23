"""``DCM_AI_PAID`` alone decides whether people pay for AI; the catalogue decides only what a paid app offers."""
import json

import pytest
from django.apps import apps
from django.core.checks.registry import registry
from django.test import RequestFactory

from django_core_micha.ai_policy.ai_guard import AIUsageDenied, reserve, settle, usage_state
from django_core_micha.ai_policy.checks import paid_declaration_check
from django_core_micha.ai_policy.models import UserBillingGroup
from django_core_micha.ai_policy.tests.ai_config_support import store_config
from django_core_micha.billing import views
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import grant_tokens, token_balance
from django_core_micha.billing.team_service import bind, source_balance
from django_core_micha.billing.tests.purchase_support import (
    CATALOGUE, FEATURES, TEAM_CATALOGUE, make_user, purchase, setup_central, use_billing_urls,
)
from django_core_micha.billing.tests.team_support import join, paid_team, person

pytestmark = pytest.mark.django_db

CALL = {"model": "m-std", "max_input_tokens": 1000, "max_output_tokens": 1000}  # 6 tokens at the test price card
DECLARED = sorted(item["key"] for item in FEATURES)


def get_me(user):
    request = RequestFactory().get("/me/")
    request.user = user
    return json.loads(views.me(request).content)


def post(view, user, body=None, *args):
    request = RequestFactory().post("/", data=json.dumps(body or {}), content_type="application/json")
    request.user = user
    response = view(request, *args)
    return response.status_code, json.loads(response.content)


def person_of(group):
    user = make_user(f"{group}-person", is_superuser=group == "operator")
    if group == "privileged":
        UserBillingGroup.objects.create(user=user, group="privileged")
    return user


def call(user, reference="call"):
    """The mode of an admitted call, or the code of the refusal."""
    try:
        return reserve(user, reference=reference, purpose="chat", **CALL).mode
    except AIUsageDenied as error:
        return error.code


@pytest.mark.parametrize("group", ["user", "privileged", "operator"])
@pytest.mark.parametrize("catalogue", [[], CATALOGUE], ids=["empty", "filled"])
@pytest.mark.parametrize("paid", [True, False], ids=["paid", "free"])
def test_the_declaration_decides_payment_features_access_and_offers(paid, catalogue, group, monkeypatch, settings,
                                                                    tmp_path):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=catalogue)
    settings.DCM_AI_PAID = paid
    user = person_of(group)
    pays = paid and group == "user"
    offers = [row["id"] for row in catalogue] if paid else []

    assert call(user) == ("insufficient_tokens" if pays else "free")  # without tokens: refused, never free
    assert usage_state(user)["pays_with_tokens"] is pays
    data = get_me(user)
    assert data["access"] == ({"status": "read_only", "source": None, "ends_at": None} if pays
                              else {"status": "active", "source": "free", "ends_at": None})
    assert data["effective"]["features"] == ([] if pays else DECLARED)
    assert data["effective"]["purchase_allowed"] is (paid and group != "operator")
    assert [row["id"] for row in data["catalogue"]] == offers
    assert source_balance(user, "project-1")["source"] == ("own_tokens" if pays else "own_account")

    bought = post(views.checkout, user, {"product_id": "personal", "currency": "chf"})
    tried = post(views.trial, user)
    if paid and group != "operator":
        assert (bought[0], bought[1].get("detail")) == ((200, None) if catalogue else (400, "unknown_product"))
        assert (tried[0], tried[1].get("detail")) == ((200, None) if catalogue else (404, "no_trial"))
    else:
        refused = (403, {"detail": "purchase_not_allowed"})
        unknown = (400, {"detail": "unknown_product"})  # the product is looked up before the permission
        assert bought == (refused if catalogue else unknown)
        assert tried == refused
        assert central.calls == []


def test_a_subscription_of_an_app_that_became_free_is_shown_synchronised_and_cancellable(monkeypatch, settings,
                                                                                         tmp_path):
    central = setup_central(monkeypatch, settings, tmp_path)
    user = make_user()
    central.purchases.append(purchase(user))
    sync_purchases()
    grant_tokens(user, 10, reference="own", purpose="test")
    balance = token_balance(user)

    settings.DCM_AI_PAID = False
    assert call(user) == "free"
    settle("call", input_tokens=1000, output_tokens=1000)
    assert token_balance(user) == balance == 110  # the tokens stay and are not used
    data = get_me(user)
    assert [(row["id"], row["status"]) for row in data["purchases"]] == [("p-1", "active")]
    assert data["balance"] == 110 and data["catalogue"] == []

    central.replies[("POST", "/v1/purchases/p-1/cancel")] = (200, purchase(user, status="cancel_scheduled"))
    status, row = post(views.purchase_cancel, user, None, "p-1")
    assert (status, row["status"]) == (200, "cancel_scheduled")
    assert ("POST", "/v1/purchases/p-1/cancel") in central.paths
    assert get_me(user)["purchases"][0]["status"] == "cancel_scheduled"

    central.replies[("POST", "/v1/purchases/p-1/resume")] = (200, purchase(user))  # only the lock refuses
    assert post(views.purchase_resume, user, None, "p-1") == (403, {"detail": "purchase_not_allowed"})
    assert ("POST", "/v1/purchases/p-1/resume") not in central.paths
    assert post(views.purchase_resume, user, None, "unknown")[0] == 403  # refused before the purchase is looked up
    assert get_me(user)["purchases"][0]["status"] == "cancel_scheduled"

    central.purchases[:] = [purchase(user, status="ended")]
    assert sync_purchases()["applied"] == 1  # the state is still read from the central service
    assert get_me(user)["purchases"][0]["status"] == "ended"


def test_an_app_without_the_declaration_is_free():
    store_config(catalogue=CATALOGUE)  # the test settings declare nothing
    user = make_user()
    assert call(user) == "free"
    assert usage_state(user)["pays_with_tokens"] is False
    assert paid_declaration_check(None) == []


def test_a_plain_user_of_a_paid_app_without_a_configuration_pays_with_tokens(settings):
    settings.DCM_AI_PAID = True
    state = usage_state(make_user())
    assert (state["pays_with_tokens"], state["cap_usd"]) == (True, 0.0)


@pytest.mark.parametrize("role", ["payer", "member"])
def test_a_bound_project_of_a_team_in_a_free_app_leaves_the_pool_alone(role, monkeypatch, settings, tmp_path):
    use_billing_urls(settings)
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    team = paid_team(central, person("payer"))
    bind(team, team.payer, "project-1")
    member = person("member")
    join(team, member)
    user = team.payer if role == "payer" else member
    pool = token_balance(team)

    settings.DCM_AI_PAID = False
    assert source_balance(user, "project-1") == {"source": "own_account", "balance": None}
    assert reserve(user, reference="call", purpose="chat", team="project-1", **CALL).mode == "free"
    settle("call", input_tokens=1000, output_tokens=1000)
    assert token_balance(team) == pool > 0


def without_billing(monkeypatch):
    real = apps.is_installed
    monkeypatch.setattr(apps, "is_installed",
                        lambda name: False if name == "django_core_micha.billing" else real(name))


def test_the_check_refuses_a_paid_app_without_the_billing_app(monkeypatch, settings):
    assert paid_declaration_check in registry.registered_checks
    settings.DCM_AI_PAID = True
    assert paid_declaration_check(None) == []  # the test settings install billing
    without_billing(monkeypatch)
    assert [error.id for error in paid_declaration_check(None)] == ["dcm_ai_policy.E002"]
    settings.DCM_AI_PAID = False
    assert paid_declaration_check(None) == []


@pytest.mark.parametrize("value", [None, "", "False", "true", 0, 1])
def test_the_check_refuses_a_value_that_is_neither_true_nor_false(value, settings):
    settings.DCM_AI_PAID = value
    assert [error.id for error in paid_declaration_check(None)] == ["dcm_ai_policy.E003"]
    store_config()
    assert call(make_user()) == "insufficient_tokens"  # an unchecked server process gives nothing away
