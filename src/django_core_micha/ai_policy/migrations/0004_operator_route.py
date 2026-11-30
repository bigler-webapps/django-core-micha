from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_ai_policy", "0003_masking_policy")]
    operations = [migrations.AddField(
        model_name="aimodelpolicy", name="operator_route",
        field=models.JSONField(blank=True, default=None, null=True),
    ), migrations.AddField(
        model_name="aimodelpolicy", name="acknowledgement_binding",
        field=models.JSONField(blank=True, default=None, null=True),
    )]
