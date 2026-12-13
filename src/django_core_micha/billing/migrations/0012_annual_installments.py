import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0011_published_catalogue")]
    operations = [migrations.CreateModel(name="AnnualInstallment", fields=[
        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
        ("term_start", models.DateTimeField()),
        ("index", models.PositiveSmallIntegerField()),
        ("due_at", models.DateTimeField()),
        ("expires_at", models.DateTimeField()),
        ("amount", models.PositiveBigIntegerField()),
        ("status", models.CharField(choices=[(x, x) for x in ("granted", "missed", "ended")], max_length=8)),
        ("grant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="dcm_billing.tokenentry")),
        ("subscription", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="installments", to="dcm_billing.subscription")),
    ], options={"constraints": [models.UniqueConstraint(fields=("subscription", "term_start", "index"), name="dcm_bill_installment_unique")]})]
