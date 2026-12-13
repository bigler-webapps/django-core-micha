from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0015_payment_delivery")]
    operations = [migrations.AddField(
        model_name="declaration", name="central_withdrawal",
        field=models.JSONField(blank=True, default=dict),
    )]
