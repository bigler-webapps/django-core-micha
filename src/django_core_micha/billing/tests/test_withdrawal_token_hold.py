"""DCM-SEC-11: a central withdrawal refunds exactly what the customer has not used (token hold at request)."""
from datetime import timedelta
import json
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from django_core_micha.billing.central_withdrawal import flush_pending_withdrawals
from django_core_micha.billing.declarations import create_owner_declaration
from django_core_micha.billing.models import Contract, Declaration, Purchase, Refund, TokenEntry
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.payment_delivery_refunds import release_withdrawal_tokens
from django_core_micha.billing.services import InsufficientTokens, debit_tokens, token_balance
from django_core_micha.billing.tests.test_central_withdrawal import catalogue, prepare, sale
from django_core_micha.billing.tests.test_payment_delivery_refunds import confirmed
from django_core_micha.billing.withdrawal import refund_amount, withdraw

pytestmark = pytest.mark.django_db

REFUSED = (409, {"code": "amount_refused"})
ACCEPTED = (200, {})


def spendable():
    return list(TokenEntry.objects.filter(remaining__isnull=False).order_by("pk").values_list("pk", "remaining", "expires_at"))


def fresh_expiry():
    """Entries that expire must not be expired by the real clock, or a debit test proves nothing."""
    TokenEntry.objects.filter(remaining__isnull=False, expires_at__isnull=False).update(
        expires_at=timezone.now() + timedelta(days=90))


def hold_rows(declaration):
    return TokenEntry.objects.filter(kind="expiry", reference__startswith=f"whold:{declaration.pk}:")


def release_rows(declaration):
    return TokenEntry.objects.filter(kind="adjustment", reference__startswith=f"wrel:{declaration.pk}:")


def use_transport(monkeypatch, *responses):
    transport = Mock(side_effect=list(responses))
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    return transport


def nothing_spendable_left():
    return not TokenEntry.objects.filter(kind__in=("grant", "purchase"), remaining__gt=0).exists()


def test_request_holds_tokens_and_confirmation_changes_nothing_again(sale, monkeypatch, django_capture_on_commit_callbacks):
    payload, purchase, now = prepare(sale)
    fresh_expiry()
    user = purchase.user
    before = token_balance(user)
    assert before > 0
    use_transport(monkeypatch, ACCEPTED)
    expected = refund_amount(purchase, now)
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    # The hold happens after the calculation: held tokens would otherwise count as consumed.
    assert calc == expected
    declaration = Declaration.objects.get()
    assert declaration.central_withdrawal["state"] == "requested" and declaration.status == "accepted"
    held = sum(-amount for amount in hold_rows(declaration).values_list("amount", flat=True))
    assert held > 0 and nothing_spendable_left()
    assert token_balance(user) == before - held
    with pytest.raises(InsufficientTokens):
        debit_tokens(user, before, purpose="spend after request", reference="spend-after-request")
    assert token_balance(user) == before - held
    held_state = spendable()
    delivery = confirmed(payload, calc.refund_cents, kind="withdrawal_confirmed")
    assert apply_delivery(delivery) == "applied"
    assert apply_delivery(delivery) == "duplicate"
    assert spendable() == held_state and token_balance(user) == before - held
    assert Refund.objects.get().amount_cents == calc.refund_cents
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "confirmed" and declaration.status == "effective"
    assert declaration.central_withdrawal["calculation"]["refund_cents"] == calc.refund_cents
    assert not release_rows(declaration).exists()


def test_refusal_releases_exactly_once_with_original_expiry(sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    fresh_expiry()
    before = spendable()
    balance = token_balance(purchase.user)
    use_transport(monkeypatch, REFUSED)
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    declaration = Declaration.objects.get()
    assert declaration.central_withdrawal["state"] == "refused"
    assert declaration.status == "rejected"
    assert hold_rows(declaration).count() > 0
    assert hold_rows(declaration).count() == release_rows(declaration).count()
    assert spendable() == before and token_balance(purchase.user) == balance
    # A repeated release (retry, second caller) changes nothing.
    from django.db import transaction
    with transaction.atomic():
        assert release_withdrawal_tokens(declaration, declaration.contract) == 0
    assert spendable() == before
    assert release_rows(declaration).count() == hold_rows(declaration).count()
    debit_tokens(purchase.user, balance, purpose="spend after refusal", reference="spend-after-refusal")
    assert token_balance(purchase.user) == 0


def test_new_request_after_refusal_sees_released_tokens_and_wins_the_confirmation(sale, monkeypatch, django_capture_on_commit_callbacks):
    payload, purchase, now = prepare(sale)
    fresh_expiry()
    use_transport(monkeypatch, REFUSED, ACCEPTED)
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    first = Declaration.objects.get()
    assert first.central_withdrawal["state"] == "refused"
    with django_capture_on_commit_callbacks(execute=True):
        again, already = withdraw(purchase, now)
    assert not already and again == calc
    second = Declaration.objects.exclude(pk=first.pk).get()
    assert second.central_withdrawal["state"] == "requested" and second.status == "accepted"
    assert second.central_withdrawal["idempotency_key"] != first.central_withdrawal["idempotency_key"]
    assert nothing_spendable_left()
    held_state = spendable()
    assert apply_delivery(confirmed(payload, calc.refund_cents, kind="withdrawal_confirmed")) == "applied"
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.central_withdrawal["state"] == "refused" and second.central_withdrawal["state"] == "confirmed"
    assert spendable() == held_state
    assert Refund.objects.get().amount_cents == calc.refund_cents


def test_confirmation_after_release_zeroes_the_tokens_once(sale, monkeypatch, django_capture_on_commit_callbacks):
    payload, purchase, now = prepare(sale)
    fresh_expiry()
    use_transport(monkeypatch, REFUSED)
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    assert not nothing_spendable_left()
    delivery = confirmed(payload, calc.refund_cents, kind="withdrawal_confirmed")
    assert apply_delivery(delivery) == "applied"
    assert apply_delivery(delivery) == "duplicate"
    assert nothing_spendable_left()
    declaration = Declaration.objects.get()
    assert declaration.central_withdrawal["state"] == "confirmed"
    assert Refund.objects.count() == 1


def test_resubmit_holds_again_and_a_second_refusal_releases_again(sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    fresh_expiry()
    before = spendable()
    use_transport(monkeypatch, REFUSED, TimeoutError(), (422, {"code": "refused_again"}))
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    declaration = Declaration.objects.get()
    assert spendable() == before
    corrected = {**declaration.central_withdrawal["calculation"], "refund_cents": 1,
                 "used_cents": purchase.amount_paid_cents - 1}
    with django_capture_on_commit_callbacks(execute=True):
        call_command("billing_resubmit_withdrawal", "--", declaration.reference, json.dumps(corrected))
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "pending" and declaration.status == "accepted"
    assert nothing_spendable_left()
    flush_pending_withdrawals()
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "refused" and declaration.status == "rejected"
    assert spendable() == before
    generations = {reference.split(":")[2] for reference in hold_rows(declaration).values_list("reference", flat=True)}
    assert generations == {"1", "2"}
    assert hold_rows(declaration).count() == release_rows(declaration).count()


def test_resubmit_is_refused_when_released_tokens_were_spent(sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    fresh_expiry()
    use_transport(monkeypatch, REFUSED)
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    declaration = Declaration.objects.get()
    assert declaration.central_withdrawal["state"] == "refused"
    holds_before = hold_rows(declaration).count()
    original = declaration.central_withdrawal["calculation"]
    debit_tokens(purchase.user, 1, purpose="spend released tokens", reference="spend-released")
    with pytest.raises(CommandError, match="held_tokens_changed"):
        call_command("billing_resubmit_withdrawal", "--", declaration.reference, json.dumps(original))
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "refused" and declaration.status == "rejected"
    assert hold_rows(declaration).count() == holds_before
    assert {reference.split(":")[2] for reference in hold_rows(declaration).values_list("reference", flat=True)} == {"1"}


def test_resubmit_is_refused_while_a_new_request_is_open(sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    use_transport(monkeypatch, REFUSED, ACCEPTED)
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    first = Declaration.objects.get()
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    assert Declaration.objects.count() == 2
    with pytest.raises(CommandError, match="withdrawal_already_requested"):
        call_command("billing_resubmit_withdrawal", "--", first.reference, json.dumps(first.central_withdrawal["calculation"]))
    first.refresh_from_db()
    assert first.central_withdrawal["state"] == "refused"


def test_owner_declaration_after_refusal_is_a_new_request(sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    use_transport(monkeypatch, REFUSED, ACCEPTED)
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    first = Declaration.objects.get()
    contract = Contract.objects.get()
    # create_owner_declaration stamps the real clock: keep the purchase inside its withdrawal period.
    Purchase.objects.update(purchased_at=timezone.now())
    with django_capture_on_commit_callbacks(execute=True):
        second = create_owner_declaration(contract, "withdrawal")
    assert second.pk != first.pk
    second.refresh_from_db()
    assert second.central_withdrawal["state"] == "requested"
    assert create_owner_declaration(contract, "withdrawal").pk == second.pk
    assert Declaration.objects.count() == 2


def test_hold_touches_only_the_withdrawn_purchases_entries(sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    fresh_expiry()
    account = TokenEntry.objects.filter(kind__in=("grant", "purchase")).first().account
    other = TokenEntry.objects.create(account=account, kind="grant", amount=77, remaining=77, purpose="unrelated",
        reference="unrelated-grant", expires_at=timezone.now() + timedelta(days=90))
    use_transport(monkeypatch, ACCEPTED)
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    other.refresh_from_db()
    assert other.remaining == 77
    assert not hold_rows(Declaration.objects.get()).filter(reference__endswith=f":{other.pk}").exists()
