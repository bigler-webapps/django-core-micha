from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('django_core_micha_messaging', '0002_group_keyed_conversation'),
    ]

    operations = [
        migrations.AddField(
            model_name='message',
            name='mail_requested',
            field=models.BooleanField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='message',
            name='mail_recipient_count',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
