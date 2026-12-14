from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0016_central_withdrawal")]
    operations = [
        migrations.CreateModel(
            name="BillingRuleSnapshot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("app", models.CharField(max_length=80)),
                ("scope_type", models.CharField(max_length=16)),
                ("scope_key", models.CharField(max_length=128)),
                ("revision", models.PositiveBigIntegerField()),
                ("revoked", models.BooleanField(default=False)),
                ("payload", models.JSONField(default=dict)),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("app", "scope_type", "scope_key"), name="dcm_bill_rule_scope_unique"),
                models.CheckConstraint(condition=models.Q(revision__gt=0), name="dcm_bill_rule_revision_positive"),
            ]},
        ),
    ]
