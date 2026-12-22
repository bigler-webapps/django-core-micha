"""The sync a request triggers: one per app in 10 seconds, shared by checkout and the attempt poll."""
import json

import pytest
from django.core.cache import cache
from django.test import RequestFactory

from django_core_micha.billing import views
from django_core_micha.billing.models import CentralPurchase, CheckoutAttempt
from django_core_micha.billing.purchase_sync import request_sync_due, sync_purchases
from django_core_micha.billing.tests.purchase_support import APP, make_user, purchase, setup_central

pytestmark = pytest.mark.django_db

PULL = ("GET", "/v1/purchases/")


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


def _checkout(user):
    body = json.dumps({"product_id": "personal", "currency": "chf"})
    request = RequestFactory().post("/checkout/", data=body, content_type="application/json")
    request.user = user
    response = views.checkout(request)
    return response.status_code, json.loads(response.content)


def _poll(user, reference):
    request = RequestFactory().get("/")
    request.user = user
    return json.loads(views.checkout_attempt(request, reference).content)["attempt"]["status"]


def test_checkout_and_attempt_polls_share_one_sync(central):
    first, second = make_user("first"), make_user("second")
    for user in (first, second):
        assert _checkout(user)[0] == 200
    sync_purchases()
    references = {user: CheckoutAttempt.objects.get(user=user).reference for user in (first, second)}
    central.end_session(references[second])
    central.calls.clear()

    for _ in range(2):
        for user in (first, second):
            _poll(user, references[user])
    assert central.paths.count(PULL) == 1


def test_an_ended_session_stays_repeatable_until_a_sync_may_run(central):
    user = make_user()
    assert _checkout(user)[0] == 200
    sync_purchases()
    attempt = CheckoutAttempt.objects.get()
    assert _poll(user, attempt.reference) == "open"  # takes the slot
    central.end_session(attempt.reference)
    central.calls.clear()

    assert _checkout(user) == (409, {"detail": "payments_refused"})
    attempt.refresh_from_db()
    assert (attempt.status, central.paths.count(PULL)) == ("open", 0)

    cache.clear()  # the window has passed
    status, body = _checkout(user)
    assert (status, body["attempt"]["reference"] != attempt.reference) == (200, True)
    assert central.paths.count(PULL) == 1


def test_a_refused_repeat_without_a_stored_purchase_keeps_the_attempt_open(central):
    user = make_user()
    assert _checkout(user)[0] == 200
    attempt = CheckoutAttempt.objects.get()
    assert request_sync_due(APP)  # another request holds the slot; nothing is stored yet
    central.end_session(attempt.reference)  # a paid session is refused the same way
    central.calls.clear()

    assert _checkout(user) == (409, {"detail": "payments_refused"})
    attempt.refresh_from_db()
    assert (attempt.status, CheckoutAttempt.objects.count()) == ("open", 1)
    assert not CentralPurchase.objects.exists()
    assert central.paths == [("POST", "/v1/checkouts")]


def test_the_sync_of_one_users_poll_shows_another_user_their_payment(central):
    first, second = make_user("first"), make_user("second")
    for user in (first, second):
        assert _checkout(user)[0] == 200
    references = {user: CheckoutAttempt.objects.get(user=user).reference for user in (first, second)}
    paid = next(item for item in central.purchases if item["id"] == "pur-" + references[second])
    paid.update(purchase(second, paid["id"]))
    central.calls.clear()
    assert not CentralPurchase.objects.exists()

    assert _poll(first, references[first]) == "open"
    assert CentralPurchase.objects.filter(user=second, status="active").exists()
    assert _poll(second, references[second]) == "paid"
    assert central.paths.count(PULL) == 1


def test_a_failing_cache_means_no_request_sync(central, monkeypatch):
    user = make_user()
    assert _checkout(user)[0] == 200
    attempt = CheckoutAttempt.objects.get()
    central.calls.clear()

    def fail(*args, **kwargs):
        raise ConnectionError("synthetic cache outage")

    monkeypatch.setattr(cache, "add", fail)
    assert _poll(user, attempt.reference) == "open"
    assert central.paths.count(PULL) == 0
