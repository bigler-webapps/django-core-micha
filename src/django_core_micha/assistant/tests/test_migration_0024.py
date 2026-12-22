"""Migration 0024 drops the shared-chat sender, the operator-route flag, the execution results and AssistantConfig."""
import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = "0023_grant_effects"
AFTER = "0024_remove_shared_execution_operator_config"


def _columns(table):
    with connection.cursor() as cursor:
        return {column.name for column in connection.introspection.get_table_description(cursor, table)}


def _tables():
    with connection.cursor() as cursor:
        return set(connection.introspection.table_names(cursor))


@pytest.mark.django_db(transaction=True)
def test_the_removed_columns_and_table_go_and_the_rest_of_the_data_stays():
    executor = MigrationExecutor(connection)
    executor.migrate([("dcm_assistant", BEFORE)])
    old_apps = executor.loader.project_state([("dcm_assistant", BEFORE)]).apps
    User = old_apps.get_model("auth", "User")
    Chat = old_apps.get_model("dcm_assistant", "AssistantChat")
    Turn = old_apps.get_model("dcm_assistant", "AssistantTurn")
    Config = old_apps.get_model("dcm_assistant", "AssistantConfig")
    try:
        owner = User.objects.create(username="migration-owner")
        sender = User.objects.create(username="migration-sender")
        chat = Chat.objects.create(owner_id=owner.pk, title="Kept title")
        turn = Turn.objects.create(
            chat_id=chat.pk, sequence=1, user_text="Kept question", assistant_text="Kept answer", state="completed",
            sender_id=sender.pk, operator_route_required=True,
            execution_results=[{"language": "python", "stdout": "synthetic"}])
        Config.objects.create(limit_usd_micros=5, disabled_entries=["x"], default_entry="entry")
        assert {"sender_id", "operator_route_required", "execution_results"} <= _columns("dcm_assistant_assistantturn")
        assert "dcm_assistant_assistantconfig" in _tables()

        executor = MigrationExecutor(connection)
        executor.migrate([("dcm_assistant", AFTER)])
        apps = executor.loader.project_state([("dcm_assistant", AFTER)]).apps
        columns = _columns("dcm_assistant_assistantturn")
        assert not columns & {"sender_id", "operator_route_required", "execution_results"}
        assert "dcm_assistant_assistantconfig" not in _tables()
        MigratedTurn = apps.get_model("dcm_assistant", "AssistantTurn")
        kept = MigratedTurn.objects.get(pk=turn.pk)
        assert (kept.user_text, kept.assistant_text, kept.state, kept.chat_id) == (
            "Kept question", "Kept answer", "completed", chat.pk)
        assert apps.get_model("dcm_assistant", "AssistantChat").objects.get(pk=chat.pk).title == "Kept title"
        with pytest.raises(LookupError):
            apps.get_model("dcm_assistant", "AssistantConfig")
    finally:
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
