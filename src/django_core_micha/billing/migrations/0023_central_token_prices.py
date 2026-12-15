from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0022_ai_cost_duration")]
    operations = [
        migrations.CreateModel(
            name="CentralTokenPricePolicy",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ("app_id", models.CharField(max_length=128)),
                ("revision", models.PositiveBigIntegerField(default=0)),
                ("identity", models.CharField(default="", max_length=64)),
                ("data", models.JSONField(default=dict)),
                ("tariff_history", models.JSONField(default=dict)),
            ],
        ),
        migrations.AddField(
            model_name="aicostrecord", name="price_basis", field=models.JSONField(default=dict),
        ),
    ]
