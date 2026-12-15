from datetime import datetime, timezone
from types import SimpleNamespace
import pytest
import yaml
from django_core_micha.billing import stripe_service
from django_core_micha.billing.installments import end_installments, issue_due_installments
from django_core_micha.billing.models import AnnualInstallment, PublishedPriceIdentity, Subscription, TokenEntry
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.tests.central_fakes import identity_for

pytestmark = pytest.mark.django_db


def dt(y, m, d):
    return datetime(y, m, d, 12, tzinfo=timezone.utc)


@pytest.fixture
def annual(tmp_path, monkeypatch, settings, django_user_model):
    settings.DCM_BILLING_APP = "sample"
    settings.DCM_BILLING_FILE = tmp_path / "billing.yaml"
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({"app": "sample", "catalogue": "published", "token_rates": {}}))
    user = django_user_model.objects.create_user(username="annual")
    offer = {"key": "personal", "name": "Personal", "kind": "subscription", "tax_code": "tx",
             "monthly_allowance": 20, "prices": {"year": {"chf": 12000}}}
    snapshot, _ = accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=1, content={"offers": [offer]})
    identity = identity_for("sample", "personal", "year", "chf", 1)
    from django_core_micha.billing.tests.central_fakes import install
    from django_core_micha.billing.models import CheckoutAttempt
    install(monkeypatch, settings)
    CheckoutAttempt.objects.create(reference="checkout-annual", user=user, app="sample", plan_key="personal",
        context="personal", idempotency_key="annual", stripe_price_id=identity.price_ref)
    remote = {"id": "sub_annual", "status": "active", "current_period_start": int(dt(2024, 1, 31).timestamp()),
        "current_period_end": int(dt(2025, 1, 31).timestamp()),
        "items": {"data": [{"price": {"id": identity.price_ref}}]}}
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: dt(2024, 1, 31))
    return user, remote, identity


def paid(annual):
    from django_core_micha.billing.payment_delivery import apply_delivery
    user, remote, identity = annual
    start = datetime.fromtimestamp(remote["current_period_start"], tz=timezone.utc)
    end = datetime.fromtimestamp(remote["current_period_end"], tz=timezone.utc)
    sequence = start.year - 2023
    return apply_delivery({"version": 1, "delivery_id": f"annual-{sequence}", "app": "sample",
        "environment": "test", "purchase_ref": "checkout-annual", "contract_ref": remote["id"],
        "sequence": sequence, "kind": "payment_confirmed", "payer_ref": str(user.pk),
        "beneficiary": {"type": "personal", "id": str(user.pk)},
        "price": {"offer_key": "personal", "term": "year", "currency": "chf", "offer_revision": 1,
                  "price_ref": identity.price_ref, "amount_minor": identity.amount_minor},
        "term_start": start.isoformat(), "term_end": end.isoformat(), "payment_ref": f"payment-{sequence}",
        "amount_paid_minor": identity.amount_minor, "currency": "chf", "occurred_at": start.isoformat()})


def test_first_paid_invoice_replay_and_delayed_catchup(annual):
    paid(annual)
    paid(annual)
    sub = Subscription.objects.get()
    assert list(AnnualInstallment.objects.values_list("index", "status")) == [(0, "granted")]
    assert issue_due_installments(sub, dt(2024, 1, 31), plan=plan()) == []
    issue_due_installments(sub, dt(2024, 5, 1), plan=plan())
    rows = list(AnnualInstallment.objects.order_by("index"))
    assert [r.status for r in rows] == ["granted", "missed", "missed", "granted"]
    assert rows[3].grant.expires_at == dt(2024, 5, 31)
    assert TokenEntry.objects.filter(kind="grant").count() == 2
    issue_due_installments(sub, dt(2025, 1, 30), plan=plan())
    assert AnnualInstallment.objects.count() == 12


def plan():
    return SimpleNamespace(key="personal", cadence="monthly_installments", token_allowance=20)


def test_renewal_has_separate_term_and_end_expires_only_its_grant(annual, monkeypatch):
    paid(annual)
    _, remote, _ = annual
    remote["current_period_start"] = int(dt(2025, 1, 31).timestamp())
    remote["current_period_end"] = int(dt(2026, 1, 31).timestamp())
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: dt(2025, 1, 31))
    paid(annual)
    sub = Subscription.objects.get()
    assert AnnualInstallment.objects.filter(index=0).count() == 2
    end_installments(sub, dt(2025, 2, 1))
    assert AnnualInstallment.objects.filter(term_start=dt(2025, 1, 31), status="ended").count() == 11
    assert AnnualInstallment.objects.get(term_start=dt(2025, 1, 31), index=0).grant.remaining == 0
    assert AnnualInstallment.objects.get(term_start=dt(2024, 1, 31), index=0).grant.amount == 20
    assert issue_due_installments(sub, dt(2025, 4, 1)) == []


def test_cancellation_at_term_end_preserves_all_windows(annual):
    paid(annual)
    sub = Subscription.objects.get()
    sub.cancel_at_period_end = True
    sub.save(update_fields=("cancel_at_period_end",))
    from django_core_micha.billing.installment_schedule import boundary
    start = dt(2024, 1, 31)
    for index in range(1, 12):
        issue_due_installments(sub, boundary(start, index), plan=plan())
    rows = list(AnnualInstallment.objects.order_by("index"))
    assert len(rows) == 12 and all(row.status == "granted" for row in rows)
    assert all(row.grant.expires_at == boundary(start, row.index + 1) for row in rows)


def test_existing_legacy_lump_sum_is_not_supplemented(annual):
    from django_core_micha.billing.services import grant_tokens
    user, remote, _ = annual
    sub = Subscription.objects.create(user=user, plan_key="personal", stripe_subscription_id=remote["id"],
        status="active", current_period_start=dt(2024, 1, 31), current_period_end=dt(2025, 1, 31),
        paid_term_start=dt(2024, 1, 31), paid_term_end=dt(2025, 1, 31))
    grant_tokens(user, 240, expires_at=dt(2025, 1, 31),
        reference=f"stripe:{sub.stripe_subscription_id}:{int(sub.current_period_start.timestamp())}", purpose="plan:personal")
    assert issue_due_installments(sub, dt(2024, 3, 31), plan=plan()) == []
    assert not AnnualInstallment.objects.exists()
    assert list(TokenEntry.objects.filter(kind="grant").values_list("amount", flat=True)) == [240]


@pytest.fixture
def team_term(django_user_model):
    from uuid import uuid4
    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import CheckoutAttempt, TeamPackage, TeamPaidTerm, TeamSubscriptionClaim

    owner = django_user_model.objects.create_user(username="team-installments")
    start = dt(2024, 1, 31)
    attempt = CheckoutAttempt.objects.create(reference="team-installments", user=owner,
        app="sample", plan_key="team_5", context="team_subscription")
    package = TeamPackage.objects.create(owner=owner, plan_key="team_5", seats=5,
        starts_at=start, ends_at=boundary(start, 12), stripe_ref="team-installments")
    claim = TeamSubscriptionClaim.objects.create(app="sample", environment="test", team=uuid4())
    return TeamPaidTerm.objects.create(claim=claim, checkout_attempt=attempt, package=package,
        settlement_reference="team-payment", starts_at=start, ends_at=boundary(start, 12),
        interval="year", monthly_allowance=10000)


def test_team_annual_catchup_and_command_are_idempotent(team_term):
    from django.core.management import call_command
    from django_core_micha.billing.models import TeamTermInstallment
    from django_core_micha.billing.team_grants import grant_due

    grant_due(team_term, dt(2024, 1, 31))
    call_command("billing_issue_installments", now=dt(2024, 5, 1).isoformat())
    call_command("billing_issue_installments", now=dt(2024, 5, 1).isoformat())
    rows = list(TeamTermInstallment.objects.order_by("index"))
    assert [row.status for row in rows] == ["granted", "missed", "missed", "granted"]
    assert rows[1].due_at == dt(2024, 2, 29)
    assert rows[3].grant.expires_at == dt(2024, 5, 31)
    assert all(row.grant.account.team_package == team_term.package for row in rows if row.grant)
    assert grant_due(team_term, dt(2024, 5, 1)) == []


def test_team_scheduler_catches_up_after_entire_term(team_term):
    from django.core.management import call_command
    call_command("billing_issue_installments", now=dt(2025, 2, 1).isoformat())
    call_command("billing_issue_installments", now=dt(2025, 2, 1).isoformat())
    assert list(team_term.installments.order_by("index").values_list("status", flat=True)) == ["missed"] * 12
    assert not TokenEntry.objects.exists()


def test_team_month_and_renewal_keep_separate_grants(team_term):
    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import TeamPaidTerm, TeamTermInstallment
    from django_core_micha.billing.team_grants import grant_due

    team_term.interval = "month"
    team_term.ends_at = boundary(team_term.starts_at, 1)
    team_term.save(update_fields=("interval", "ends_at"))
    grant_due(team_term, team_term.starts_at)
    renewal = TeamPaidTerm.objects.create(claim=team_term.claim, checkout_attempt=team_term.checkout_attempt,
        package=team_term.package, settlement_reference="renewal", starts_at=team_term.ends_at,
        ends_at=boundary(team_term.ends_at, 1), interval="month", monthly_allowance=10000)
    grant_due(renewal, renewal.starts_at)
    assert grant_due(team_term, renewal.starts_at) == []
    assert list(TeamTermInstallment.objects.order_by("term_id").values_list("index", flat=True)) == [0, 0]
    assert TokenEntry.objects.filter(kind="grant").count() == 2


def test_team_ended_term_does_not_issue_future_grants(team_term):
    from django_core_micha.billing.team_grants import grant_due

    grant_due(team_term, team_term.starts_at)
    team_term.ended_at = dt(2024, 2, 15)
    team_term.save(update_fields=("ended_at",))
    assert grant_due(team_term, dt(2024, 3, 31)) == []
    assert team_term.installments.count() == 1
