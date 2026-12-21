import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("dcm_ai_policy", "0007_remove_verified_execution")]
AFTER = [("dcm_ai_policy", "0008_remove_masking_policy")]


@pytest.mark.django_db(transaction=True)
def test_migration_drops_the_masking_table_holding_a_row():
    executor = MigrationExecutor(connection)
    try:
        executor.migrate(BEFORE)
        old = executor.loader.project_state(BEFORE).apps.get_model("dcm_ai_policy", "AIMaskingPolicy")
        old.objects.create(app_id="app", environment="test", revision=3, profiles={"baseline": {}})
        assert old._meta.db_table in connection.introspection.table_names()
        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        assert old._meta.db_table not in connection.introspection.table_names()
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
