"""The public state and taking-back endpoints below the routes of the core."""
import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


@pytest.fixture
def api(settings, shop):
    settings.ROOT_URLCONF = "django_core_micha.api_urls"
    settings.MIDDLEWARE = []
    return APIClient()


def state_url(reference):
    return f"/shop/payments/{reference}/"


def cancel_url(reference):
    return f"/shop/payments/{reference}/cancel/"


def test_the_answer_holds_the_state_and_nothing_about_the_order(api, shop):
    reference = shop.start().reference
    response = api.get(state_url(reference))
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert response.json() == {"reference": reference, "status": "open", "url": f"https://pay.example/{reference}",
                               "expires_at": "2027-01-01T10:30:00+00:00"}


def test_many_questions_within_ten_seconds_ask_bco_once(api, shop):
    reference = shop.start().reference
    api.get(state_url(reference))
    assert shop.central.names() == ["create"]  # the start has just asked
    shop.age(reference, asked_at=11)
    for address in range(5):
        api.get(state_url(reference), HTTP_CF_CONNECTING_IP=f"192.0.2.{address}")
    assert shop.central.names() == ["create", "status"]


def test_a_paid_payment_is_shown_processed_and_not_asked_again(api, shop):
    reference = shop.start().reference
    shop.central.set(reference, status="paid", url=None)
    shop.age(reference, asked_at=11)
    assert api.get(state_url(reference)).json() == {
        "reference": reference, "status": "paid", "url": None, "expires_at": None}
    assert shop.reactions.calls == [("paid", "7")]
    shop.age(reference, asked_at=11)
    api.get(state_url(reference))
    assert shop.central.names() == ["create", "status"]


def test_the_last_known_state_is_answered_when_bco_cannot_be_reached(api, shop):
    reference = shop.start().reference
    shop.age(reference, asked_at=11)
    shop.central.fail["status"] = TimeoutError()
    response = api.get(state_url(reference))
    assert response.status_code == 200 and response.json()["status"] == "open"


@pytest.mark.parametrize("reference", ["unknown", "not%20a%20reference", "x" * 129])
def test_unknown_and_malformed_references_get_the_same_answer(api, shop, reference):
    for response in (api.get(state_url(reference)), api.post(cancel_url(reference))):
        assert (response.status_code, response.json()) == (404, {"code": "not_found"})
        assert response["Cache-Control"] == "no-store"


def test_a_payment_of_another_environment_is_not_sent_to_bco(api, shop, settings):
    reference = shop.start().reference
    settings.BCO_PAYMENTS_ENVIRONMENT = "staging"
    shop.age(reference, asked_at=11)
    assert api.get(state_url(reference)).json()["status"] == "open"
    response = api.post(cancel_url(reference))
    assert (response.status_code, response.json()) == (503, {"code": "payments_unavailable"})
    assert response["Cache-Control"] == "no-store"
    assert shop.central.names() == ["create"]


def test_taking_back_answers_the_state_or_refuses(api, shop):
    reference = shop.start().reference
    shop.central.fail["expire"] = TimeoutError()
    response = api.post(cancel_url(reference))
    assert (response.status_code, response.json()) == (503, {"code": "payments_unavailable"})
    assert response["Cache-Control"] == "no-store"
    shop.central.fail.clear()
    response = api.post(cancel_url(reference))
    assert response["Cache-Control"] == "no-store"
    assert response.json() == {"reference": reference, "status": "cancelled", "url": None, "expires_at": None}


@pytest.mark.parametrize("address,method,limit", [(state_url, "get", 60), (cancel_url, "post", 10)])
def test_each_visitor_has_a_limit(api, shop, address, method, limit):
    call = getattr(api, method)
    for _ in range(limit):
        assert call(address("unknown"), HTTP_CF_CONNECTING_IP="192.0.2.1").status_code == 404
    assert call(address("unknown"), HTTP_CF_CONNECTING_IP="192.0.2.1").status_code == 429
    assert call(address("unknown"), HTTP_CF_CONNECTING_IP="192.0.2.2").status_code == 404


def test_an_app_can_change_a_limit(api, shop, settings):
    settings.REST_FRAMEWORK = {"DEFAULT_THROTTLE_RATES": {"shop_payment_read": "1/min"}}
    assert api.get(state_url("unknown")).status_code == 404
    assert api.get(state_url("unknown")).status_code == 429
