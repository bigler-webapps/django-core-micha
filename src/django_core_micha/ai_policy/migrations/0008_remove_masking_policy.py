from django.db import migrations


class Migration(migrations.Migration):
    """The masking profiles are built into the core, the stored publication is dropped.

    Forward-only by decision: recovery is compatible code. Reversing recreates only an empty table; the dropped
    publication rows are not restored.
    """

    dependencies = [("dcm_ai_policy", "0007_remove_verified_execution")]
    operations = [migrations.DeleteModel(name="AIMaskingPolicy")]
