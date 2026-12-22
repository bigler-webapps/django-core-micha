"""After a full refund nothing of that purchase is spendable, reversed debits included, and the ledger balances."""
from datetime import timedelta

import pytest
from django.db.models import F, Sum

from django_core_micha.billing.metering import reserve_ai_cost
from django_core_micha.billing.metering_settlement import reverse_ai_settlement, settle_ai_reservation
from django_core_micha.billing.models import BillingTeam, TokenDebitSource, TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import debit_tokens, reverse_debit, token_balance
from django_core_micha.billing.tests.purchase_support import (
    TEAM_CATALOGUE, make_user, purchase, setup_central, travel,
)
from django_core_micha.billing.tests.team_support import paid_team, person

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


def _ledger_sum(**owner):
    entries = TokenEntry.objects.filter(**{f"account__{key}": value for key, value in owner.items()})
    return entries.aggregate(total=Sum("amount"))["total"]


def test_reversed_debits_give_nothing_of_a_refunded_purchase_back(central):
    user = make_user()
    subscription = purchase(user, "sub")
    package = purchase(user, "pack", kind="token_package", tokens=200)
    kept = purchase(user, "kept", kind="token_package", tokens=30)
    central.purchases = [subscription, package, kept]
    sync_purchases()
    debit_tokens(user, 120, purpose="use", reference="before")  # 100 of the subscription, 20 of a package
    debit_tokens(user, 190, purpose="use", reference="after")
    reverse_debit(user, reference="before", reason="fault")
    debit_tokens(user, 50, purpose="use", reference="again")  # spends restored tokens
    reverse_debit(user, reference="again", reason="fault")

    central.purchases = [dict(subscription, status="refunded"), dict(package, status="refunded"), kept]
    for _ in range(2):
        sync_purchases()
        assert token_balance(user) == _ledger_sum(user=user)
    assert token_balance(user) == 20  # what "after" left of the kept package
    reverse_debit(user, reference="after", reason="fault")
    reverse_debit(user, reference="after", reason="retry")
    sync_purchases()

    # "after" took what the package still had and possibly tokens of the kept one; only those come back.
    assert token_balance(user) == 30 == _ledger_sum(user=user)


def test_an_ai_settlement_reversal_after_the_refund_leaves_nothing_spendable(central, settings):
    settings.DCM_BILLING_FEATURES = []  # feature authorization is not the subject here
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"cost": {"input": "10000", "output": "0", "currency": "CHF"}}
    user = make_user()
    central.purchases = [purchase(user, "pack", kind="token_package", tokens=5)]
    sync_purchases()
    reserve_ai_cost(user, reference="call", purpose="use", model="cost", max_input_tokens=2, max_output_tokens=1)
    settle_ai_reservation(user, "call", input_tokens=2, output_tokens=0)
    central.purchases = [dict(central.purchases[0], status="refunded")]
    sync_purchases()

    assert reverse_ai_settlement(user, "call", reason="fault").tokens_restored == 2
    assert token_balance(user) == 0 == _ledger_sum(user=user)


def test_a_reversal_after_the_refund_of_a_team_purchase_leaves_the_pool_empty(central):
    payer = person("payer")
    team = paid_team(central, payer)
    debit_tokens(team, 100, purpose="use", reference="before")
    debit_tokens(team, 200, purpose="use", reference="after")
    reverse_debit(team, reference="before", reason="fault")

    central.purchases = [dict(central.purchases[0], status="refunded")]
    sync_purchases()
    reverse_debit(team, reference="after", reason="fault")
    sync_purchases()

    team = BillingTeam.objects.get()
    assert token_balance(team) == 0 == _ledger_sum(team=team)


def test_a_refund_removes_what_an_earlier_ai_settlement_reversal_restored(central, settings):
    settings.DCM_BILLING_FEATURES = []  # feature authorization is not the subject here
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"cost": {"input": "10000", "output": "0", "currency": "CHF"}}
    user = make_user()
    central.purchases = [purchase(user, "pack", kind="token_package", tokens=5)]
    sync_purchases()
    reserve_ai_cost(user, reference="call", purpose="use", model="cost", max_input_tokens=2, max_output_tokens=1)
    settle_ai_reservation(user, "call", input_tokens=2, output_tokens=0)
    assert reverse_ai_settlement(user, "call", reason="fault").tokens_restored == 2
    assert token_balance(user) == 5

    central.purchases = [dict(central.purchases[0], status="refunded")]
    sync_purchases()
    assert token_balance(user) == 0 == _ledger_sum(user=user)


@pytest.mark.parametrize("spent_before_the_refund", [0, 6])
def test_a_credit_of_a_refunded_and_a_kept_source_gives_the_kept_tokens_back_again(
        central, settings, spent_before_the_refund):
    settings.DCM_BILLING_FEATURES = []  # feature authorization is not the subject here
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"cost": {"input": "10000", "output": "0", "currency": "CHF"}}
    user = make_user()
    refunded = purchase(user, "refunded", kind="token_package", tokens=3)
    kept = purchase(user, "kept", kind="token_package", tokens=4)
    central.purchases = [refunded, kept]
    sync_purchases()
    reserve_ai_cost(user, reference="call", purpose="use", model="cost", max_input_tokens=5, max_output_tokens=1)
    settle_ai_reservation(user, "call", input_tokens=5, output_tokens=0)  # 3 of one package, 2 of the other
    reverse_ai_settlement(user, "call", reason="fault")  # one credit of 5 for both
    if spent_before_the_refund:  # the 2 the kept package still has, and 4 of that credit
        debit_tokens(user, spent_before_the_refund, purpose="use", reference="d-1")

    central.purchases = [dict(refunded, status="refunded"), kept]
    sync_purchases()
    if spent_before_the_refund:
        assert token_balance(user) == 0
    else:
        assert token_balance(user) == 4
        debit_tokens(user, 4, purpose="use", reference="d-1")  # the whole kept rest
    reverse_debit(user, reference="d-1", reason="fault")
    assert token_balance(user) == 4 == _ledger_sum(user=user)

    debit_tokens(user, 4, purpose="use", reference="d-2")  # and once more
    reverse_debit(user, reference="d-2", reason="fault")
    assert token_balance(user) == 4 == _ledger_sum(user=user)


def test_the_older_of_two_debits_of_a_restored_credit_takes_the_kept_tokens(central, settings):
    settings.DCM_BILLING_FEATURES = []  # feature authorization is not the subject here
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"cost": {"input": "10000", "output": "0", "currency": "CHF"}}
    user = make_user()
    refunded = purchase(user, "refunded", kind="token_package", tokens=3)
    kept = purchase(user, "kept", kind="token_package", tokens=4)
    central.purchases = [refunded, kept]
    sync_purchases()
    reserve_ai_cost(user, reference="call", purpose="use", model="cost", max_input_tokens=5, max_output_tokens=1)
    settle_ai_reservation(user, "call", input_tokens=5, output_tokens=0)  # 3 of one package, 2 of the other
    reverse_ai_settlement(user, "call", reason="fault")  # one credit of 5: 3 refunded tokens, 2 kept ones
    debit_tokens(user, 2, purpose="use", reference="rest")  # the older remainder of the kept package
    older = debit_tokens(user, 2, purpose="use", reference="older")  # both from the restored credit
    debit_tokens(user, 3, purpose="use", reference="newer")
    # Rewrite the older debit's rows, so the database's own row order is not the age order.
    TokenEntry.objects.filter(pk=older.pk).update(amount=F("amount"))
    TokenDebitSource.objects.filter(debit=older).update(amount=F("amount"))

    central.purchases = [dict(refunded, status="refunded"), kept]
    sync_purchases()
    assert token_balance(user) == 0
    reverse_debit(user, reference="older", reason="fault")
    assert token_balance(user) == 2 == _ledger_sum(user=user)
    reverse_debit(user, reference="newer", reason="fault")
    assert token_balance(user) == 2 == _ledger_sum(user=user)


def test_a_reversal_after_the_team_dissolved_leaves_the_pool_unspendable(central):
    team = paid_team(central, person("payer"))
    debit_tokens(team, 100, purpose="use", reference="d-1")
    central.purchases = [dict(central.purchases[0], status="ended")]
    sync_purchases()
    assert BillingTeam.objects.get().dissolved_at

    reverse_debit(team, reference="d-1", reason="fault")
    assert token_balance(team) == 0 == _ledger_sum(team=team)


def test_a_reversal_after_the_source_expired_records_the_expiry(central, monkeypatch):
    user = make_user()
    central.purchases = [purchase(user)]
    sync_purchases()
    debit_tokens(user, 100, purpose="use", reference="d-1")

    travel(monkeypatch, timedelta(days=40))
    restored = reverse_debit(user, reference="d-1", reason="fault")
    expiry = TokenEntry.objects.get(account__user=user, kind="expiry")
    assert (expiry.amount, expiry.reference) == (-100, f"expiry:{restored.pk}")
    assert token_balance(user) == 0 == _ledger_sum(user=user)
