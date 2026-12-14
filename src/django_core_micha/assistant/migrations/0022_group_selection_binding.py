from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0021_mcp_refresh_token")]
    operations = [
        migrations.AddField(model_name="assistantchat", name="selected_entry_id", field=models.CharField(blank=True, default="", max_length=64)),
        migrations.AddField(model_name="assistantchat", name="selected_policy_revision", field=models.PositiveBigIntegerField(blank=True, null=True)),
        migrations.AddField(model_name="assistantturn", name="selection_id", field=models.CharField(blank=True, default="", max_length=64)),
        migrations.AddField(model_name="assistantturn", name="policy_revision", field=models.PositiveBigIntegerField(blank=True, null=True)),
    ]
