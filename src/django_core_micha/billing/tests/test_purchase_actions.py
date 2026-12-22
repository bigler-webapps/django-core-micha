"""Cancel and resume of the signed-in user's own central purchase."""
import pytest

from django_core_micha.billing.models import CentralPurchase
from django_core_micha.billing.purchase_actions import PurchaseActionError, cancel, resume
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import token_balance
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
