from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="ShopPayment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(max_length=128, unique=True)),
                ("order_key", models.CharField(blank=True, max_length=64, null=True)),
                ("order_number", models.CharField(max_length=40)),
                ("environment", models.CharField(max_length=16)),
                ("amount", models.PositiveBigIntegerField()),
                ("language", models.CharField(blank=True, max_length=2)),
                ("state", models.CharField(choices=[("open", "open"), ("processing", "processing"), ("paid", "paid"), ("expired", "expired"), ("cancelled", "cancelled")], default="open", max_length=10)),
                ("url", models.TextField(blank=True, default="")),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
                ("refunded_amount", models.PositiveBigIntegerField(default=0)),
                ("disputed", models.BooleanField(default=False)),
                ("paid_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("asked_at", models.DateTimeField(blank=True, null=True)),
                ("mismatched_at", models.DateTimeField(blank=True, null=True)),
                ("late_money_at", models.DateTimeField(blank=True, null=True)),
                ("paid_handled_at", models.DateTimeField(blank=True, null=True)),
                ("ended_handled_at", models.DateTimeField(blank=True, null=True)),
                ("refunded_handled_amount", models.PositiveBigIntegerField(default=0)),
                ("disputed_handled_at", models.DateTimeField(blank=True, null=True)),
                ("unknown_handled_at", models.DateTimeField(blank=True, null=True)),
                ("late_money_handled_at", models.DateTimeField(blank=True, null=True)),
                ("failures_told", models.JSONField(blank=True, default=list)),
            ],
        ),
        migrations.CreateModel(
            name="ShopSyncState",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("environment", models.CharField(max_length=16, unique=True)),
                ("read_until", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.AddConstraint(
            model_name="shoppayment",
            constraint=models.UniqueConstraint(fields=("environment", "order_key"), name="dcm_shop_one_payment_per_order"),
        ),
        migrations.AddIndex(
            model_name="shoppayment",
            index=models.Index(fields=["environment", "state"], name="dcm_shop_env_state"),
        ),
    ]
