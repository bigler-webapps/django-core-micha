"""Release the guard reservations still open on the removed team route (data step, kept apart from the schema step 0011)."""
from django.db import migrations
from django.utils import timezone


def release_open_team_reservations(apps, schema_editor):
    """A reservation held on the removed team route can no longer be settled there; settling it as a user charge would bill the wrong party."""
    apps.get_model("dcm_ai_policy", "AIGuardReservation").objects.filter(mode="team", status="reserved").update(
        status="released", release_reason="team_route_removed", resolved_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("dcm_ai_policy", "0009_team_pool_reservation")]

    operations = [migrations.RunPython(release_open_team_reservations, migrations.RunPython.noop)]
