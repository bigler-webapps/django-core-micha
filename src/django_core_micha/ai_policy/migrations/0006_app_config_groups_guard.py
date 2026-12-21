from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("dcm_ai_policy", "0005_policy_access"),
    ]
    operations = [
        migrations.CreateModel(
            name="AIConfigState",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ("app_id", models.CharField(max_length=128)),
                ("environment", models.CharField(max_length=128)),
                ("etag", models.CharField(blank=True, default="", max_length=256)),
                ("body", models.JSONField(default=dict)),
                ("fetched_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name="UserBillingGroup",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("group", models.CharField(choices=[("user", "user"), ("privileged", "privileged")], max_length=16)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.OneToOneField(on_delete=models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"constraints": [models.CheckConstraint(condition=models.Q(("group__in", ("user", "privileged"))), name="dcm_ai_group_assignable")]},
        ),
        migrations.CreateModel(
            name="AIUsageCapLedger",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("app", models.CharField(max_length=128)),
                ("month", models.DateField()),
                ("settled_micros", models.BigIntegerField(default=0)),
                ("reserved_micros", models.BigIntegerField(default=0)),
                ("user", models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("user", "app", "month"), name="dcm_ai_cap_ledger_uq"),
                models.CheckConstraint(condition=models.Q(("reserved_micros__gte", 0), ("settled_micros__gte", 0)), name="dcm_ai_cap_ledger_nonneg"),
            ]},
        ),
        migrations.CreateModel(
            name="AIGuardReservation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(max_length=200, unique=True)),
                ("app", models.CharField(max_length=128)),
                ("month", models.DateField()),
                ("group", models.CharField(max_length=16)),
                ("mode", models.CharField(choices=[("free", "free"), ("tokens", "tokens"), ("team", "team")], max_length=8)),
                ("purpose", models.CharField(max_length=120)),
                ("model", models.CharField(max_length=120)),
                ("status", models.CharField(choices=[("reserved", "reserved"), ("settled", "settled"), ("released", "released")], default="reserved", max_length=16)),
                ("request_fingerprint", models.CharField(max_length=64)),
                ("price", models.JSONField(default=dict)),
                ("reserved_micros", models.BigIntegerField(default=0)),
                ("reserved_tokens", models.BigIntegerField(default=0)),
                ("team_reservation_id", models.BigIntegerField(blank=True, null=True)),
                ("usage", models.JSONField(blank=True, default=dict)),
                ("usage_estimated", models.BooleanField(default=False)),
                ("settled_micros", models.BigIntegerField(default=0)),
                ("tokens_due", models.BigIntegerField(default=0)),
                ("tokens_debited", models.BigIntegerField(default=0)),
                ("overrun_tokens", models.BigIntegerField(default=0)),
                ("release_reason", models.CharField(blank=True, default="", max_length=120)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("user", models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"indexes": [models.Index(fields=["user", "mode", "status"], name="dcm_ai_guard_open_idx")]},
        ),
    ]
