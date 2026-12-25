from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_receipts", "0001_initial")]
    operations = [migrations.AddField(
        model_name="receiptconsent",
        name="providers",
        field=models.JSONField(blank=True, null=True),
    )]
