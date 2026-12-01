from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0015_mcp_connections")]

    operations = [
        migrations.AddField(
            model_name="assistantturn", name="protected_input",
            field=models.JSONField(blank=True, default=None, null=True),
        ),
    ]
