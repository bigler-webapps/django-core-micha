from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0020_team_billing")]
    operations = [
        migrations.CreateModel(name="TeamSubscriptionClaim", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("app", models.CharField(max_length=80)),
            ("environment", models.CharField(max_length=80)),
            ("team", models.UUIDField()),
            ("pending_attempt", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="team_subscription_claim", to="dcm_billing.checkoutattempt")),
        ], options={"constraints": [
            models.UniqueConstraint(fields=("app", "environment", "team"), name="dcm_team_claim_identity_uq"),
            models.CheckConstraint(condition=~models.Q(app="") & ~models.Q(environment=""), name="dcm_team_claim_nonempty"),
        ]}),
        migrations.CreateModel(name="TeamPaidTerm", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("settlement_reference", models.CharField(max_length=255, unique=True)),
            ("starts_at", models.DateTimeField()),
            ("ends_at", models.DateTimeField()),
            ("interval", models.CharField(choices=[("month", "month"), ("year", "year")], max_length=5)),
            ("monthly_allowance", models.PositiveBigIntegerField()),
            ("ended_at", models.DateTimeField(blank=True, null=True)),
            ("checkout_attempt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="team_paid_terms", to="dcm_billing.checkoutattempt")),
            ("claim", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="paid_terms", to="dcm_billing.teamsubscriptionclaim")),
            ("package", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="paid_terms", to="dcm_billing.teampackage")),
        ], options={"constraints": [
            models.UniqueConstraint(fields=("claim", "starts_at"), name="dcm_team_term_start_uq"),
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")), name="dcm_team_term_dates_valid"),
            models.CheckConstraint(condition=models.Q(monthly_allowance__gt=0), name="dcm_team_term_allowance_pos"),
            models.CheckConstraint(condition=models.Q(interval__in=("month", "year")), name="dcm_team_term_interval_valid"),
            models.CheckConstraint(condition=~models.Q(settlement_reference=""), name="dcm_team_term_settlement_nonempty"),
        ]}),
        migrations.CreateModel(name="TeamTermInstallment", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("index", models.PositiveSmallIntegerField()),
            ("due_at", models.DateTimeField()),
            ("expires_at", models.DateTimeField()),
            ("amount", models.PositiveBigIntegerField()),
            ("status", models.CharField(choices=[("granted", "granted"), ("missed", "missed"), ("ended", "ended")], max_length=8)),
            ("grant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="dcm_billing.tokenentry")),
            ("term", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="installments", to="dcm_billing.teampaidterm")),
        ], options={"constraints": [
            models.UniqueConstraint(fields=("term", "index"), name="dcm_team_installment_uq"),
            models.CheckConstraint(condition=models.Q(index__lt=12) & models.Q(amount__gt=0) & models.Q(expires_at__gt=models.F("due_at")), name="dcm_team_installment_valid"),
        ]}),
    ]
