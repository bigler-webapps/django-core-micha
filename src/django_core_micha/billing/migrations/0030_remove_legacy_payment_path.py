"""Drop the tables and columns of the removed legacy payment path; forward-only."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0029_drop_team_package_accounts")]

    operations = [
        # What the kept models hold towards the removed ones goes first.
        migrations.RemoveConstraint(model_name="tokenaccount", name="dcm_bill_account_one_owner"),
        migrations.RemoveConstraint(model_name="tokenaccount", name="dcm_bill_account_team_unique"),
        migrations.RemoveField(model_name="tokenaccount", name="team_package"),
        migrations.AddConstraint(
            model_name="tokenaccount",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("team__isnull", True), ("user__isnull", False))
                    | models.Q(("team__isnull", False), ("user__isnull", True))
                ),
                name="dcm_bill_account_one_owner"),
        ),
        migrations.RemoveField(model_name="aireservation", name="binding"),
        migrations.RemoveField(model_name="aireservation", name="team_member_id"),
        migrations.RemoveField(model_name="aireservation", name="team_operation"),
        migrations.RemoveField(model_name="aireservation", name="team_term"),
        migrations.RemoveField(model_name="checkoutattempt", name="team_uuid"),
        migrations.RemoveField(model_name="checkoutattempt", name="team_environment"),
        # Dependents before the models they reference.
        migrations.DeleteModel(name="TeamTermInstallment"),
        migrations.DeleteModel(name="TeamPaidTerm"),
        migrations.DeleteModel(name="TeamSubscriptionClaim"),
        migrations.DeleteModel(name="TeamBinding"),
        migrations.DeleteModel(name="TeamSeat"),
        migrations.DeleteModel(name="TeamPackage"),
        migrations.DeleteModel(name="AnnualTermReminder"),
        migrations.DeleteModel(name="Refund"),
        migrations.DeleteModel(name="Declaration"),
        migrations.DeleteModel(name="ContractPayment"),
        migrations.DeleteModel(name="Contract"),
        migrations.DeleteModel(name="Purchase"),
        migrations.DeleteModel(name="PublishedPriceIdentity"),
        migrations.DeleteModel(name="PublishedCatalogue"),
        migrations.DeleteModel(name="ObjectAccessGrant"),
        migrations.DeleteModel(name="ObjectCheckoutAttempt"),
        migrations.DeleteModel(name="ObjectSubscription"),
        migrations.DeleteModel(name="ObjectBillingSubject"),
        migrations.DeleteModel(name="AnnualInstallment"),
        migrations.DeleteModel(name="Subscription"),
        migrations.DeleteModel(name="BillingCustomer"),
        migrations.DeleteModel(name="StripePrice"),
        migrations.DeleteModel(name="FreeAccess"),
        migrations.DeleteModel(name="StripeEvent"),
    ]
