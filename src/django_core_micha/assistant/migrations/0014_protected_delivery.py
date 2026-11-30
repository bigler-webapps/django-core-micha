from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0013_live_group_grants")]
    operations = [
        migrations.AddField(model_name="assistantturn", name="protected_replay", field=models.JSONField(blank=True, default=None, null=True)),
        migrations.AddField(model_name="assistantturn", name="protected_names", field=models.TextField(blank=True, default="")),
    ]

