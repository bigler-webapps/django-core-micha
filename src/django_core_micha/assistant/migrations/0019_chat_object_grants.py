from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_assistant", "0018_operator_route_grant")]

    operations = [
        migrations.AddField(
            model_name="assistantchat", name="object_grants",
            field=models.JSONField(blank=True, default=None, null=True),
        ),
    ]

