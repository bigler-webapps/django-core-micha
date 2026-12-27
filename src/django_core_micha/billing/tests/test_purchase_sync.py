"""Applying the central purchase list: grants once, refunds, end of access and tolerance of bad items."""
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from django_core_micha.billing.effective import resolve_effective_billing
from django_core_micha.billing.models import BillingTeam, CentralPurchase, TokenAccount, TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_state, debit_tokens, token_balance
from django_core_micha.billing.team_service import dissolve
from django_core_micha.billing.tests.purchase_support import (
    APP, TEAM, TEAM_CATALOGUE, make_user, purchase, setup_central, travel,
)
from django_core_micha.ai_policy.tests.ai_config_support import store_config

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


def test_every_run_fetches_the_whole_list(central):
    sync_purchases()
    sync_purchases()
    assert central.paths == [("GET", "/v1/purchases/")] * 2


def test_a_changed_failed_renewal_is_written_and_an_unchanged_state_is_not_written_again(central):
    user = make_user()
    failed = "2026-12-01T10:00:00+00:00"
    central.purchases = [purchase(user)]
    sync_purchases()
    stamp = CentralPurchase.objects.get().updated_at

    sync_purchases()  # nothing changed
    assert CentralPurchase.objects.get().updated_at == stamp

    central.purchases = [dict(central.purchases[0], renewal_failed_at=failed)]  # same update time, only the value
    sync_purchases()
    row = CentralPurchase.objects.get()
    assert row.renewal_failed_at.isoformat() == failed and row.updated_at > stamp
    stamp = row.updated_at

    sync_purchases()  # the same value again
    assert CentralPurchase.objects.get().updated_at == stamp
    assert token_balance(user) == 100


def test_an_unusable_failed_renewal_never_keeps_a_new_state_from_being_applied(central):
    user = make_user()
    central.purchases = [purchase(user, renewal_failed_at="2026-12-01T10:00:00+00:00")]
    sync_purchases()
    later = (timezone.now() + timedelta(seconds=5)).isoformat()
    central.purchases = [dict(central.purchases[0], status="cancel_scheduled", renewal_failed_at="garbage",
                              updated_at=later)]
    assert sync_purchases()["applied"] == 1
    row = CentralPurchase.objects.get()
    assert (row.status, row.renewal_failed_at) == ("cancel_scheduled", None)


def test_active_subscription_grants_once_per_period(central):
    user = make_user()
    start = timezone.now() - timedelta(days=1)
    central.purchases = [purchase(user, start=start)]
    assert sync_purchases()["applied"] == 1
    assert token_balance(user) == 100
    assert access_state(user).status == "active"
    debit_tokens(user, 40, purpose="use", reference="d-1")

    sync_purchases()  # a re-poll neither grants again nor refills what was spent
    assert token_balance(user) == 60
    assert TokenEntry.objects.filter(account__user=user, kind="grant").count() == 1

    next_start = start + timedelta(days=30)
    central.purchases = [purchase(user, start=next_start)]
    sync_purchases()
    sync_purchases()
    grants = TokenEntry.objects.filter(account__user=user, kind="grant").order_by("expires_at")
    assert [(grant.amount, grant.expires_at) for grant in grants] == [
        (100, next_start + timedelta(days=2)), (100, next_start + timedelta(days=32))]
    assert CentralPurchase.objects.count() == 1


def test_token_package_grants_once_without_expiry(central):
    user = make_user()
    central.purchases = [purchase(user, kind="token_package", tokens=200)]
    sync_purchases()
    sync_purchases()
    entry = TokenEntry.objects.get(account__user=user)
    assert (entry.kind, entry.amount, entry.remaining, entry.expires_at) == ("purchase", 200, 200, None)
    assert token_balance(user) == 200


def test_refund_removes_the_remaining_tokens_of_that_purchase_and_ends_access(central):
    user = make_user()
    start = timezone.now() - timedelta(days=1)
    subscription = purchase(user, "sub", start=start)
    refunded_package = purchase(user, "pack-refunded", kind="token_package", tokens=200)
    kept_package = purchase(user, "pack-kept", kind="token_package", tokens=30)
    central.purchases = [subscription, refunded_package, kept_package]
    sync_purchases()
    debit_tokens(user, 25, purpose="use", reference="d-1")  # taken from the expiring subscription tokens

    central.purchases = [dict(subscription, status="refunded"), dict(refunded_package, status="refunded"),
                         kept_package]
    sync_purchases()
    assert token_balance(user) == 30
    assert access_state(user).status == "read_only"
    removed = sorted(TokenEntry.objects.filter(account__user=user, kind="expiry").values_list("amount", flat=True))
    assert removed == [-200, -75]

    refunded_at = CentralPurchase.objects.get(purchase_id="sub").refunded_at
    sync_purchases()
    assert token_balance(user) == 30
    assert TokenEntry.objects.filter(account__user=user, kind="expiry").count() == 2
    assert CentralPurchase.objects.get(purchase_id="sub").refunded_at == refunded_at


def test_refunded_purchase_seen_first_as_refunded_grants_nothing(central):
    user = make_user()
    central.purchases = [purchase(user, status="refunded"),
                         purchase(user, "p-2", kind="token_package", status="refunded")]
    assert sync_purchases()["applied"] == 2
    assert token_balance(user) == 0


def test_cancel_scheduled_keeps_access_until_the_period_end(central, monkeypatch):
    user = make_user()
    central.purchases = [purchase(user, status="cancel_scheduled")]
    sync_purchases()
    state = access_state(user)
    assert (state.status, state.source) == ("active", "subscription")
    assert token_balance(user) == 100

    travel(monkeypatch, timedelta(days=30))
    assert access_state(user).status == "read_only"
    assert token_balance(user) == 0


def test_ended_subscription_ends_access(central):
    user = make_user()
    item = purchase(user)
    central.purchases = [item]
    sync_purchases()
    central.purchases = [dict(item, status="ended")]
    sync_purchases()
    assert CentralPurchase.objects.get().status == "ended"
    assert access_state(user).status == "read_only"


def test_pending_team_purchase_is_stored_but_grants_nothing(central):
    user = make_user()
    central.purchases = [purchase(user, kind="team_monthly", status="pending", period_start=None, period_end=None)]
    assert sync_purchases()["applied"] == 1
    assert CentralPurchase.objects.get().kind == "team_monthly"
    assert not BillingTeam.objects.exists()
    assert not TokenEntry.objects.exists()
    assert access_state(user).status == "read_only"


def test_a_team_purchase_without_tokens_has_a_team_and_features_but_no_grant(central):
    store_config(catalogue=list(TEAM_CATALOGUE))
    user = make_user()
    central.purchases = [purchase(user, kind="team_monthly", product_id=TEAM["id"], tokens=0)]
    assert sync_purchases()["applied"] == 1
    assert BillingTeam.objects.get().payer == user
    assert set(resolve_effective_billing(app=APP, user=user).features) == {"voice"}
    assert not TokenEntry.objects.exists()


def test_a_refunded_team_purchase_later_reported_active_creates_no_team_and_no_pool(central):
    user = make_user()
    item = purchase(user, kind="team_monthly", product_id=TEAM["id"], status="refunded",
                    updated_at="2026-05-01T00:00:00Z")
    central.purchases = [item]
    sync_purchases()
    central.purchases = [dict(item, status="active", updated_at="2026-05-02T00:00:00Z")]
    sync_purchases()
    assert not BillingTeam.objects.exists()
    assert not TokenAccount.objects.exists()


def test_running_team_purchase_without_its_period_is_invalid(central):
    central.purchases = [purchase(make_user(), kind="team_monthly", period_end=None)]
    assert sync_purchases()["invalid"] == 1
    assert not CentralPurchase.objects.exists()


def test_unknown_kind_and_unknown_account_are_ignored(central):
    user = make_user()
    central.purchases = [purchase(user, "k", kind="annual"),
                         purchase(user, "a", account_ref="999999999"),
                         purchase(user, "b", account_ref="not-a-key"),
                         purchase(user, "c", account_ref=f"0{user.pk}")]
    counts = sync_purchases()
    assert (counts["ignored"], counts["applied"], counts["invalid"]) == (4, 0, 0)
    assert not CentralPurchase.objects.exists()
    assert not TokenEntry.objects.exists()


def test_invalid_items_are_skipped_without_aborting_the_others(central):
    user = make_user()
    invalid = [None, "text", {}, purchase(user, "1", status="paused"), purchase(user, "2", tokens=-1),
               purchase(user, "3", tokens="100"), purchase(user, "4", period_start="2026-02-31T00:00:00Z"),
               purchase(user, "5", period_end="2026-05-01T00:00:00"), purchase(user, "6", period_end=None),
               purchase(user, "x" * 201)]
    central.purchases = [*invalid, purchase(user, "good")]
    counts = sync_purchases()
    assert (counts["invalid"], counts["applied"], counts["failed"]) == (len(invalid), 1, 0)
    assert list(CentralPurchase.objects.values_list("purchase_id", flat=True)) == ["good"]
    assert token_balance(user) == 100


def test_values_that_would_break_a_lookup_never_block_the_other_items(central):
    user = make_user()
    central.purchases = [purchase(user, "nul\x00id"), purchase(user, "lone\ud800id"),
                         purchase(user, "too-big", account_ref=str(2**63)),
                         purchase(user, "padded", account_ref=f"0{user.pk}"), purchase(user, "good")]
    counts = sync_purchases()
    assert (counts["invalid"], counts["ignored"], counts["applied"], counts["failed"]) == (2, 2, 1, 0)
    assert list(CentralPurchase.objects.values_list("purchase_id", flat=True)) == ["good"]
    assert token_balance(user) == 100


def test_an_active_team_purchase_with_a_dissolved_team_is_not_revived_and_writes_nothing(central):
    central.purchases = [purchase(make_user(), kind="team_monthly", product_id=TEAM["id"])]
    sync_purchases()
    dissolve(BillingTeam.objects.get())
    with CaptureQueriesContext(connection) as captured:
        assert sync_purchases()["applied"] == 1
    assert all(query["sql"].lstrip().upper().startswith("SELECT") for query in captured.captured_queries)
    assert BillingTeam.objects.get().dissolved_at


def test_purchase_moving_to_another_account_fails_without_aborting_the_others(central):
    owner, other = make_user("owner"), make_user("other")
    central.purchases = [purchase(owner, "moved")]
    sync_purchases()
    central.purchases = [purchase(other, "moved"), purchase(other, "own")]
    counts = sync_purchases()
    assert (counts["failed"], counts["applied"]) == (1, 1)
    assert CentralPurchase.objects.get(purchase_id="moved").user == owner
    assert token_balance(other) == 100


def test_an_older_snapshot_never_overwrites_a_newer_state(central):
    user = make_user()
    item = purchase(user)
    older = dict(item, updated_at="2026-05-01T00:00:00Z")
    newer = dict(item, status="cancel_scheduled", updated_at="2026-05-02T00:00:00Z")
    central.purchases = [newer]
    sync_purchases()
    central.purchases = [older]
    sync_purchases()
    assert CentralPurchase.objects.get().status == "cancel_scheduled"


def test_a_refund_is_final_even_when_a_stale_list_says_active(central):
    user = make_user()
    item = purchase(user)
    central.purchases = [dict(item, status="refunded", updated_at="2026-05-02T00:00:00Z")]
    sync_purchases()
    central.purchases = [dict(item, status="active", updated_at="2026-05-03T00:00:00Z")]
    sync_purchases()
    assert CentralPurchase.objects.get().status == "refunded"
    assert access_state(user).status == "read_only"
    assert token_balance(user) == 0


@pytest.mark.parametrize("failure", ["outage", "server_error", "no_credential"])
def test_unavailable_service_is_reported(central, settings, failure):
    if failure == "outage":
        central.down = True
    elif failure == "server_error":
        central.replies[("GET", "/v1/purchases/")] = (503, {})
    else:
        settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = ""
    counts = sync_purchases()
    assert counts["unavailable"] is True
    assert counts["applied"] == 0
