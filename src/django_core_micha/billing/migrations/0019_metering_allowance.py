from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0018_reservation_internal_usage")]
    operations = [
        migrations.AddField(model_name="aireservation", name="allowance_pico", field=models.BigIntegerField(default=0)),
        migrations.AddField(model_name="aisettlement", name="allowance_pico", field=models.BigIntegerField(default=0)),
    ]
