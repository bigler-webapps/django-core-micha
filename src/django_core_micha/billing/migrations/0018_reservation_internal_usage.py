from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0017_billing_rule_snapshot")]
    operations = [migrations.AddField(
        model_name="aireservation", name="internal_usage", field=models.BooleanField(default=False),
    )]
