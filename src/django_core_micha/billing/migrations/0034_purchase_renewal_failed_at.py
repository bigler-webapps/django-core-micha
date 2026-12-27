from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0033_purchase_resume_requested_at")]
    operations = [
        migrations.AddField(
            model_name="centralpurchase", name="renewal_failed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
