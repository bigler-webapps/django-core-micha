"""Add the nullable level of a message waiting for the daily mail."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("django_core_micha_notifications", "0012_notificationpushactiontoken")]

    operations = [
        migrations.AddField(
            model_name="notificationdelivery",
            name="level",
            field=models.CharField(blank=True, max_length=32, null=True),
        ),
    ]
