from django.db import migrations, models

import django_core_micha.assistant.models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0022_group_selection_binding")]
    operations = [
        migrations.AddField(
            model_name="assistantchat", name="effect_grants",
            field=models.JSONField(default=django_core_micha.assistant.models.default_effects)),
        migrations.AddField(
            model_name="mcpconnection", name="effects",
            field=models.JSONField(default=django_core_micha.assistant.models.default_effects)),
    ]
