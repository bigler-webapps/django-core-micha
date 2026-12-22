"""Upgrading past the removal of the guard's team route: open team reservations are released, nothing else changes."""
import datetime

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("dcm_ai_policy", "0009_team_pool_reservation")]
AFTER = [("dcm_ai_policy", "0011_remove_team_route")]


def _reservation(model, user, reference, mode, status):
    return model.objects.create(reference=reference, user_id=user.pk, app="app", month=datetime.date(2026, 12, 1), group="paid",
                                mode=mode, purpose="chat", model="m", status=status, request_fingerprint="f" * 64)


@pytest.mark.django_db(transaction=True)
def test_upgrade_releases_open_team_reservations_and_leaves_the_rest():
    user = get_user_model().objects.create_user(username="team-route-user")
    try:
        MigrationExecutor(connection).migrate(BEFORE)
        apps = MigrationExecutor(connection).loader.project_state(BEFORE).apps
        model = apps.get_model("dcm_ai_policy", "AIGuardReservation")
        _reservation(model, user, "open-team", "team", "reserved")
        _reservation(model, user, "settled-team", "team", "settled")
        _reservation(model, user, "open-tokens", "tokens", "reserved")
        _reservation(model, user, "open-pool", "pool", "reserved")

        MigrationExecutor(connection).migrate(AFTER)

        upgraded = MigrationExecutor(connection).loader.project_state(AFTER).apps
        rows = {row.reference: row for row in upgraded.get_model("dcm_ai_policy", "AIGuardReservation").objects.all()}
        assert rows["open-team"].status == "released"
        assert rows["open-team"].release_reason == "team_route_removed"
        assert rows["open-team"].resolved_at is not None
        assert (rows["settled-team"].status, rows["open-tokens"].status, rows["open-pool"].status) == ("settled", "reserved", "reserved")
        assert all(row.release_reason == "" for name, row in rows.items() if name != "open-team")
        with connection.cursor() as cursor:
            columns = {column.name for column in connection.introspection.get_table_description(cursor, "dcm_ai_policy_aiguardreservation")}
        assert "team_reservation_id" not in columns
    finally:
        call_command("migrate", run_syncdb=True, verbosity=0)
