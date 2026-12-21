from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("dcm_ai_policy", "0006_app_config_groups_guard")]
    operations = [migrations.RemoveField(model_name="aimodelpolicy", name="verified_execution")]
