from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError, close_old_connections, connection, transaction
from django.test import override_settings
from django.utils import timezone

from django_core_micha.billing.contracts import process_refund
from django_core_micha.billing.declarations import (
    _confirmation_token, confirm_public_declaration, create_owner_declaration,
)
from django_core_micha.billing.models import (
    AICostRecord, Contract, ContractPayment, Declaration, Purchase, Refund,
)
from django_core_micha.billing.services import (
    debit_tokens, grant_tokens, reverse_debit, settle_ai_usage, token_balance,
)
from django_core_micha.billing.tests.test_team_billing import (
    catalogue, recurring_access, recurring_team_sale,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return get_user_model().objects.create_user(username="billing-lock-owner", email="owner@example.test")


@pytest.fixture
def contract(owner):
    return Contract.objects.create(user=owner, app="app", kind="subscription", plan_key="plan", stripe_object_id="sub-lock")


@pytest.mark.parametrize("has_purchase", [False, True])
def test_owner_declaration_locks_contract_with_optional_purchase(owner, contract, has_purchase, monkeypatch):
    if has_purchase:
        contract.purchase = Purchase.objects.create(user=owner, kind="subscription", plan_key="plan",
            stripe_object_id="purchase-lock", amount_paid_cents=100, currency="eur", purchased_at=timezone.now())
        contract.save(update_fields=("purchase",))
    monkeypatch.setattr("django_core_micha.billing.contracts.apply_cancellation", lambda declaration: declaration)
    result = create_owner_declaration(contract, "cancellation")
    assert result.contract_id == contract.pk
    assert result.user_id == owner.pk


def _assert_locked_by_another_transaction(model, pk):
    """Probe an active transaction from a separate PostgreSQL connection."""
    def probe():
        close_old_connections()
        try:
            try:
                with transaction.atomic():
                    model.objects.select_for_update(nowait=True).get(pk=pk)
            except DatabaseError as exc:
                cause = exc.__cause__
                return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
            return None
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(probe).result(timeout=10) == "55P03"


def _require_postgresql():
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL row-lock semantics required")


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("first,second", [
    ("preview", "preview"), ("reserve", "reserve"), ("preview", "reserve"),
    ("scheduled", "preview"), ("scheduled", "reserve"),
    ("preview", "scheduled"), ("reserve", "scheduled"),
])
def test_due_team_access_races_share_package_lock(recurring_access, monkeypatch, first, second):
    from django_core_micha.billing import team_grants
    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import AIReservation, TokenEntry
    from django_core_micha.billing.team_billing import reserve_team_cost, team_preview
    from django_core_micha.billing.tests.test_team_billing import COST

    _require_postgresql()
    actor, context, term, _ = recurring_access
    now = boundary(term.starts_at, 3) + timedelta(days=1)
    monkeypatch.setattr(timezone, "now", lambda: now)
    entered, release = Event(), Event()
    issuer_pid = []
    original = team_grants.grant_tokens

    def paused_grant(*args, **kwargs):
        if not entered.is_set():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                issuer_pid.append(cursor.fetchone()[0])
            entered.set()
            assert release.wait(10), "Test did not release the grant transaction"
        return original(*args, **kwargs)

    monkeypatch.setattr(team_grants, "grant_tokens", paused_grant)

    def run(action):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '8s'")
            if action == "scheduled":
                return team_grants.grant_due(term, now=now)
            if action == "preview":
                return team_preview(actor, context)
            return reserve_team_cost(actor, context, **COST)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        issuing = pool.submit(run, first)
        try:
            assert entered.wait(10), "First request did not reach the due grant"
            competing = pool.submit(run, second)
            blocked = False
            deadline = monotonic() + 5
            while monotonic() < deadline and not competing.done():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                                   "WHERE %s = ANY(pg_blocking_pids(pid)))", [issuer_pid[0]])
                    blocked = cursor.fetchone()[0]
                if blocked:
                    break
                sleep(0.01)
            assert blocked, "Competing request did not wait on the grant transaction"
        finally:
            release.set()
        results = [issuing.result(timeout=10), competing.result(timeout=10)]
    for action, result in zip((first, second), results):
        if action == "preview":
            assert result["available"] is True
    grants = TokenEntry.objects.filter(kind="grant")
    assert grants.count() == 2
    assert token_balance(term.package) == 10000
    assert list(term.installments.order_by("index").values_list("status", flat=True)) == [
        "granted", "missed", "missed", "granted"]
    assert grants.get(reference=f"team-term:{term.pk}:3").expires_at == boundary(term.starts_at, 4)
    assert AIReservation.objects.count() == int("reserve" in (first, second))
    if first == second == "reserve":
        assert results[0].pk == results[1].pk
    assert not TokenEntry.objects.filter(account__user__isnull=False).exists()


@pytest.mark.django_db(transaction=True)
def test_due_team_access_does_not_invert_refund_term_lock(recurring_access, monkeypatch):
    from threading import Barrier

    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import TokenEntry
    from django_core_micha.billing.payment_delivery import apply_delivery
    from django_core_micha.billing.team_billing import team_preview
    from django_core_micha.billing.team_grants import grant_due

    _require_postgresql()
    actor, context, term, first = recurring_access
    now = boundary(term.starts_at, 1) + timedelta(days=1)
    monkeypatch.setattr(timezone, "now", lambda: now)
    start = Barrier(3)
    payment = ContractPayment.objects.get(stripe_payment_intent_id=term.settlement_reference)
    reversal = dict(first, delivery_id="due-access-refund", sequence=2, kind="refund_confirmed",
        occurred_at=now.isoformat(), refund_minor=first["amount_paid_minor"])
    assert term.installments.count() == 1
    assert not term.installments.filter(index=1).exists()

    def run(action):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '8s'")
                cursor.execute("SELECT pg_backend_pid()")
                pid = cursor.fetchone()[0]
            start.wait(timeout=10)
            return pid, action()
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        refund = pool.submit(run, lambda: apply_delivery(reversal))
        access = pool.submit(run, lambda: team_preview(actor, context))
        start.wait(timeout=10)
        refund_pid, refund_result = refund.result(timeout=10)
        access_pid, preview = access.result(timeout=10)
    assert refund_pid != access_pid, "Race must use separate PostgreSQL connections"
    assert refund_result == "applied"
    assert (preview["available"], preview["reason"]) in ((True, None), (False, "team_expired"))
    assert term.installments.count() == (2 if preview["available"] else 1)
    payment.refresh_from_db()
    term.refresh_from_db()
    assert payment.refunded_cents == payment.amount_paid_cents == first["amount_paid_minor"]
    assert term.ended_at == now
    grants = TokenEntry.objects.filter(kind="grant", pk__in=term.installments.values("grant_id"))
    grant_ids = set(grants.values_list("pk", flat=True))
    assert not grants.filter(remaining__gt=0).exists()
    assert token_balance(term.package) == 0
    for later in (now, boundary(term.starts_at, 2) + timedelta(days=1)):
        monkeypatch.setattr(timezone, "now", lambda: later)
        assert team_preview(actor, context) == {"available": False, "reason": "team_expired"}
        assert all(row.grant_id is None for row in grant_due(term, now=later))
        assert set(grants.values_list("pk", flat=True)) == grant_ids
        assert not grants.filter(remaining__gt=0).exists()
        assert token_balance(term.package) == 0


@pytest.mark.django_db(transaction=True)
def test_owner_declaration_locks_related_purchase(owner, contract, monkeypatch):
    _require_postgresql()
    purchase = Purchase.objects.create(user=owner, kind="subscription", plan_key="plan",
        stripe_object_id="purchase-probe", amount_paid_cents=100, currency="eur", purchased_at=timezone.now())
    contract.purchase = purchase
    contract.save(update_fields=("purchase",))
    create = Declaration.objects.create
    probes = []

    def create_with_probe(**kwargs):
        _assert_locked_by_another_transaction(Purchase, purchase.pk)
        probes.append(True)
        return create(**kwargs)

    monkeypatch.setattr(Declaration.objects, "create", create_with_probe)
    monkeypatch.setattr("django_core_micha.billing.contracts.apply_cancellation", lambda declaration: declaration)
    create_owner_declaration(contract, "cancellation")
    assert probes == [True]


@pytest.mark.django_db(transaction=True)
def test_public_confirmation_locks_related_contract(contract, monkeypatch):
    _require_postgresql()
    declaration = Declaration.objects.create(app="app", kind="cancellation", channel="public",
        contract=contract, status="awaiting_confirmation")
    token = _confirmation_token(declaration)
    declaration.save(update_fields=("confirm_token_hash", "confirm_expires_at"))
    probes = []

    def apply_with_probe(declaration):
        _assert_locked_by_another_transaction(Contract, contract.pk)
        probes.append(True)
        return declaration

    monkeypatch.setattr("django_core_micha.billing.contracts.apply_cancellation", apply_with_probe)
    assert confirm_public_declaration(token) is not None
    assert probes == [True]


@pytest.mark.django_db(transaction=True)
def test_usage_settlement_locks_related_user(owner):
    _require_postgresql()
    row = AICostRecord.objects.create(user=owner, provider="test", model="test", purpose="workload",
        usage_status="reported", settlement_status="pending")
    probes = []

    def settle_with_probe(user, usage):
        _assert_locked_by_another_transaction(get_user_model(), owner.pk)
        probes.append(True)

    with override_settings(DCM_AI_USAGE_SETTLEMENT_HOOK=settle_with_probe):
        assert settle_ai_usage(row.pk)
    assert probes == [True]


def test_public_confirmation_locks_optional_contract(contract, monkeypatch):
    declaration = Declaration.objects.create(app="app", kind="cancellation", channel="public",
        contract=contract, status="awaiting_confirmation")
    token = _confirmation_token(declaration)
    declaration.save(update_fields=("confirm_token_hash", "confirm_expires_at"))
    monkeypatch.setattr("django_core_micha.billing.contracts.apply_cancellation", lambda declaration: declaration)
    confirmed = confirm_public_declaration(token)
    assert confirmed.confirmed_at is not None
    assert confirmed.user_id == contract.user_id
    assert confirm_public_declaration(token) is None


def test_usage_settlement_debits_once_retries_and_refunds(owner):
    grant_tokens(owner, 20, reference="lock-grant", purpose="test")
    row = AICostRecord.objects.create(user=owner, provider="test", model="test", purpose="workload",
        reference="lock-usage", source_id="test", usage_status="reported", settlement_status="pending")
    calls = []

    def settle(user, usage):
        calls.append(usage.pk)
        debit_tokens(user, 5, purpose="test", reference=usage.reference)

    with override_settings(DCM_AI_USAGE_SETTLEMENT_HOOK=settle):
        assert settle_ai_usage(row.pk)
        assert settle_ai_usage(row.pk)
    assert calls == [row.pk]
    assert token_balance(owner) == 15
    reverse_debit(owner, reference=row.reference, reason="test")
    assert token_balance(owner) == 20


def test_usage_without_user_remains_pending():
    row = AICostRecord.objects.create(user=None, provider="test", model="test", purpose="workload",
        usage_status="reported", settlement_status="pending")
    assert settle_ai_usage(row.pk) is False
    row.refresh_from_db()
    assert row.settlement_status == "pending"


def test_failed_usage_settlement_remains_pending_for_retry(owner):
    row = AICostRecord.objects.create(user=owner, provider="test", model="test", purpose="workload",
        usage_status="reported", settlement_status="pending")

    def fail(user, usage):
        raise ValueError("tariff unavailable")

    with override_settings(DCM_AI_USAGE_SETTLEMENT_HOOK=fail), pytest.raises(ValueError):
        settle_ai_usage(row.pk)
    row.refresh_from_db()
    assert row.settlement_status == "pending"
    with override_settings(DCM_AI_USAGE_SETTLEMENT_HOOK=lambda user, usage: None):
        assert settle_ai_usage(row.pk)


def test_contract_refund_updates_payment_once(contract, monkeypatch):
    payment = ContractPayment.objects.create(contract=contract, stripe_payment_intent_id="pi-lock",
        amount_paid_cents=100, currency="eur")
    refund = Refund.objects.create(contract=contract, payment=payment, amount_cents=100, currency="eur",
        idempotency_key="refund-lock", due_by=timezone.now() + timedelta(days=14))
    monkeypatch.setattr("django_core_micha.billing.stripe_service._stripe", lambda: SimpleNamespace(
        Refund=SimpleNamespace(create=lambda **kwargs: {"id": "re-lock", "status": "succeeded"})))
    assert process_refund(refund.pk).status == "succeeded"
    assert process_refund(refund.pk).status == "succeeded"
    payment.refresh_from_db()
    assert payment.refunded_cents == 100

@pytest.mark.django_db(transaction=True)
def test_parallel_ai_holds_and_settlement(owner, settings):
    _require_postgresql()
    from django_core_micha.billing.metering import reserve_ai_cost, ai_balance
    from django_core_micha.billing.metering_settlement import settle_ai_reservation
    from django_core_micha.billing.services import InsufficientTokens
    from django_core_micha.billing.models import AISettlement, TokenEntry
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cheap': {'input': '8000', 'output': '0', 'currency': 'CHF'}, 'small': {'input': '2000', 'output': '0', 'currency': 'CHF'}}
    grant_tokens(owner, 1, reference='parallel', purpose='test')
    reserve_ai_cost(owner, reference='prior', purpose='test', model='small', max_input_tokens=1, max_output_tokens=1)
    settle_ai_reservation(owner, 'prior', input_tokens=1, output_tokens=0)
    def run(fn):
        close_old_connections()
        try:
            return fn()
        except InsufficientTokens:
            return None
        finally:
            close_old_connections()
    def reserve(ref):
        return reserve_ai_cost(owner, reference=ref, purpose='test', model='cheap', max_input_tokens=1, max_output_tokens=1)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda n: run(lambda: reserve(f'claim-{n}')), range(6)))
    winners = [x for x in results if x is not None]
    assert len(winners) == 1
    assert ai_balance(owner)['open_holds_chf'] == '0.008'
    ref = winners[0].reference
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: run(lambda: reserve(ref)).pk, range(6)))
    assert set(ids) == {winners[0].pk}
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: run(lambda: settle_ai_reservation(owner, ref, input_tokens=1, output_tokens=0)).pk, range(6)))
    assert len(set(ids)) == 1 and AISettlement.objects.count() == 2
    assert TokenEntry.objects.filter(kind='debit').count() == 1


@pytest.mark.django_db(transaction=True)
def test_parallel_fx_import_is_idempotent_and_conflicts(settings):
    _require_postgresql()
    from django_core_micha.billing.fx import FxError, accept_fx_snapshot
    from django_core_micha.billing.models import FxRateSnapshot
    now = timezone.now()
    base = {'provider': 'concurrent', 'base': 'USD', 'quote_date': now.date().isoformat(),
            'published_at': now.isoformat(), 'effective_at': now.isoformat(), 'revision': 1,
            'rates': {'CHF': '0.9', 'EUR': '0.75'}}
    def run(payload):
        close_old_connections()
        try:
            try:
                return accept_fx_snapshot(payload, now=now)[0].pk
            except FxError as exc:
                return str(exc)
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=6) as pool:
        replay_ids = list(pool.map(run, [base] * 6))
    stored = FxRateSnapshot.objects.get(provider='concurrent')
    assert all(result == stored.pk for result in replay_ids)
    candidates = [dict(base, revision=2, rates={'CHF': f'0.{n}', 'EUR': '0.75'}) for n in range(1, 7)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(run, candidates))
    assert results.count('fx_conflicting_revision') == 5
    assert FxRateSnapshot.objects.filter(provider='concurrent', revision=2).count() == 1

