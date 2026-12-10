from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0019_chat_object_grants")]

    operations = [
        migrations.AddField(
            model_name="mcpconnection", name="object_grants",
            field=models.JSONField(default=dict),
        ),
    ]
