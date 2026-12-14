from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0019_metering_allowance")]
    operations = [
        migrations.AddField("teampackage", "purchase_attempt", models.OneToOneField("dcm_billing.checkoutattempt", null=True, on_delete=models.PROTECT)),
        migrations.AddField("teampackage", "term_revision", models.PositiveBigIntegerField(null=True)),
        migrations.AddField("teampackage", "term_start", models.DateTimeField(null=True)),
        migrations.CreateModel(name="TeamBinding", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("app", models.CharField(max_length=80)),
            ("team", models.UUIDField()),
            ("package", models.ForeignKey("dcm_billing.teampackage", on_delete=models.PROTECT)),
            ("revision", models.PositiveBigIntegerField()),
            ("ceilings", models.JSONField()),
            ("revoked", models.BooleanField(default=False)),
            ("current", models.BooleanField(default=True)),
        ], options={"constraints": [
            models.UniqueConstraint(fields=("app", "team", "revision"), name="dcm_binding_revision"),
            models.UniqueConstraint(fields=("app", "team"), condition=Q(current=True), name="dcm_binding_team"),
            models.UniqueConstraint(fields=("package",), condition=Q(current=True), name="dcm_binding_package"),
        ]}),
        migrations.AddField("aireservation", "binding", models.ForeignKey("dcm_billing.teambinding", null=True, on_delete=models.PROTECT)),
        migrations.AddField("aireservation", "team_member_id", models.CharField(max_length=255, null=True)),
        migrations.AddField("aireservation", "team_operation", models.CharField(max_length=64, null=True, unique=True)),
        migrations.AddField("aireservation", "team_term", models.PositiveBigIntegerField(null=True)),
        migrations.AddField("checkoutattempt", "team_uuid", models.UUIDField(null=True)),
        migrations.AddField("checkoutattempt", "team_environment", models.CharField(max_length=80, null=True)),
    ]
