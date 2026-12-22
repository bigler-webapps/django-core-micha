"""Drop the guard's legacy team route; forward-only."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_ai_policy", "0010_release_open_team_reservations")]

    operations = [
        migrations.AlterField(
            model_name="aiguardreservation",
            name="mode",
            field=models.CharField(choices=[("free", "free"), ("tokens", "tokens"), ("pool", "pool")], max_length=8),
        ),
        migrations.RemoveField(model_name="aiguardreservation", name="team_reservation_id"),
    ]
