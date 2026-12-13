from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0013_subscription_price")]
    operations = [
        migrations.AddField(model_name="contractpayment", name="term_start", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="contractpayment", name="term_end", field=models.DateTimeField(blank=True, null=True)),
    ]
