import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0023_central_token_prices")]
    operations = [
        migrations.CreateModel(
            name="TokenDebitSource",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("amount", models.PositiveBigIntegerField()),
                ("debit", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="debit_sources", to="dcm_billing.tokenentry")),
                ("source", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="debit_uses", to="dcm_billing.tokenentry")),
            ],
        ),
        migrations.AddConstraint(
            model_name="tokendebitsource",
            constraint=models.UniqueConstraint(fields=("debit", "source"), name="dcm_bill_debit_source_unique"),
        ),
        migrations.AddConstraint(
            model_name="tokendebitsource",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="dcm_bill_debit_source_positive"),
        ),
    ]
