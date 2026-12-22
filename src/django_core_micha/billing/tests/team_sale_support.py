"""Paid team purchases in their stored state, for the team billing tests."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
import yaml
from django.db import transaction
from django.utils import timezone

from django_core_micha.billing.installment_schedule import boundary
from django_core_micha.billing.models import CheckoutAttempt, TeamPackage
from django_core_micha.billing.team_billing import apply_paid_term, apply_recurring_paid_term
from django_core_micha.billing.team_terms import reserve_team_claim
from django_core_micha.billing.tests.central_fakes import install


def _billing_app(tmp_path, monkeypatch, settings):
    settings.DCM_BILLING_APP = "sample"
    settings.DCM_BILLING_FILE = tmp_path / "billing.yaml"
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({"app": "sample", "currency": "chf", "token_rates": {},
        "plans": [{"key": "tokens", "kind": "token_package", "name": "Tokens", "amount_cents": 500,
                   "tokens": 10, "tax_code": "tx"}]}))
    return install(monkeypatch, settings)


def _attempt(user, reference, plan_key, context, team):
    return CheckoutAttempt.objects.create(reference=reference, user=user, app="sample", plan_key=plan_key,
        context=context, idempotency_key=reference, stripe_price_id="", team_uuid=team, team_environment="test")


@pytest.fixture
def team_sale(tmp_path, monkeypatch, settings, django_user_model):
    """``(owner, fake central, sell)``; ``sell`` stores a paid one-off team purchase and returns its package."""
    fake = _billing_app(tmp_path, monkeypatch, settings)
    owner = django_user_model.objects.create_user(username="team-owner")
    plan = SimpleNamespace(key="team", seats=5, token_allowance=80)

    def sell(suffix, team, start):
        attempt = _attempt(owner, f"team-attempt-{suffix}", "team", "default", team)
        delivery = SimpleNamespace(contract_ref=f"team-contract-{suffix}", sequence=1)
        with transaction.atomic():
            apply_paid_term(attempt, delivery, plan, start, boundary(start, 3))
        return TeamPackage.objects.get(purchase_attempt=attempt)
    return owner, fake, sell


@pytest.fixture
def recurring_team_sale(tmp_path, monkeypatch, settings, django_user_model):
    """``sell(interval)`` stores a paid recurring team term starting now and returns its checkout attempt."""
    _billing_app(tmp_path, monkeypatch, settings)
    owner = django_user_model.objects.create_user(username="recurring-team-owner")

    def sell(interval):
        attempt = _attempt(owner, f"recurring-{interval}", "team_5", "team_subscription", uuid4())
        reserve_team_claim(attempt)
        start = timezone.now()
        plan = SimpleNamespace(key="team_5", seats=5, token_allowance=10000, interval=interval)
        delivery = SimpleNamespace(contract_ref=f"recurring-contract-{interval}", sequence=1,
                                   payload={"payment_ref": f"recurring-payment-{interval}"})
        with transaction.atomic():
            apply_recurring_paid_term(attempt, delivery, plan, start,
                                      boundary(start, 1 if interval == "month" else 12), start)
        return attempt
    return sell
