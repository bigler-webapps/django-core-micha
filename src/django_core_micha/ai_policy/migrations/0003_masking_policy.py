from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_ai_policy", "0002_stable_families")]
    operations = [migrations.CreateModel(name="AIMaskingPolicy", fields=[
        ("id", models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False, serialize=False)),
        ("app_id", models.CharField(max_length=128)),
        ("environment", models.CharField(max_length=128)),
        ("revision", models.PositiveBigIntegerField()),
        ("profiles", models.JSONField(default=dict)),
    ])]
