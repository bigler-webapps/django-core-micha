"""Restarting a subscription checkout: an open one of the same kind is ended centrally before the new one."""
import json
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing import views
from django_core_micha.billing.models import CentralPurchase, CheckoutAttempt
from django_core_micha.billing.purchase_checkout import attempt_status
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests import purchase_support
from django_core_micha.billing.tests.purchase_support import (
    APP, PACKAGE, SUBSCRIPTION, TEAM, purchase, setup_central, stored_purchase, travel,
)
from django_core_micha.billing.tests.team_support import person

pytestmark = pytest.mark.django_db

EXPIRE = ("POST", "/v1/checkouts/expire")
CREATE = ("POST", "/v1/checkouts")
PULL = ("GET", "/v1/purchases/")
UNAVAILABLE = (502, {"detail": "payments_unavailable"})
SUBSCRIBED = (409, {"detail": "already_subscribed"})
KINDS = {"personal": "personal_monthly", "team": "team_monthly"}
TEAM_PRICED = {**TEAM, "prices": {"chf": 5000, "eur": 4500}}


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    for product_id, kind in KINDS.items():
        monkeypatch.setitem(purchase_support.PRODUCT_KINDS, f"{product_id}-plus", kind)
    catalogue = [SUBSCRIPTION, {**SUBSCRIPTION, "id": "personal-plus"}, TEAM_PRICED,
                 {**TEAM_PRICED, "id": "team-plus"}, PACKAGE]
    return setup_central(monkeypatch, settings, tmp_path, catalogue=catalogue)


def _checkout(user, product_id, currency="chf", locale="de"):
    body = json.dumps({"product_id": product_id, "currency": currency, "locale": locale})
    request = RequestFactory().post("/checkout/", data=body, content_type="application/json")
    request.user = user
    response = views.checkout(request)
    return response.status_code, json.loads(response.content)


def _started(central, product_id="personal", *, synced=True):
    """A user with an unpaid checkout the central service holds as pending."""
    user = person("buyer")
    assert _checkout(user, product_id)[0] == 200
    if synced:
        sync_purchases()
    central.calls.clear()
    return user, CheckoutAttempt.objects.get()


def _status(attempt):
    attempt.refresh_from_db()
    return attempt.status


@pytest.mark.parametrize("change", [{"currency": "eur"}, {"locale": "fr"}, {"suffix": "-plus"}])
@pytest.mark.parametrize("base", KINDS)
def test_another_currency_language_or_product_ends_the_open_checkout_and_starts_anew(central, base, change):
    user, first = _started(central, base)
    other = dict(change)
    status, body = _checkout(user, base + other.pop("suffix", ""), **other)
    assert status == 200 and body["attempt"]["reference"] != first.reference
    assert central.paths == [EXPIRE, PULL, CREATE]
    assert central.calls[0][2] == {"purchase_ref": first.reference}
    assert _status(first) == "expired"
    assert [item["status"] for item in central.purchases] == ["ended", "pending"]


@pytest.mark.parametrize("base", KINDS)
def test_a_checkout_paid_meanwhile_answers_already_subscribed(central, base):
    user, first = _started(central, base)
    item = central.purchases[0]
    item.update(purchase(user, item["id"], kind=KINDS[base], product_id=base))

    assert _checkout(user, base, "eur") == SUBSCRIBED
    assert CREATE not in central.paths
    assert CheckoutAttempt.objects.count() == 1
    assert CentralPurchase.objects.get().status == "active"
    assert attempt_status(first) == "paid"


@pytest.mark.parametrize("path,answer", [(EXPIRE, (200, {"status": "open"})), (EXPIRE, (409, {"code": "no"})),
                                         (EXPIRE, (503, {})), (PULL, (503, {})), (None, None)])
@pytest.mark.parametrize("base", KINDS)
def test_an_end_that_cannot_be_confirmed_starts_nothing_and_can_be_repeated(central, base, path, answer):
    user, first = _started(central, base)
    if path is None:
        central.down = True
    else:
        central.replies[path] = answer

    assert _checkout(user, base, "eur") == UNAVAILABLE
    assert CREATE not in central.paths
    assert (_status(first), CheckoutAttempt.objects.count()) == ("open", 1)

    central.down = False
    central.replies.clear()
    cache.clear()  # the window of the repeat sync has passed
    assert _checkout(user, base, "eur")[0] == 200
    assert _status(first) == "expired"


def test_a_switch_right_away_is_decided_without_a_stored_purchase(central):
    user, first = _started(central, synced=False)
    assert _checkout(user, "personal", "eur")[0] == 200
    assert central.paths == [EXPIRE, PULL, CREATE]
    assert _status(first) == "expired"


def test_a_checkout_the_service_never_received_does_not_block_a_new_one(central):
    user = person("buyer")
    central.down = True
    assert _checkout(user, "personal") == UNAVAILABLE
    first = CheckoutAttempt.objects.get()
    central.down = False
    assert _checkout(user, "personal", "eur")[0] == 200  # the expiry call answers 404
    assert _status(first) == "expired"


def test_a_checkout_that_lapsed_here_but_is_still_pending_centrally_is_ended(central, monkeypatch):
    user, first = _started(central)
    travel(monkeypatch, timedelta(hours=25))
    assert _checkout(user, "personal", "eur")[0] == 200
    assert central.paths == [EXPIRE, PULL, CREATE]
    assert _status(first) == "expired"


def test_the_paid_checkout_of_a_subscription_that_is_over_is_left_alone(central):
    user, _ = _started(central)
    item = central.purchases[0]
    item.update(purchase(user, item["id"]))
    sync_purchases()
    item.update(status="ended")
    sync_purchases()
    central.calls.clear()

    assert _checkout(user, "personal", "eur")[0] == 200
    assert central.paths == [CREATE]


def test_a_pending_purchase_without_an_own_checkout_is_not_called_a_subscription(central):
    user = person("buyer")
    central.purchases = [purchase(user, status="pending", period_start=None, period_end=None)]
    sync_purchases()
    assert _checkout(user, "personal") == UNAVAILABLE
    assert not CheckoutAttempt.objects.exists()


def _attempt(user, product_id, reference="lost", currency="chf"):
    """A stored open attempt the central service holds nothing under."""
    return CheckoutAttempt.objects.create(reference=reference, user=user, app=APP, plan_key=product_id,
        context="app", idempotency_key=f"{currency}:{reference}", stripe_price_id="")


def test_a_refused_repeat_uses_the_sync_that_ended_the_other_checkouts(central):
    user, first = _started(central)
    other = _attempt(user, "personal", currency="eur")
    central.end_session(first.reference)

    status, body = _checkout(user, "personal")  # a second sync right away would be over the limit
    assert status == 200 and body["attempt"]["reference"] != first.reference
    assert central.paths == [EXPIRE, PULL, CREATE, CREATE]
    assert (_status(first), _status(other)) == ("expired", "expired")


def test_an_expiry_that_answers_complete_before_the_sync_shows_it_counts_as_paid(central):
    user, first = _started(central)
    central.replies[EXPIRE] = (200, {"status": "complete"})

    assert _checkout(user, "personal", "eur") == SUBSCRIBED
    assert CREATE not in central.paths
    assert (_status(first), CheckoutAttempt.objects.count()) == ("open", 1)


def test_a_failed_purchase_list_without_a_stored_purchase_starts_nothing(central):
    user, first = _started(central, synced=False)
    central.replies[PULL] = (503, {})

    assert _checkout(user, "personal", "eur") == UNAVAILABLE
    assert CREATE not in central.paths
    assert (_status(first), CheckoutAttempt.objects.count()) == ("open", 1)


@pytest.mark.parametrize("product_id", ["team", PACKAGE["id"]])
def test_an_open_checkout_of_another_kind_is_left_alone(central, product_id):
    user = person("buyer")
    other = _attempt(user, product_id)
    assert _checkout(user, "personal")[0] == 200
    assert central.paths == [CREATE]
    assert _status(other) == "open"


@pytest.mark.parametrize("stored,ended", [("personal_monthly", True), ("team_monthly", False), (None, True)])
def test_a_product_missing_from_the_catalogue_follows_its_stored_purchase_kind(central, stored, ended):
    user = person("buyer")
    if stored:  # stored before the attempt, so it is not that checkout's payment
        old = stored_purchase(user, "old", kind=stored, product_id="retired", status="ended")
        CentralPurchase.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(minutes=1))
    other = _attempt(user, "retired")

    assert _checkout(user, "personal")[0] == 200
    assert (EXPIRE in central.paths) is ended
    assert _status(other) == ("expired" if ended else "open")


def test_a_refused_repeat_of_a_purchase_still_pending_starts_nothing(central):
    user, first = _started(central)
    central.replies[CREATE] = (409, {"code": "payments_refused"})

    assert _checkout(user, "personal") == UNAVAILABLE
    assert central.paths == [CREATE, PULL]
    assert (_status(first), CheckoutAttempt.objects.count()) == ("open", 1)
