import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('contenttypes', '0002_remove_content_type_name'),
        ('django_core_micha_activity', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ActivityVisit',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('app_key', models.CharField(max_length=64)),
                ('object_id', models.CharField(max_length=64)),
                ('area', models.CharField(max_length=64)),
                ('day', models.DateField()),
                ('content_type', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='contenttypes.contenttype')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [models.Index(fields=['app_key', 'day'], name='activity_visit_app_day_ix')],
                'constraints': [models.UniqueConstraint(fields=('app_key', 'content_type', 'object_id', 'day', 'area', 'user'), name='activity_visit_scope_day_uniq')],
            },
        ),
        migrations.CreateModel(
            name='ActivityOpening',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('app_key', models.CharField(max_length=64)),
                ('object_id', models.CharField(max_length=64)),
                ('first_day', models.DateField()),
                ('content_type', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='contenttypes.contenttype')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('app_key', 'content_type', 'object_id', 'user'), name='activity_opening_user_uniq')],
            },
        ),
        migrations.CreateModel(
            name='ActivityVisitSum',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('app_key', models.CharField(max_length=64)),
                ('object_id', models.CharField(max_length=64)),
                ('area', models.CharField(blank=True, default='', max_length=64)),
                ('kind', models.CharField(max_length=5)),
                ('period', models.DateField()),
                ('people', models.PositiveIntegerField()),
                ('content_type', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='contenttypes.contenttype')),
            ],
            options={
                'indexes': [models.Index(fields=['app_key', 'kind', 'period'], name='activity_sum_app_period_ix')],
                'constraints': [models.UniqueConstraint(fields=('app_key', 'content_type', 'object_id', 'kind', 'period', 'area'), name='activity_sum_period_uniq')],
            },
        ),
        migrations.CreateModel(
            name='ActivityObjectFinal',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('app_key', models.CharField(max_length=64)),
                ('object_id', models.CharField(max_length=64)),
                ('opened_people', models.PositiveIntegerField()),
                ('never_opened_people', models.PositiveIntegerField(blank=True, null=True)),
                ('fixed_on', models.DateField()),
                ('content_type', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='contenttypes.contenttype')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('app_key', 'content_type', 'object_id'), name='activity_final_scope_uniq')],
            },
        ),
    ]
