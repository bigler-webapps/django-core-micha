import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_billing", "0010_ai_metering")]

    operations = [
        migrations.CreateModel(name="PublishedCatalogue", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("app", models.CharField(max_length=80)),
            ("scope", models.CharField(max_length=16)),
            ("revision", models.PositiveIntegerField()),
            ("content", models.JSONField()),
            ("content_id", models.CharField(max_length=64)),
            ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
        ], options={"constraints": [models.UniqueConstraint(fields=("app", "scope", "revision"), name="dcm_bill_catalogue_revision_uq")]}),
        migrations.CreateModel(name="PublishedPriceIdentity", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("offer_key", models.CharField(max_length=40)),
            ("term", models.CharField(max_length=16)),
            ("currency", models.CharField(max_length=3)),
            ("amount_minor", models.PositiveIntegerField()),
            ("price_ref", models.CharField(max_length=255)),
            ("catalogue", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="prices", to="dcm_billing.publishedcatalogue")),
        ], options={"constraints": [models.UniqueConstraint(fields=("catalogue", "offer_key", "term", "currency"), name="dcm_bill_published_price_uq")]}),
        migrations.AddField(model_name="contract", name="published_price", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="dcm_billing.publishedpriceidentity")),
    ]
