from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0016_assistantturn_protected_input")]
    operations = [migrations.AddField(model_name="assistantturn", name="tool_validity_references", field=models.JSONField(blank=True, default=list))]
