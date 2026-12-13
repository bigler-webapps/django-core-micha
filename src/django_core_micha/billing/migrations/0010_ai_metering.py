import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0009_isolated_customer_flow")]

    operations = [
        migrations.AddField(model_name="tokenaccount", name="fractional_carry_pico", field=models.BigIntegerField(default=0)),
        migrations.AddConstraint(model_name="tokenaccount", constraint=models.CheckConstraint(condition=Q(fractional_carry_pico__gte=0, fractional_carry_pico__lt=10**10), name="dcm_bill_carry_range")),
        migrations.CreateModel(name="FxRateSnapshot", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("provider", models.CharField(max_length=80)), ("published_at", models.DateTimeField()),
            ("quote_date", models.DateField()), ("effective_at", models.DateTimeField()),
            ("base", models.CharField(default="USD", max_length=3)), ("rates", models.JSONField()),
            ("revision", models.PositiveIntegerField()), ("content_id", models.CharField(max_length=64, unique=True)),
            ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
        ], options={"constraints": [models.UniqueConstraint(fields=("provider", "quote_date", "revision"), name="dcm_bill_fx_revision_unique")]}),
        migrations.CreateModel(name="AIReservation", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("reference", models.CharField(max_length=255)), ("purpose", models.CharField(max_length=120)),
            ("source_id", models.CharField(blank=True, max_length=192)), ("model", models.CharField(max_length=120)),
            ("status", models.CharField(choices=[(x, x) for x in ("reserved", "settled", "released", "uncertain")], max_length=16)),
            ("request_fingerprint", models.CharField(max_length=64)), ("reserved_pico", models.BigIntegerField()),
            ("precedence", models.CharField(max_length=24)), ("source_currency", models.CharField(max_length=3)),
            ("tariff_version", models.CharField(max_length=80)), ("pinned_rates", models.JSONField()),
            ("hold_expires_at", models.DateTimeField()), ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ("resolved_at", models.DateTimeField(null=True)), ("release_reason", models.CharField(blank=True, max_length=120)),
            ("account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="ai_reservations", to="dcm_billing.tokenaccount")),
            ("fx_snapshot", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to="dcm_billing.fxratesnapshot")),
        ], options={"indexes": [models.Index(fields=["account", "status"], name="dcm_bill_hold_status_idx")], "constraints": [models.UniqueConstraint(fields=("account", "reference"), name="dcm_bill_ai_hold_unique")]}),
        migrations.CreateModel(name="AISettlement", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("usage", models.JSONField()), ("usage_fingerprint", models.CharField(max_length=64)),
            ("source_amount", models.CharField(max_length=64)), ("actual_pico", models.BigIntegerField()),
            ("charged_pico", models.BigIntegerField()), ("overrun_pico", models.BigIntegerField()),
            ("tokens_debited", models.BigIntegerField()), ("carry_before_pico", models.BigIntegerField()),
            ("carry_after_pico", models.BigIntegerField()), ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ("reservation", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="settlement", to="dcm_billing.aireservation")),
            ("debit_entry", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="ai_settlements", to="dcm_billing.tokenentry")),
        ]),
        migrations.CreateModel(name="AISettlementReversal", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("reason", models.CharField(max_length=120)), ("tokens_restored", models.BigIntegerField()),
            ("carry_before_pico", models.BigIntegerField()), ("carry_after_pico", models.BigIntegerField()),
            ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ("settlement", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="reversal", to="dcm_billing.aisettlement")),
            ("restore_entry", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="ai_settlement_reversals", to="dcm_billing.tokenentry")),
        ]),
    ]
