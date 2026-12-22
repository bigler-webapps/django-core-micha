"""A repeated sync: nothing unchanged is written, stale or undated items never apply, no missing effect is skipped."""
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from django_core_micha.billing.models import BillingTeam, CentralPurchase, TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_state, token_balance
from django_core_micha.billing.tests.purchase_support import (
    TEAM_CATALOGUE, make_user, purchase, setup_central,
)
from django_core_micha.billing.tests.team_support import paid_team, person, team_purchase

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


def _second_run(central):
    sync_purchases()
    with CaptureQueriesContext(connection) as captured:
        counts = sync_purchases()
    assert counts["applied"] == len(central.purchases)
    assert all(query["sql"].lstrip().upper().startswith("SELECT") and "FOR UPDATE" not in query["sql"].upper()
               for query in captured.captured_queries)
    return len(captured.captured_queries)


def test_an_unchanged_run_writes_nothing_and_its_queries_do_not_grow(central):
    user, payer = make_user(), person("payer")
    central.purchases = [purchase(user, "p-0", kind="token_package")]
    one = _second_run(central)
    central.purchases += [purchase(user, f"p-{number}", kind="token_package") for number in range(1, 100)]
    assert _second_run(central) == one

    ended = purchase(user, "ended-team", kind="team_monthly", product_id="team", status="ended")
    central.purchases += [team_purchase(payer), ended]
    _second_run(central)  # unchanged team purchases write nothing either


def test_a_period_that_was_never_granted_is_not_skipped(central):
    user = make_user()
    central.purchases = [purchase(user)]
    sync_purchases()
    TokenEntry.objects.all().delete()
    CentralPurchase.objects.update(granted_period_start=None)
    sync_purchases()
    assert token_balance(user) == 100


@pytest.mark.parametrize("old_first", [True, False], ids=["ended_item_first", "waiting_item_first"])
def test_a_second_team_purchase_gets_its_team_once_the_first_ended(central, old_first):
    payer = person("payer")
    paid_team(central, payer)
    second = team_purchase(payer, "team-2")
    central.purchases.append(second)
    sync_purchases()
    assert BillingTeam.objects.count() == 1  # it waits while the first team is live

    ended = dict(central.purchases[0], status="ended")
    central.purchases = [ended, second] if old_first else [second, ended]
    sync_purchases()
    team = BillingTeam.objects.get(dissolved_at__isnull=True)
    assert (team.purchase.purchase_id, token_balance(team)) == ("team-2", 1000)


@pytest.mark.parametrize("updated_at", [None, "", "yesterday", "2026-05-01T00:00:00"])
def test_an_item_without_a_valid_update_time_is_invalid(central, updated_at):
    central.purchases = [purchase(make_user(), updated_at=updated_at)]
    counts = sync_purchases()
    assert (counts["invalid"], counts["applied"]) == (1, 0)
    assert not CentralPurchase.objects.exists()


@pytest.mark.parametrize("status", ["ended", "refunded"])
def test_an_older_list_never_revives_a_purchase_that_is_over(central, status):
    user = make_user()
    item = purchase(user, status="active", updated_at="2026-05-01T00:00:00Z")
    central.purchases = [dict(item, status=status, updated_at="2026-05-02T00:00:00Z")]
    sync_purchases()
    central.purchases = [item]
    sync_purchases()
    assert CentralPurchase.objects.get().status == status
    assert access_state(user).status == "read_only"
