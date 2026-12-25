from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0032_purchase_price_and_team_name")]
    operations = [
        migrations.AddField(
            model_name="centralpurchase", name="resume_requested_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
