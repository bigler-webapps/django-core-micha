"""Buying a team: refused inside a team, one team subscription per account beside a personal one."""
import json

import pytest
from django.test import RequestFactory

from django_core_micha.billing import views
from django_core_micha.billing.models import CheckoutAttempt
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests.purchase_support import TEAM_CATALOGUE, purchase, setup_central
from django_core_micha.billing.tests.team_support import join, paid_team, person

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


def _checkout(user, product_id="team", **body):
    body = {"product_id": product_id, "currency": "chf", **body}
    request = RequestFactory().post("/checkout/", data=json.dumps(body), content_type="application/json")
    request.user = user
    response = views.checkout(request)
    return response.status_code, json.loads(response.content)


def test_payer_and_member_of_a_team_cannot_start_a_team_checkout(central):
    payer, member = person("payer"), person("member")
    join(paid_team(central, payer), member)
    central.calls.clear()
    for user in (payer, member):
        assert _checkout(user) == (409, {"detail": "already_in_team"})
    assert central.calls == []
    assert not CheckoutAttempt.objects.exists()


def test_an_unfinished_team_checkout_is_repeated_and_not_started_twice(central):
    buyer = person("buyer")
    assert _checkout(buyer)[0] == 200
    sync_purchases()
    first = CheckoutAttempt.objects.get()

    status, body = _checkout(buyer)
    assert (status, body["attempt"]["reference"]) == (200, first.reference)
    assert _checkout(buyer, locale="fr") == (409, {"detail": "already_subscribed"})
    assert CheckoutAttempt.objects.count() == 1


def test_personal_and_team_subscriptions_do_not_block_each_other(central):
    subscriber, payer, member = person("subscriber"), person("payer"), person("member")
    central.purchases = [purchase(subscriber)]
    join(paid_team(central, payer), member)
    assert _checkout(subscriber)[0] == 200
    assert _checkout(payer, "personal")[0] == 200
    assert _checkout(member, "personal")[0] == 200
    assert _checkout(person("buyer"), "tokens-200")[0] == 200


def test_a_team_can_be_bought_again_after_the_old_one_ended(central):
    payer = person("payer")
    paid_team(central, payer)
    central.purchases = [dict(central.purchases[0], status="ended")]
    sync_purchases()
    assert _checkout(payer)[0] == 200
