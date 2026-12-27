"""Cancel and resume of the signed-in user's own central purchase."""
import json
from datetime import timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from django_core_micha.billing import views
from django_core_micha.billing.models import CentralPurchase
from django_core_micha.billing.purchase_actions import PurchaseActionError, cancel, resume
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_end, access_state, entitled, token_balance
from django_core_micha.billing.tests.purchase_support import make_user, purchase, setup_central

pytestmark = pytest.mark.django_db

ACTIONS = [(cancel, "cancel", "active", "cancel_scheduled"), (resume, "resume", "cancel_scheduled", "active")]


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


def _synced(central, user, status):
    item = purchase(user, status=status)
    central.purchases = [item]
    sync_purchases()
    central.calls.clear()
    return item


@pytest.mark.parametrize("action,operation,before,after", ACTIONS)
def test_action_reaches_the_service_and_stores_the_returned_state(central, action, operation, before, after):
    user = make_user()
    item = _synced(central, user, before)
    central.replies[("POST", f"/v1/purchases/p-1/{operation}")] = (200, dict(item, status=after))
    row = action(user, "p-1")
    assert central.paths == [("POST", f"/v1/purchases/p-1/{operation}")]
    assert row.status == after
    assert CentralPurchase.objects.get().status == after
    assert token_balance(user) == 100  # the running period is not granted a second time


def test_cancelling_a_failed_renewal_ends_the_subscription_at_once(central):
    user = make_user()
    failed = "2026-12-01T10:00:00+00:00"
    item = purchase(user, renewal_failed_at=failed)
    central.purchases = [item]
    sync_purchases()
    assert CentralPurchase.objects.get().renewal_failed_at is not None
    central.replies[("POST", "/v1/purchases/p-1/cancel")] = (
        200, dict(item, status="ended", renewal_failed_at=failed, updated_at=(timezone.now() + timedelta(seconds=5)).isoformat()))
    row = cancel(user, "p-1")
    assert (row.status, row.renewal_failed_at) == ("ended", None)
    assert access_state(user).status == "read_only"
    assert not CentralPurchase.objects.filter(entitled(timezone.now())).exists()
    assert not CentralPurchase.objects.filter(status__in=CentralPurchase.ENTITLING).exists()  # a new subscription may start


def _newer():
    return (timezone.now() + timedelta(seconds=5)).isoformat()


def test_resume_stores_the_failed_renewal_and_a_null_answer_clears_it(central):
    user = make_user()
    item = _synced(central, user, "cancel_scheduled")
    failed = "2026-12-01T10:00:00+00:00"
    central.replies[("POST", "/v1/purchases/p-1/resume")] = (
        200, dict(item, status="active", renewal_failed_at=failed, updated_at=_newer()))
    assert resume(user, "p-1").renewal_failed_at == parse_datetime(failed)
    assert CentralPurchase.objects.get().renewal_failed_at == parse_datetime(failed)
    central.replies[("POST", "/v1/purchases/p-1/resume")] = (
        200, dict(item, status="active", renewal_failed_at=None, updated_at=(timezone.now() + timedelta(seconds=10)).isoformat()))
    assert resume(user, "p-1").renewal_failed_at is None
    assert CentralPurchase.objects.get().renewal_failed_at is None


def _post(view, user):
    request = RequestFactory().post("/purchase/p-1/")
    request.user = user
    response = view(request, "p-1")
    assert response.status_code == 200
    return json.loads(response.content)


def test_cancel_view_body_carries_no_failed_renewal_and_no_access_end_when_ended(central):
    user = make_user()
    item = _synced(central, user, "active")
    central.replies[("POST", "/v1/purchases/p-1/cancel")] = (200, dict(item, status="ended", updated_at=_newer()))
    body = _post(views.purchase_cancel, user)
    assert (body["status"], body["renewal_failed_at"], body["access_until"]) == ("ended", None, None)


def test_resume_view_body_carries_the_failed_renewal_and_the_access_end(central):
    user = make_user()
    failed = "2026-12-01T10:00:00+00:00"
    item = _synced(central, user, "cancel_scheduled")
    central.replies[("POST", "/v1/purchases/p-1/resume")] = (
        200, dict(item, status="active", renewal_failed_at=failed, updated_at=_newer()))
    body = _post(views.purchase_resume, user)
    period_end = CentralPurchase.objects.get().period_end
    assert body["renewal_failed_at"] == parse_datetime(failed).isoformat()
    assert body["access_until"] == access_end("active", period_end).isoformat()


def test_a_new_checkout_starts_after_the_failed_renewal_was_cancelled(central):
    user = make_user()
    item = purchase(user, renewal_failed_at="2026-12-01T10:00:00+00:00")
    central.purchases = [item]
    sync_purchases()
    ended = dict(item, status="ended", updated_at=(timezone.now() + timedelta(seconds=5)).isoformat())
    central.replies[("POST", "/v1/purchases/p-1/cancel")] = (200, ended)
    central.purchases = [ended]  # the service holds it as ended too, or it would refuse the second subscription
    cancel(user, "p-1")
    request = RequestFactory().post("/checkout/", data=json.dumps({"product_id": "personal", "currency": "chf"}),
                                    content_type="application/json")
    request.user = user
    assert views.checkout(request).status_code == 200


@pytest.mark.parametrize("action,operation,before,after", ACTIONS)
def test_refusal_code_passes_through_and_the_state_stays(central, action, operation, before, after):
    user = make_user()
    _synced(central, user, before)
    central.replies[("POST", f"/v1/purchases/p-1/{operation}")] = (409, {"code": "period_over"})
    with pytest.raises(PurchaseActionError) as error:
        action(user, "p-1")
    assert (error.value.code, error.value.status) == ("period_over", 409)
    assert CentralPurchase.objects.get().status == before


@pytest.mark.parametrize("status", [401, 403, 429])
@pytest.mark.parametrize("action,operation,before,after", ACTIONS)
def test_credential_and_rate_limit_refusals_are_not_shown_as_the_users_own(
        central, action, operation, before, after, status):
    user = make_user()
    _synced(central, user, before)
    central.replies[("POST", f"/v1/purchases/p-1/{operation}")] = (status, {"code": "secret_detail"})
    with pytest.raises(PurchaseActionError) as error:
        action(user, "p-1")
    assert (error.value.code, error.value.status) == ("payments_unavailable", 502)


@pytest.mark.parametrize("action,operation,before,after", ACTIONS)
def test_another_users_purchase_is_not_found_and_makes_no_call(central, action, operation, before, after):
    _synced(central, make_user("owner"), before)
    with pytest.raises(PurchaseActionError) as error:
        action(make_user("stranger"), "p-1")
    assert (error.value.code, error.value.status) == ("purchase_not_found", 404)
    assert central.calls == []
    assert CentralPurchase.objects.get().status == before


def test_answer_about_another_account_is_not_stored(central):
    user, other = make_user("owner"), make_user("other")
    item = _synced(central, user, "active")
    central.replies[("POST", "/v1/purchases/p-1/cancel")] = (
        200, dict(item, account_ref=str(other.pk), status="cancel_scheduled"))
    with pytest.raises(PurchaseActionError) as error:
        cancel(user, "p-1")
    assert error.value.status == 502
    assert CentralPurchase.objects.get().status == "active"
