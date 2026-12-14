from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_ai_policy", "0004_operator_route")]
    operations = [migrations.AddField(
        model_name="aimodelpolicy", name="access",
        field=models.JSONField(blank=True, default=None, null=True),
    )]
