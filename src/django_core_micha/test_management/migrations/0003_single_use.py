from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dcm_test_management", "0002_testmailmessage")]

    operations = [
        migrations.AddField(model_name="testrun", name="single_use", field=models.BooleanField(default=False)),
        migrations.AlterField(model_name="testrun", name="status", field=models.CharField(max_length=16, default="active", choices=[("active", "Active"), ("recoverable", "Recoverable"), ("reset", "Reset"), ("closed", "Closed"), ("pending_disposal", "Pending disposal")])),
        migrations.AlterField(model_name="testaccount", name="status", field=models.CharField(max_length=20, default="active", choices=[("active", "Active"), ("deleted", "Deleted"), ("cleanup_failed", "Cleanup failed"), ("revoked", "Revoked; retained until disposal")])),
        migrations.AlterField(model_name="testfixture", name="status", field=models.CharField(max_length=20, default="active", choices=[("active", "Active"), ("deleted", "Deleted"), ("cleanup_failed", "Cleanup failed"), ("revoked", "Revoked; retained until disposal")])),
    ]
