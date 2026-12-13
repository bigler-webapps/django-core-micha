from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0014_contract_payment_term")]
    operations = [
        migrations.CreateModel(
            name="PaymentDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("delivery_id", models.CharField(max_length=255, unique=True)),
                ("contract_ref", models.CharField(db_index=True, max_length=255)),
                ("purchase_ref", models.CharField(max_length=64)),
                ("sequence", models.PositiveBigIntegerField()),
                ("kind", models.CharField(max_length=32)),
                ("effect_key", models.CharField(blank=True, max_length=64, null=True, unique=True)),
                ("payload", models.JSONField()),
                ("status", models.CharField(choices=[(x, x) for x in ("pending", "applied", "rejected", "duplicate")], default="pending", max_length=16)),
                ("reason", models.TextField(blank=True, default="")),
                ("received_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("applied_at", models.DateTimeField(blank=True, null=True)),
                ("acknowledged_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
    ]
