"""Upgrading past the removal of the legacy payment path: what stays, what goes and what stays enforced."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

BEFORE = [("dcm_billing", "0028_billing_team")]
AFTER = [("dcm_billing", "0030_remove_legacy_payment_path")]
REMOVED_MODELS = (
    "BillingCustomer", "StripePrice", "Subscription", "TeamPackage", "TeamSeat", "TeamBinding", "FreeAccess",
    "StripeEvent", "Purchase", "PublishedCatalogue", "PublishedPriceIdentity", "Contract", "ContractPayment",
    "AnnualTermReminder", "Declaration", "Refund", "ObjectBillingSubject", "ObjectSubscription",
    "ObjectCheckoutAttempt", "ObjectAccessGrant", "AnnualInstallment", "TeamSubscriptionClaim", "TeamPaidTerm",
    "TeamTermInstallment",
)
REMOVED_TABLES = frozenset(f"dcm_billing_{name.lower()}" for name in REMOVED_MODELS)


def _tables():
    with connection.cursor() as cursor:
        return set(connection.introspection.table_names(cursor))


@pytest.mark.django_db(transaction=True)
def test_upgrade_drops_team_package_accounts_and_keeps_user_and_team_pool_accounts():
    user = get_user_model().objects.create_user(username="before-removal")
    payer = get_user_model().objects.create_user(username="before-removal-payer")
    try:
        MigrationExecutor(connection).migrate(BEFORE)
        apps = MigrationExecutor(connection).loader.project_state(BEFORE).apps
        assert REMOVED_TABLES <= _tables()  # the names checked for absence below are the real ones
        now = timezone.now()
        package = apps.get_model("dcm_billing", "TeamPackage").objects.create(owner_id=user.pk, plan_key="prior",
            stripe_ref="prior-team", seats=2, starts_at=now, ends_at=now)
        accounts = apps.get_model("dcm_billing", "TokenAccount").objects
        own = accounts.create(user_id=user.pk)
        pool = accounts.create(team_package_id=package.pk)
        entries = apps.get_model("dcm_billing", "TokenEntry").objects
        kept = entries.create(account_id=own.pk, kind="grant", amount=5, remaining=4, reference="own")
        grant = entries.create(account_id=pool.pk, kind="grant", amount=7, remaining=3, reference="pool")
        debit = entries.create(account_id=pool.pk, kind="debit", amount=-4, reference="pool-debit")
        apps.get_model("dcm_billing", "TokenDebitSource").objects.create(debit_id=debit.pk, source_id=grant.pk, amount=4)
        # the paid-term history of the removed team package protects the entries it granted
        attempt = apps.get_model("dcm_billing", "CheckoutAttempt").objects.create(reference="prior-attempt", user_id=user.pk,
            app="prior", plan_key="prior", context="", idempotency_key="prior", stripe_price_id="price")
        claim = apps.get_model("dcm_billing", "TeamSubscriptionClaim").objects.create(app="prior", environment="production",
            team="00000000-0000-0000-0000-000000000001")
        term = apps.get_model("dcm_billing", "TeamPaidTerm").objects.create(settlement_reference="prior-term", starts_at=now,
            ends_at=now + timedelta(days=30), interval="month", monthly_allowance=7, checkout_attempt_id=attempt.pk,
            claim_id=claim.pk, package_id=package.pk)
        apps.get_model("dcm_billing", "TeamTermInstallment").objects.create(index=0, due_at=now,
            expires_at=now + timedelta(days=30), amount=7, status="granted", grant_id=grant.pk, term_id=term.pk)
        # a purchased team of the current model keeps its pool
        purchase = apps.get_model("dcm_billing", "CentralPurchase").objects.create(user_id=payer.pk, app="app", purchase_id="p-1",
            product_id="team", kind="team_monthly", status="active", period_start=now, period_end=now + timedelta(days=30))
        team = apps.get_model("dcm_billing", "BillingTeam").objects.create(payer_id=payer.pk, purchase_id=purchase.pk)
        team_pool = accounts.create(team_id=team.pk)
        entries.create(account_id=team_pool.pk, kind="grant", amount=9, remaining=9, reference="team-pool")

        MigrationExecutor(connection).migrate(AFTER)

        upgraded = MigrationExecutor(connection).loader.project_state(AFTER).apps
        accounts = upgraded.get_model("dcm_billing", "TokenAccount").objects
        entries = upgraded.get_model("dcm_billing", "TokenEntry").objects
        assert sorted(accounts.values_list("pk", "user_id", "team_id")) == sorted(
            [(own.pk, user.pk, None), (team_pool.pk, None, team.pk)])
        assert sorted(entries.values_list("pk", "account_id", "remaining")) == sorted(
            [(kept.pk, own.pk, 4), (entries.get(reference="team-pool").pk, team_pool.pk, 9)])
        assert not upgraded.get_model("dcm_billing", "TokenDebitSource").objects.exists()
        assert not REMOVED_TABLES & _tables()
        with pytest.raises(IntegrityError), transaction.atomic():
            accounts.create()  # an account needs exactly one owner
    finally:
        call_command("migrate", run_syncdb=True, verbosity=0)


@pytest.mark.django_db
def test_the_latest_schema_has_no_table_of_a_removed_model():
    tables = _tables()
    assert "dcm_billing_tokenaccount" in tables
    assert not REMOVED_TABLES & tables
