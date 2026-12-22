from django.db import migrations, models


class Migration(migrations.Migration):
    """Guard reservations paid from a team pool, and the mark of a fallback to own tokens."""

    dependencies = [("dcm_ai_policy", "0008_remove_masking_policy")]
    operations = [
        migrations.AlterField(
            model_name="aiguardreservation", name="mode",
            field=models.CharField(max_length=8, choices=[("free", "free"), ("tokens", "tokens"), ("team", "team"),
                                                          ("pool", "pool")]),
        ),
        migrations.AddField(model_name="aiguardreservation", name="pool_team_id",
                            field=models.BigIntegerField(blank=True, null=True)),
        migrations.AddField(model_name="aiguardreservation", name="pool_fallback",
                            field=models.BooleanField(default=False)),
        migrations.AddIndex(model_name="aiguardreservation",
                            index=models.Index(fields=["pool_team_id", "status"], name="dcm_ai_guard_pool_idx")),
    ]
