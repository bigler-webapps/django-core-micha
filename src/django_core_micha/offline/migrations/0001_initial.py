import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TargetChange',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('target', models.CharField(max_length=200, unique=True)),
                ('changed_at', models.DateTimeField()),
            ],
            options={
                'indexes': [models.Index(fields=['changed_at'], name='dcm_offline_target_changed_ix')],
            },
        ),
        migrations.CreateModel(
            name='DeviceAction',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('action_id', models.UUIDField()),
                ('target', models.CharField(max_length=200)),
                ('happened_at', models.DateTimeField()),
                ('answer', models.CharField(choices=[('applied', 'Applied'), ('overtaken', 'Overtaken'), ('refused', 'Refused'), ('gone', 'Gone')], max_length=16)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [models.Index(fields=['created_at'], name='dcm_offline_action_created_ix')],
                'constraints': [models.UniqueConstraint(fields=('user', 'action_id'), name='dcm_offline_action_user_id_uniq')],
            },
        ),
    ]
