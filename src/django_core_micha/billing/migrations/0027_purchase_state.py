from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("dcm_billing", "0026_drop_central_snapshots"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="CentralPurchase",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("app", models.CharField(max_length=80)),
                ("purchase_id", models.CharField(max_length=255)),
                ("product_id", models.CharField(max_length=80)),
                ("kind", models.CharField(max_length=24)),
                ("status", models.CharField(max_length=24)),
                ("period_start", models.DateTimeField(blank=True, null=True)),
                ("period_end", models.DateTimeField(blank=True, null=True)),
                ("tokens_per_period", models.PositiveBigIntegerField(default=0)),
                ("remote_updated_at", models.DateTimeField(blank=True, null=True)),
                ("granted_period_start", models.DateTimeField(blank=True, null=True)),
                ("refunded_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name="billing_central_purchases", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("app", "purchase_id"),
                                                        name="dcm_bill_central_purchase_uq")],
                "indexes": [models.Index(fields=["user", "kind", "status"], name="dcm_bill_central_user_idx")],
            },
        ),
        migrations.CreateModel(
            name="TrialActivation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("app", models.CharField(max_length=80)),
                ("product_id", models.CharField(max_length=80)),
                ("started_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("ends_at", models.DateTimeField()),
                ("tokens", models.PositiveBigIntegerField()),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name="billing_trial_activations", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("app", "user"), name="dcm_bill_trial_once_uq")],
            },
        ),
        migrations.DeleteModel(name="PaymentDelivery"),
        migrations.RemoveField(model_name="declaration", name="central_withdrawal"),
    ]
