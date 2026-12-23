from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_ai_policy", "0011_remove_team_route")]

    operations = [
        migrations.AlterField(
            model_name="aiguardreservation",
            name="user",
            field=models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.DO_NOTHING, null=True, related_name="+"),
        ),
    ]
