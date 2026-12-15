from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0021_team_subscription_terms")]
    operations = [
        migrations.AddField(
            model_name="aicostrecord", name="unit",
            field=models.CharField(default="token", max_length=16),
        ),
        migrations.AddField(
            model_name="aicostrecord", name="audio_seconds",
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=16, null=True),
        ),
    ]
