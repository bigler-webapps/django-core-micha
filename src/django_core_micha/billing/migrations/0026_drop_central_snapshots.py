from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0025_team_seat_invitations")]
    operations = [
        migrations.DeleteModel(name="CentralTokenPricePolicy"),
        migrations.DeleteModel(name="BillingRuleSnapshot"),
    ]
