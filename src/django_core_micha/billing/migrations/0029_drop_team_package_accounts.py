"""Remove the token accounts of the removed team packages (data step, kept apart from the schema step 0030)."""
from django.db import migrations


def drop_team_package_accounts(apps, schema_editor):
    """An account owned by a removed team package has no owner afterwards; it goes with its entries (cascade).

    ``TeamTermInstallment.grant`` protects the entries it granted, so those installments go first.
    """
    apps.get_model("dcm_billing", "TeamTermInstallment").objects.filter(grant__account__team_package__isnull=False).delete()
    apps.get_model("dcm_billing", "TokenAccount").objects.filter(team_package__isnull=False).delete()


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0028_billing_team")]

    operations = [migrations.RunPython(drop_team_package_accounts, migrations.RunPython.noop)]
