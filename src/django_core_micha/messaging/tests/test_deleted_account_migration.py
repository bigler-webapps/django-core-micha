"""Migration 0004: a private chat may lose one account; two chats of the same people stay impossible."""
import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

LABEL = "django_core_micha_messaging"
BEFORE = (LABEL, "0003_message_announcement_mail")
AFTER = (LABEL, "0004_direct_chat_outlives_deleted_account")

pytestmark = pytest.mark.django_db(transaction=True)


def _migrate(target):
    executor = MigrationExecutor(connection)
    executor.migrate([target])
    return MigrationExecutor(connection).loader.project_state([target]).apps


def _rows(apps):
    User = apps.get_model("auth", "User")
    App = apps.get_model(LABEL, "MessagingApp")
    Scope = apps.get_model(LABEL, "MessagingScope")
    app = App.objects.create(app_key="migration-app", keyset_id="test")
    scope = Scope.objects.create(app=app, kind="global")
    people = [User.objects.create(username=name) for name in ("ann", "bea", "carl")]
    return apps.get_model(LABEL, "Conversation"), app, scope, people


@pytest.fixture
def at_latest():
    yield
    _migrate(AFTER)


def test_existing_chats_are_unchanged_and_one_side_may_now_be_empty(at_latest):
    apps = _migrate(BEFORE)
    Conversation, app, scope, (ann, bea, carl) = _rows(apps)
    kept = Conversation.objects.create(app=app, scope=scope, kind="direct", user_low=ann, user_high=bea)
    group = Conversation.objects.create(app=app, scope=scope, kind="group", external_key="g")
    with pytest.raises(IntegrityError), transaction.atomic():
        Conversation.objects.create(app=app, scope=scope, kind="direct", user_low=ann, user_high=None)

    apps = _migrate(AFTER)
    Conversation = apps.get_model(LABEL, "Conversation")

    row = Conversation.objects.get(pk=kept.pk)
    assert (row.user_low_id, row.user_high_id, row.kind) == (ann.pk, bea.pk, "direct")
    assert Conversation.objects.get(pk=group.pk).external_key == "g"
    assert Conversation.objects.count() == 2
    half = Conversation.objects.create(app_id=app.pk, scope_id=scope.pk, kind="direct", user_low_id=ann.pk, user_high_id=None)
    assert half.user_high_id is None


def test_two_chats_of_the_same_two_people_stay_impossible(at_latest):
    apps = _migrate(AFTER)
    Conversation, app, scope, (ann, bea, carl) = _rows(apps)
    Conversation.objects.create(app=app, scope=scope, kind="direct", user_low=ann, user_high=bea)

    with pytest.raises(IntegrityError), transaction.atomic():
        Conversation.objects.create(app=app, scope=scope, kind="direct", user_low=ann, user_high=bea)

    # Another pair, and chats that lost their other side (NULL is never equal to NULL), are fine.
    Conversation.objects.create(app=app, scope=scope, kind="direct", user_low=ann, user_high=carl)
    Conversation.objects.create(app=app, scope=scope, kind="direct", user_low=ann, user_high=None)
    Conversation.objects.create(app=app, scope=scope, kind="direct", user_low=ann, user_high=None)
    assert Conversation.objects.filter(kind="direct").count() == 4
