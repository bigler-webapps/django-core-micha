"""The sync a request triggers: the attempt polls share one per app in 10 seconds, checkout repeats have own limits."""
import json

import pytest
from django.core.cache import cache
from django.test import RequestFactory

from django_core_micha.billing import purchase_sync, views
from django_core_micha.billing.models import CentralPurchase, CheckoutAttempt
from django_core_micha.billing.purchase_sync import repeat_sync_due, sync_purchases
from django_core_micha.billing.services import token_balance
from django_core_micha.billing.tests.purchase_support import APP, make_user, purchase, setup_central

pytestmark = pytest.mark.django_db

PULL = ("GET", "/v1/purchases/")
UNAVAILABLE = (502, {"detail": "payments_unavailable"})


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


def _checkout(user, product_id="personal"):
    body = json.dumps({"product_id": product_id, "currency": "chf"})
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


@pytest.mark.parametrize("paid", [False, True])
def test_the_poll_of_another_attempt_does_not_keep_a_repeat_waiting(central, paid):
    user, other = make_user("buyer"), make_user("other")
    for each in (user, other):
        assert _checkout(each)[0] == 200
    sync_purchases()
    attempt = CheckoutAttempt.objects.get(user=user)
    assert _poll(other, CheckoutAttempt.objects.get(user=other).reference) == "open"  # takes the polls' slot
    central.end_session(attempt.reference)  # a paid session is refused the same way
    if paid:
        item = next(row for row in central.purchases if row["id"] == "pur-" + attempt.reference)
        item.update(purchase(user, item["id"]))
    central.calls.clear()

    status, body = _checkout(user)
    assert central.paths.count(PULL) == 1
    if paid:
        assert (status, body) == (409, {"detail": "already_subscribed"})
        assert central.paths.count(("POST", "/v1/checkouts")) == 1  # no second checkout
        assert _poll(user, attempt.reference) == "paid"
    else:
        assert (status, body["attempt"]["reference"] != attempt.reference) == (200, True)


@pytest.mark.parametrize("failure", ["unavailable", "refused", "failed_item", "invalid_item"])
def test_a_repeat_after_a_failed_sync_starts_no_new_checkout(central, monkeypatch, failure):
    user, other = make_user("buyer"), make_user("other")
    assert _checkout(user)[0] == 200
    sync_purchases()
    attempt = CheckoutAttempt.objects.get()
    central.end_session(attempt.reference)
    item = central.purchases[0]

    def fail(*args):
        raise RuntimeError("synthetic failure")

    with monkeypatch.context() as broken:
        if failure == "unavailable":
            broken.setitem(central.replies, PULL, (503, {}))
        elif failure == "refused":
            broken.setitem(central.replies, PULL, (403, {"code": "payments_refused"}))
        elif failure == "failed_item":
            broken.setattr(purchase_sync, "apply_purchase", fail)
        else:
            broken.setitem(item, "updated_at", None)
        central.calls.clear()

        assert _checkout(user) == UNAVAILABLE
        assert _checkout(user) == UNAVAILABLE  # a retry at once fetches nothing again
        attempt.refresh_from_db()
        assert (attempt.status, CheckoutAttempt.objects.count()) == ("open", 1)
        assert central.paths.count(PULL) == 1

    central.purchases.append({"id": "broken", "account_ref": str(other.pk)})  # another user's item blocks nothing
    cache.clear()  # the window has passed
    status, body = _checkout(user)
    assert (status, body["attempt"]["reference"] != attempt.reference) == (200, True)


@pytest.mark.parametrize("outage", ["raises", "hides_errors"])
def test_a_cache_outage_does_not_block_a_repeat(central, monkeypatch, outage):
    user = make_user()
    assert _checkout(user)[0] == 200
    attempt = CheckoutAttempt.objects.get()
    central.end_session(attempt.reference)
    central.calls.clear()
    purchase_sync._OUTAGE_SLOTS.clear()

    def fail(*args, **kwargs):
        raise ConnectionError("synthetic cache outage")

    if outage == "raises":
        monkeypatch.setattr(cache, "add", fail)
    else:
        monkeypatch.setattr(cache, "add", lambda *args, **kwargs: False)
        monkeypatch.setattr(cache, "get", lambda key, default=None, version=None: default)
    status, body = _checkout(user)
    assert (status, body["attempt"]["reference"] != attempt.reference) == (200, True)
    assert central.paths.count(PULL) == 1
    assert not repeat_sync_due(APP, user.pk)  # still limited while the cache is down


def test_the_repeats_of_many_users_fetch_the_list_a_bounded_number_of_times(central):
    users = [make_user(f"user-{number}") for number in range(7)]
    for user in users:
        assert _checkout(user)[0] == 200
    for attempt in CheckoutAttempt.objects.all():
        central.end_session(attempt.reference)
    central.replies[PULL] = (503, {})
    central.calls.clear()

    for _ in range(3):
        for user in users:
            assert _checkout(user) == UNAVAILABLE
    assert central.paths.count(PULL) == 5


def test_a_package_repeat_after_a_sync_credits_the_payment_and_starts_a_new_checkout(central):
    user = make_user()
    assert _checkout(user, "tokens-200")[0] == 200
    attempt = CheckoutAttempt.objects.get()
    item = central.purchases[0]
    item.update(purchase(user, item["id"], kind="token_package", tokens=200))  # paid in the meantime
    central.checkouts[attempt.reference]["open"] = False
    central.calls.clear()

    status, body = _checkout(user, "tokens-200")
    assert (status, body["attempt"]["reference"] != attempt.reference) == (200, True)
    assert central.paths.count(PULL) == 1
    assert token_balance(user) == 200


def test_a_package_repeat_without_a_sync_keeps_the_old_attempt_open_for_its_polling(central):
    user = make_user()
    assert _checkout(user, "tokens-200")[0] == 200
    attempt = CheckoutAttempt.objects.get()
    item = central.purchases[0]
    item.update(purchase(user, item["id"], kind="token_package", tokens=200))  # paid in the meantime
    central.checkouts[attempt.reference]["open"] = False
    assert repeat_sync_due(APP, user.pk)  # no sync may run for this user's next repeat
    central.calls.clear()

    status, body = _checkout(user, "tokens-200")
    assert (status, body["attempt"]["reference"] != attempt.reference) == (200, True)
    attempt.refresh_from_db()
    assert (attempt.status, central.paths.count(PULL)) == ("open", 0)
    assert _poll(user, attempt.reference) == "paid"
    assert central.paths.count(PULL) == 1


def test_a_refused_repeat_without_a_stored_purchase_keeps_the_attempt_open(central):
    user = make_user()
    assert _checkout(user)[0] == 200
    attempt = CheckoutAttempt.objects.get()
    assert repeat_sync_due(APP, user.pk)  # no sync may run for this repeat; nothing is stored yet
    central.end_session(attempt.reference)  # a paid session is refused the same way
    central.calls.clear()

    assert _checkout(user) == UNAVAILABLE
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
