from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0031_team_access_end")]
    operations = [
        migrations.AddField(
            model_name="centralpurchase", name="currency",
            field=models.CharField(blank=True, max_length=3, null=True),
        ),
        migrations.AddField(
            model_name="centralpurchase", name="amount_minor",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="billingteam", name="own_name",
            field=models.CharField(blank=True, max_length=80, null=True),
        ),
    ]
