from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0012_annual_installments")]
    operations = [migrations.AddField(
        model_name="subscription", name="stripe_price_id",
        field=models.CharField(blank=True, default="", max_length=255),
    ), migrations.AddField(model_name="subscription", name="paid_term_start", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name="subscription", name="paid_term_end", field=models.DateTimeField(null=True, blank=True))]
