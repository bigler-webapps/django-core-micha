"""The regular run and the availability of online payment."""
import time
from datetime import datetime, timezone
from threading import Thread
from urllib.parse import parse_qs

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import connection

from django_core_micha.shop.availability import availability
from django_core_micha.shop.models import ShopPayment, ShopSyncState
from django_core_micha.shop.sync import sync_payments

pytestmark = pytest.mark.django_db


def at(minute):
    return f"2027-01-01T10:{minute:02d}:00+00:00"


def read_until():
    return ShopSyncState.objects.get(environment="test").read_until


def list_queries(shop):
    return [parse_qs(call[1]) for call in shop.central.calls if call[0] == "list"]


def test_the_command_brings_payments_up_to_date_without_a_browser(shop):
    reference = shop.start().reference
    shop.central.set(reference, status="paid", url=None)
    call_command("shop_sync_payments")
    assert shop.row(reference).state == "paid" and shop.reactions.calls == [("paid", "7")]


def test_one_failing_payment_does_not_stop_the_others(shop):
    first, second = shop.start("1").reference, shop.start("2").reference
    shop.central.set(first, status="unheard-of")
    shop.central.set(second, status="expired", url=None)
    with pytest.raises(CommandError):
        call_command("shop_sync_payments")
    assert (shop.row(first).state, shop.row(second).state) == ("open", "expired")
    assert shop.reactions.calls == [("ended", "2")]


def test_rows_of_another_environment_are_left_alone(shop, settings):
    reference = shop.start().reference
    settings.BCO_PAYMENTS_ENVIRONMENT = "production"
    ShopPayment.objects.filter(reference=reference).update(state="paid")
    settings.BCO_PAYMENTS_ENVIRONMENT = "staging"
    sync_payments()
    assert shop.central.names() == ["create", "list"]
    assert shop.reactions.calls == []


def test_the_list_is_followed_by_its_cursor_and_asked_again_ten_minutes_before(shop):
    shop.central.pages = [
        {"payments": [shop.central.entry("a", updated_at=at(20))], "next": "page-2"},
        {"payments": [shop.central.entry("b", updated_at=at(30))], "next": None},
        {"payments": [], "next": None},
    ]
    sync_payments()
    sync_payments()
    first, second, third = list_queries(shop)
    assert first == {"updated_since": ["1970-01-01T00:00:00+00:00"]}
    assert second == {"cursor": ["page-2"]}
    assert third == {"updated_since": [at(20)]}
    assert read_until() == datetime(2027, 1, 1, 10, 30, tzinfo=timezone.utc)


def test_after_a_failed_page_only_stored_changes_count_as_read(shop):
    shop.central.pages = [{"payments": [shop.central.entry("a", updated_at=at(20))], "next": "page-2"},
                          TimeoutError()]
    assert sync_payments()["unavailable"] is True
    assert read_until() == datetime(2027, 1, 1, 10, 20, tzinfo=timezone.utc)


def test_an_entry_that_cannot_be_stored_is_read_again(shop):
    reference = shop.start().reference
    shop.central.fail["status"] = TimeoutError()
    shop.central.pages = [{"next": None, "payments": [
        shop.central.entry("broken", amount="12", updated_at=at(5)),
        shop.central.entry(reference, updated_at=at(30))]}]
    counts = sync_payments()
    assert counts["invalid"] == 1 and shop.row(reference).state == "paid"
    assert read_until() == datetime(2027, 1, 1, 10, 5, tzinfo=timezone.utc)


def test_an_entry_without_a_usable_time_keeps_the_time_read(shop):
    shop.central.pages = [{"next": None, "payments": [
        shop.central.entry("a", updated_at=at(20)),
        shop.central.entry("b", updated_at="soon"),
        shop.central.entry("c", updated_at=at(30))]}]
    sync_payments()
    assert read_until() is None


@pytest.mark.parametrize("cursors", [["page-2", "page-2"], [5]])
def test_an_unusable_cursor_ends_the_reading_and_is_counted(shop, cursors):
    shop.central.pages = [{"payments": [], "next": cursor} for cursor in cursors]
    assert sync_payments()["invalid"] == 1
    assert len(list_queries(shop)) == len(cursors)


@pytest.mark.django_db(transaction=True)
def test_simultaneous_runs_process_an_order_once(shop):
    reference = shop.start().reference
    shop.central.set(reference, status="paid", url=None)
    shop.reactions.effect = lambda name, payment: time.sleep(0.5)
    errors = []

    def run():
        try:
            sync_payments()
        except BaseException as exc:
            errors.append(exc)
        finally:
            connection.close()

    runs = [Thread(target=run) for _ in range(3)]
    for thread in runs:
        thread.start()
    for thread in runs:
        thread.join(20)
    assert not any(thread.is_alive() for thread in runs) and errors == []
    assert shop.reactions.calls == [("paid", "7")]


@pytest.mark.parametrize("answer,expected", [
    ("available", "available"), ("not_connected", "not_connected"), ("unavailable", "unavailable"),
    ("unheard-of", "unavailable"),
])
def test_availability_is_kept_for_a_short_time_and_waits_a_few_seconds(shop, answer, expected):
    shop.central.availability = answer
    assert availability() == availability() == expected
    assert shop.central.calls == [("availability", "", 3)]


def test_availability_without_a_connection_or_an_answer(shop, settings):
    shop.central.fail["availability"] = TimeoutError()
    assert availability() == "unavailable"
    cache.clear()
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = ""
    assert availability() == "not_connected"
