"""Start, state, reactions and taking back of a shop payment, against a double of BCO."""
import time
from threading import Event, Thread

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from django_core_micha.billing.central_payments import set_transport
from django_core_micha.shop.models import ShopPayment
from django_core_micha.shop.payments import ShopPaymentError, cancel_payment, read_payment, unprocessed_payments
from django_core_micha.shop.sync import sync_payments

pytestmark = pytest.mark.django_db


class Interrupted(BaseException):
    """The process dies while BCO is asked."""


def read_again(shop, reference):
    shop.age(reference, asked_at=11)
    return read_payment(reference)


def test_start_stores_the_payment_and_the_same_order_gets_it_again(shop):
    first = shop.start()
    assert first.status == "open" and first.url == f"https://pay.example/{first.reference}"
    assert len(first.reference) >= 40
    assert shop.central.calls[0][1] == {"payment_ref": first.reference, "amount": 1250, "label": "A-1",
                                        "locale": "de", "return_context": "shop"}
    assert shop.start(amount="12.5") == first
    assert shop.central.names() == ["create"]
    with pytest.raises(ShopPaymentError) as error:
        shop.start(amount="12.55")
    assert error.value.code == "amount_changed"


@pytest.mark.parametrize("changes,code", [
    ({"amount": "0.49"}, "invalid_amount"), ({"amount": "10000.01"}, "invalid_amount"),
    ({"amount": "1.234"}, "invalid_amount"), ({"amount": 12.5}, "invalid_amount"),
    ({"amount": "NaN"}, "invalid_amount"), ({"order_number": ""}, "invalid_order_number"),
    ({"order_number": "x" * 41}, "invalid_order_number"),
    ({"order_key": ""}, "invalid_order_key"), ({"order_key": "x" * 65}, "invalid_order_key"),
    ({"order_key": "a\x00b"}, "invalid_order_key"), ({"order_key": 1.5}, "invalid_order_key"),
    ({"order_key": None}, "invalid_order_key"), ({"order_key": True}, "invalid_order_key"),
])
def test_limits_are_checked_before_anything_is_stored_or_sent(shop, changes, code):
    with pytest.raises(ShopPaymentError) as error:
        shop.start(**changes)
    assert error.value.code == code
    assert not ShopPayment.objects.exists() and shop.central.calls == []


def test_limits_themselves_pass_and_another_language_is_sent_as_english(shop):
    shop.start("1", "0.50", "x" * 40, "it")
    shop.start("2", "10000.00")
    assert [call[1]["amount"] for call in shop.central.calls] == [50, 1_000_000]
    assert shop.central.calls[0][1]["locale"] == "en"


def test_an_integer_order_key_is_stored_as_text(shop):
    first = shop.start(order_key=7)
    assert ShopPayment.objects.get().order_key == "7"
    assert shop.start(order_key="7") == first


@pytest.mark.parametrize("failure,code", [
    ((409, "shop_not_connected"), "shop_not_connected"), ((409, "payments_refused"), "payments_refused"),
    ((409, "idempotency_key_reused"), "idempotency_key_reused"), ((503, "payments_unavailable"), "payments_unavailable"),
    ((401, "unauthorized"), "payments_unavailable"), (TimeoutError(), "payments_unavailable"),
])
def test_a_refused_or_unanswered_opening_is_expired_at_once(shop, failure, code):
    shop.central.fail["create"] = failure
    with pytest.raises(ShopPaymentError) as error:
        shop.start()
    assert error.value.code == code
    assert error.value.status == (503 if code == "payments_unavailable" else 409)
    assert ShopPayment.objects.get().state == "expired"
    assert shop.reactions.calls == [("ended", "7")]
    again = shop.start()
    assert (again.status, again.url) == ("expired", None)
    assert shop.central.names() == ["create"]


def test_an_open_answer_without_an_address_counts_as_no_answer(shop):
    answer = shop.central._create
    shop.central._create = lambda body, query: (200, {**answer(body, query)[1], "url": None})
    with pytest.raises(ShopPaymentError):
        shop.start()
    assert ShopPayment.objects.get().state == "expired"


def test_an_interrupted_start_opens_the_same_payment_again(shop):
    shop.central.fail["create"] = Interrupted()
    with pytest.raises(Interrupted):
        shop.start()
    stored = ShopPayment.objects.get()
    assert (stored.state, stored.url) == ("open", "")
    shop.central.fail.clear()
    again = shop.start(order_number="B-2", language="fr")
    assert again.reference == stored.reference and again.url
    assert shop.central.calls[0][1] == shop.central.calls[1][1]  # the stored content, not the new one


def test_an_interrupted_start_that_expired_at_bco_is_returned_again(shop):
    shop.central.fail["create"] = Interrupted()
    with pytest.raises(Interrupted):
        shop.start()
    reference = ShopPayment.objects.get().reference
    shop.central.payments[reference] = shop.central.entry(reference, status="expired")
    shop.central.fail.clear()
    first = shop.start()
    assert (first.reference, first.status, first.url) == (reference, "expired", None)
    assert shop.start() == first
    assert shop.reactions.calls == [("ended", "7")]


def test_an_interrupted_start_ends_after_ten_minutes(shop):
    shop.central.fail["create"] = Interrupted()
    with pytest.raises(Interrupted):
        shop.start()
    reference = ShopPayment.objects.get().reference
    sync_payments()
    assert shop.row(reference).state == "open"
    shop.age(reference, created_at=601)
    sync_payments()
    assert shop.row(reference).state == "expired"
    assert shop.reactions.calls == [("ended", "7")]


@pytest.mark.django_db(transaction=True)
def test_a_second_start_waits_for_the_running_one(shop):
    entered, release, results, errors = Event(), Event(), [], []

    def transport(*args):
        if args[1] == "/v1/shop-payments":
            entered.set()
            release.wait(10)
        return shop.central(*args)

    def run():
        try:
            results.append(shop.start())
        except BaseException as exc:
            errors.append(exc)
        finally:
            connection.close()

    set_transport(transport)
    first, second = Thread(target=run), Thread(target=run)
    first.start()
    assert entered.wait(10)
    second.start()
    time.sleep(0.5)
    assert results == []
    release.set()
    first.join(10)
    second.join(10)
    assert not first.is_alive() and not second.is_alive() and errors == []
    assert len(results) == 2 and results[0] == results[1] and results[0].url
    assert shop.central.names() == ["create"]


def test_paid_with_the_expected_amount_reaches_the_app_once(shop):
    reference = shop.start().reference
    shop.central.set(reference, status="processing", url=None)
    assert read_again(shop, reference).state == "processing"
    assert shop.reactions.calls == []
    shop.central.set(reference, status="paid", paid_at="2027-01-01T10:00:00+00:00")
    assert read_again(shop, reference).state == "paid"
    sync_payments()
    assert shop.reactions.calls == [("paid", "7")]
    assert not unprocessed_payments().exists()


def test_a_processing_payment_never_goes_back_to_open(shop):
    reference = shop.start().reference
    shop.central.set(reference, status="processing", url=None)
    assert read_again(shop, reference).state == "processing"
    shop.central.set(reference, status="open", url=f"https://pay.example/{reference}")
    assert read_again(shop, reference).state == "processing"
    sync_payments()
    assert shop.row(reference).state == "processing"


def test_an_older_status_answer_keeps_the_stored_refund_and_dispute(shop):
    reference = shop.start().reference

    def transport(method, path, *args):
        answer = shop.central(method, path, *args)
        if path == "/v1/shop-payments/status":  # the list stores the change before the answer is applied
            ShopPayment.objects.filter(reference=reference).update(state="paid", refunded_amount=500, disputed=True)
        return answer

    set_transport(transport)
    row = read_again(shop, reference)
    assert (row.state, row.refunded_amount, row.disputed) == ("paid", 500, True)


def test_another_amount_leaves_the_order_unpaid_and_tells_the_operator(shop, caplog):
    reference = shop.start().reference
    shop.central.set(reference, status="paid", amount=1200, url=None)
    assert read_again(shop, reference).state == "processing"
    assert shop.reactions.calls == []
    assert any(record.levelname == "ERROR" and "1200" in record.getMessage() for record in caplog.records)
    assert cancel_payment(reference).state == "processing"


def test_only_bco_ends_a_payment(shop):
    reference = shop.start().reference
    shop.central.set(reference, expires_at="2020-01-01T00:00:00+00:00")
    assert read_again(shop, reference).state == "open"
    del shop.central.payments[reference]  # unknown to BCO, but the app had the address
    assert read_again(shop, reference).state == "open"
    sync_payments()
    assert shop.row(reference).state == "open"
    shop.central.payments[reference] = shop.central.entry(reference, status="expired")
    assert read_again(shop, reference).state == "expired"
    assert shop.reactions.calls == [("ended", "7")]


def test_money_for_an_ended_payment_is_not_processed_and_told_once(shop):
    reference = shop.start().reference
    assert cancel_payment(reference).state == "cancelled"
    shop.central.set(reference, status="paid")
    sync_payments()
    sync_payments()
    assert shop.row(reference).state == "cancelled"
    assert shop.reactions.calls == [("ended", "7"), ("late_money", "7")]


def test_an_unknown_paid_payment_is_stored_and_told_once_in_production(shop, settings):
    settings.BCO_PAYMENTS_ENVIRONMENT = "production"
    shop.central.payments["lost"] = shop.central.entry("lost", amount=990, label="A-9")
    shop.central.payments["waiting"] = shop.central.entry("waiting", status="open")
    told = []
    shop.reactions.effect = lambda name, payment: told.append(
        (name, payment.order_number, str(payment.amount_chf), payment.paid_at is not None))
    sync_payments()
    sync_payments()
    assert told == [("unknown_paid", "A-9", "9.90", True)]
    assert ShopPayment.objects.get().order_key is None
    assert not unprocessed_payments().exists()


def test_an_unknown_paid_payment_is_only_logged_outside_production(shop, caplog):
    shop.central.payments["lost"] = shop.central.entry("lost")
    sync_payments()
    assert not ShopPayment.objects.exists() and shop.reactions.calls == []
    assert any("Unknown paid shop payment" in record.getMessage() for record in caplog.records)


def test_a_failing_reaction_changes_nothing_is_told_once_and_tried_again(shop):
    def effect(name, payment):
        if name == "paid":
            get_user_model().objects.create_user(username="written-by-the-reaction")

    reference = shop.start().reference
    shop.reactions.effect, shop.reactions.failing = effect, {"paid"}
    shop.central.set(reference, status="paid", url=None)
    assert read_again(shop, reference).state == "paid"
    assert sync_payments()["reactions_failed"] == 1
    assert shop.reactions.calls == [("failed", "7", "paid")]
    assert not get_user_model().objects.exists()
    assert [row.reference for row in unprocessed_payments()] == [reference]
    shop.reactions.failing = set()
    sync_payments()
    sync_payments()
    assert shop.reactions.names() == ["failed", "paid"]
    assert get_user_model().objects.count() == 1 and not unprocessed_payments().exists()


def test_refunds_and_disputes_reach_the_app_when_they_change(shop):
    reference = shop.start().reference
    shop.central.set(reference, status="paid", url=None)
    sync_payments()
    shop.central.set(reference, refunded_amount=500)
    sync_payments()
    sync_payments()
    shop.central.set(reference, refunded_amount=1250, disputed=True)
    sync_payments()
    sync_payments()
    assert shop.reactions.names() == ["paid", "refunded", "refunded", "disputed"]
    assert str(shop.row(reference).refunded_amount_chf) == "12.50"


@pytest.mark.parametrize("status,state,told", [
    ("open", "cancelled", [("ended", "7")]), ("paid", "paid", [("paid", "7")]), ("processing", "processing", []),
])
def test_taking_back_cancels_only_what_bco_expires(shop, status, state, told):
    reference = shop.start().reference
    shop.central.set(reference, status=status)
    assert cancel_payment(reference).state == state
    assert shop.central.names()[-1] == "expire"
    assert shop.reactions.calls == told


@pytest.mark.parametrize("failure", [TimeoutError(), (404, "not_found"), (409, "payments_refused")])
def test_taking_back_changes_nothing_without_an_answer(shop, failure):
    reference = shop.start().reference
    shop.central.fail["expire"] = failure
    with pytest.raises(ShopPaymentError) as error:
        cancel_payment(reference)
    assert (error.value.code, error.value.status) == ("payments_unavailable", 503)
    assert shop.row(reference).state == "open" and shop.reactions.calls == []


def test_an_unknown_reference_is_none(shop):
    assert read_payment("unknown") is None and cancel_payment("unknown") is None
    assert shop.central.calls == []
