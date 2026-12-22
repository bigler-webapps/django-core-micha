"""Starting a central checkout: one subscription per account, currency and product validation."""
import json
from datetime import timedelta

import pytest
from django.test import RequestFactory

from django_core_micha.billing import views
from django_core_micha.billing.models import CheckoutAttempt
from django_core_micha.billing.purchase_checkout import attempt_status
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests.purchase_support import make_user, purchase, setup_central, travel

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


def _checkout(user, body):
    request = RequestFactory().post("/checkout/", data=json.dumps(body), content_type="application/json")
    request.user = user
    response = views.checkout(request)
    return response.status_code, json.loads(response.content)


def _subscribed(central, status):
    user = make_user()
    central.purchases = [purchase(user, status=status)]
    sync_purchases()
    central.calls.clear()
    return user


@pytest.mark.parametrize("status", ["pending", "active", "cancel_scheduled"])
def test_second_subscription_is_refused_before_any_call(central, status):
    user = _subscribed(central, status)
    assert _checkout(user, {"product_id": "personal", "currency": "chf"}) == (409, {"detail": "already_subscribed"})
    assert central.calls == []
    assert not CheckoutAttempt.objects.exists()


@pytest.mark.parametrize("status", ["ended", "refunded"])
def test_new_subscription_is_accepted_after_the_old_one_is_over(central, status):
    user = _subscribed(central, status)
    assert _checkout(user, {"product_id": "personal", "currency": "chf"})[0] == 200


def test_token_package_beside_an_active_subscription_is_accepted(central):
    user = _subscribed(central, "active")
    status, body = _checkout(user, {"product_id": "tokens-200", "currency": "chf"})
    attempt = CheckoutAttempt.objects.get()
    assert status == 200
    assert body["url"] == "https://pay.example.test/session"
    assert (body["attempt"]["reference"], body["attempt"]["status"]) == (attempt.reference, "open")
    assert central.paths == [("POST", "/v1/checkouts")]
    sent = central.calls[0][2]
    assert (sent["purchase_ref"], sent["product_id"], sent["account_ref"], sent["currency"]) == (
        attempt.reference, "tokens-200", str(user.pk), "chf")
    assert set(sent) == {"purchase_ref", "product_id", "account_ref", "currency", "locale", "return_context"}
    assert sent["return_context"] == "app"
    assert sent["locale"] in ("de", "en", "fr")


@pytest.mark.parametrize("sent,language,expected", [
    ({"locale": "fr"}, "de", "fr"),  # the body wins
    ({}, "en", "en"),  # the active language of the request
    ({}, "fr-ch", "fr"),
    ({}, "es", "de"),  # a language the central service does not accept: German
])
def test_a_valid_locale_is_always_sent(central, sent, language, expected):
    from django.utils import translation
    with translation.override(language):
        assert _checkout(make_user(), {"product_id": "personal", "currency": "chf", **sent})[0] == 200
    assert central.calls[0][2]["locale"] == expected
    assert CheckoutAttempt.objects.get().reference.startswith(f"v1-{expected}-")


def test_an_unknown_locale_is_refused_without_a_call(central):
    status, body = _checkout(make_user(), {"product_id": "personal", "currency": "chf", "locale": "xx"})
    assert (status, body) == (400, {"detail": "invalid_locale"})
    assert central.calls == []


def test_a_session_without_an_end_is_accepted_and_an_invalid_end_is_an_error(central):
    user = make_user()
    assert _checkout(user, {"product_id": "tokens-200", "currency": "chf"})[0] == 200
    assert CheckoutAttempt.objects.get().expires_at is None
    central.replies[("POST", "/v1/checkouts")] = (200, {"provider_ref": "p", "url": "https://pay.example.test/s",
                                                        "expires_at": "not-a-date"})
    assert _checkout(user, {"product_id": "personal", "currency": "chf"}) == (502, {"detail": "payments_unavailable"})


def _abandoned(central, product_id="personal", currency="chf"):
    """A user who started a checkout, left the payment page and let the service hold the purchase as pending."""
    user = make_user()
    assert _checkout(user, {"product_id": product_id, "currency": currency})[0] == 200
    sync_purchases()
    central.calls.clear()
    return user


def test_an_unfinished_checkout_is_repeated_with_its_own_reference(central):
    user = _abandoned(central)
    first = CheckoutAttempt.objects.get()
    status, body = _checkout(user, {"product_id": "personal", "currency": "chf"})
    assert (status, body["attempt"]["reference"], body["url"]) == (200, first.reference,
                                                                   "https://pay.example.test/session")
    assert [call[2]["purchase_ref"] for call in central.calls] == [first.reference]
    assert CheckoutAttempt.objects.count() == 1
    assert len([item for item in central.purchases if item["kind"] == "personal_monthly"]) == 1


def test_a_timeout_of_the_first_call_is_repeated_with_the_same_reference(central):
    user = make_user()
    central.down = True
    assert _checkout(user, {"product_id": "personal", "currency": "chf"}) == (502, {"detail": "payments_unavailable"})
    central.down = False
    assert _checkout(user, {"product_id": "personal", "currency": "chf"})[0] == 200
    assert len({call[2]["purchase_ref"] for call in central.calls}) == 1
    assert CheckoutAttempt.objects.count() == 1


@pytest.mark.parametrize("other,code", [
    ({"product_id": "personal", "currency": "eur"}, "already_subscribed"),  # a pending subscription is held locally
    ({"product_id": "personal", "currency": "chf", "locale": "fr"}, "already_subscribed"),
    ({"product_id": "tokens-200", "currency": "chf"}, "payments_refused"),  # refused by the service
])
def test_another_product_currency_or_locale_is_refused_while_a_checkout_is_pending(central, other, code):
    user = _abandoned(central)
    status, body = _checkout(user, other)
    assert (status, body) == (409, {"detail": code})
    assert CheckoutAttempt.objects.filter(status="open").count() == 1


def test_after_the_session_ended_the_user_can_buy_anew(central):
    user = _abandoned(central)
    first = CheckoutAttempt.objects.get()
    central.end_session(first.reference)
    status, body = _checkout(user, {"product_id": "personal", "currency": "chf"})
    assert status == 200
    first.refresh_from_db()
    assert first.status == "expired"
    assert body["attempt"]["reference"] != first.reference
    assert CheckoutAttempt.objects.count() == 2


@pytest.mark.parametrize("status", [401, 403, 429])
def test_a_credential_or_rate_limit_refusal_of_the_repeat_keeps_the_reference(central, status):
    user = _abandoned(central)
    first = CheckoutAttempt.objects.get()
    central.replies[("POST", "/v1/checkouts")] = (status, {"code": "secret_detail"})
    assert _checkout(user, {"product_id": "personal", "currency": "chf"}) == (502, {"detail": "payments_unavailable"})
    first.refresh_from_db()
    assert first.status == "open"
    assert central.paths == [("POST", "/v1/checkouts")]  # no sync after a refusal of the app itself
    del central.replies[("POST", "/v1/checkouts")]
    assert _checkout(user, {"product_id": "personal", "currency": "chf"})[1]["attempt"]["reference"] == first.reference


def test_an_attempt_without_an_end_lapses_after_a_day(central, monkeypatch):
    user = _abandoned(central)
    first = CheckoutAttempt.objects.get()
    assert first.expires_at is None
    travel(monkeypatch, timedelta(hours=23))
    assert attempt_status(first) == "open"
    travel(monkeypatch, timedelta(hours=25))
    assert attempt_status(first) == "expired"
    central.end_session(first.reference)
    sync_purchases()  # the scheduled run learns that the session ended
    status, body = _checkout(user, {"product_id": "personal", "currency": "chf"})
    assert (status, body["attempt"]["reference"] != first.reference) == (200, True)


def test_an_older_purchase_of_the_product_does_not_make_a_later_attempt_paid(central):
    user = make_user()
    central.purchases = [purchase(user, "old-package", kind="token_package", status="active")]
    sync_purchases()
    assert _checkout(user, {"product_id": "tokens-200", "currency": "chf"})[0] == 200
    attempt = CheckoutAttempt.objects.get()
    assert attempt_status(attempt) == "open"


def test_a_failed_attempt_never_reads_as_paid(central):
    user = make_user()
    central.replies[("POST", "/v1/checkouts")] = (409, {"code": "payments_refused"})
    assert _checkout(user, {"product_id": "tokens-200", "currency": "chf"})[0] == 409
    del central.replies[("POST", "/v1/checkouts")]
    central.purchases = [purchase(user, "later", kind="token_package", status="active")]
    sync_purchases()
    assert attempt_status(CheckoutAttempt.objects.get()) == "failed"


def test_a_running_subscription_is_never_repeated_nor_bought_twice(central):
    user = _abandoned(central)
    item = next(row for row in central.purchases if row["kind"] == "personal_monthly")
    central.purchases = [purchase(user, item["id"])]
    sync_purchases()
    central.calls.clear()
    assert _checkout(user, {"product_id": "personal", "currency": "chf"}) == (409, {"detail": "already_subscribed"})
    assert central.calls == []


def test_a_refused_first_call_marks_the_attempt_failed(central):
    central.replies[("POST", "/v1/checkouts")] = (409, {"code": "already_subscribed"})
    assert _checkout(make_user(), {"product_id": "personal", "currency": "chf"})[0] == 409
    assert CheckoutAttempt.objects.get().status == "failed"


def test_refusal_of_the_service_passes_through(central):
    central.replies[("POST", "/v1/checkouts")] = (409, {"code": "already_subscribed"})
    status, body = _checkout(make_user(), {"product_id": "personal", "currency": "chf"})
    assert (status, body) == (409, {"detail": "already_subscribed"})


@pytest.mark.parametrize("status", [401, 403, 429])
def test_credential_and_rate_limit_refusals_are_not_shown_as_the_users_own(central, status):
    central.replies[("POST", "/v1/checkouts")] = (status, {"code": "secret_detail"})
    assert _checkout(make_user(), {"product_id": "personal", "currency": "chf"}) == (
        502, {"detail": "payments_unavailable"})


@pytest.mark.parametrize("currency", [{}, {"currency": None}, {"currency": "gbp"}, {"currency": "CHF"},
                                      {"currency": 5}])
def test_missing_or_invalid_currency_is_refused(central, currency):
    status, body = _checkout(make_user(), {"product_id": "personal", **currency})
    assert (status, body) == (400, {"detail": "invalid_currency"})
    assert central.calls == []


@pytest.mark.parametrize("product_id,currency", [("missing", "chf"), ("trial", "chf"), ("tokens-200", "eur"),
                                                 (7, "chf")])
def test_unknown_product_is_refused(central, product_id, currency):
    status, body = _checkout(make_user(), {"product_id": product_id, "currency": currency})
    assert (status, body) == (400, {"detail": "unknown_product"})
    assert central.calls == []


def test_operator_may_not_purchase(central):
    operator = make_user("operator", is_superuser=True)
    status, body = _checkout(operator, {"product_id": "personal", "currency": "chf"})
    assert (status, body) == (403, {"detail": "purchase_not_allowed"})
    assert central.calls == []
