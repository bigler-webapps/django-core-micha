from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0017_tool_validity_references")]
    operations = [
        migrations.AddField(model_name="assistantturn", name="operator_route_required",
                            field=models.BooleanField(default=False)),
    ]
