import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """A private chat may lose one of its two accounts and stays with the other.

    The rule "a private chat has two people" (`msg_direct_has_canonical_pair`) goes. The
    rule against two chats of the same two people (`msg_direct_app_scope_pair_uniq`)
    stays unchanged: a chat with one side missing carries a NULL there, and NULL is never
    equal to NULL, so chats of different deleted people do not collide, while two chats of
    the same two living people still do. Existing rows all have both sides, so no data
    changes. Older code expects two people in a private chat: forward-only once the first
    account with a private chat has been deleted.
    """

    dependencies = [
        ('django_core_micha_messaging', '0003_message_announcement_mail'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='conversation',
            name='msg_direct_has_canonical_pair',
        ),
        migrations.AlterField(
            model_name='conversation',
            name='user_high',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='messaging_conversations_high', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='conversation',
            name='user_low',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='messaging_conversations_low', to=settings.AUTH_USER_MODEL),
        ),
    ]
