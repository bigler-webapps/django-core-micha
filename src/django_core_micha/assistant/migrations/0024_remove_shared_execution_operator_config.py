from django.db import migrations


class Migration(migrations.Migration):
    """Forward-only removal of the shared-chat sender, the operator-route flag, execution results and the local admin override.

    The three turn columns and the ``AssistantConfig`` table are dropped together with their content; there is no
    reverse operation that could restore the data.
    """

    dependencies = [("dcm_assistant", "0023_grant_effects")]
    operations = [
        migrations.RemoveField(model_name="assistantturn", name="sender"),
        migrations.RemoveField(model_name="assistantturn", name="operator_route_required"),
        migrations.RemoveField(model_name="assistantturn", name="execution_results"),
        migrations.DeleteModel(name="AssistantConfig"),
    ]
