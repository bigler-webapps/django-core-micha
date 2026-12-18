from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0024_token_debit_sources")]
    operations = [
        migrations.AddField(
            model_name="teamseat",
            name="state",
            field=models.CharField(choices=[("pending", "pending"), ("active", "active")], default="active", max_length=8),
        ),
        migrations.AddConstraint(
            model_name="teamseat",
            constraint=models.UniqueConstraint(condition=models.Q(("state", "pending")), fields=("package", "user"), name="dcm_bill_pending_seat_unique"),
        ),
        migrations.AddConstraint(
            model_name="teamseat",
            constraint=models.CheckConstraint(condition=models.Q(("state", "pending"), _negated=True) | models.Q(("active", False)), name="dcm_bill_pending_seat_inactive"),
        ),
    ]
