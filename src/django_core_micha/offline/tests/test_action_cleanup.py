"""What is kept of device actions, and the nightly command that deletes it (F09)."""

from __future__ import annotations

import datetime
import logging
import uuid
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone

from django_core_micha.offline.models import DeviceAction, TargetChange
from django_core_micha.offline.tests.action_support import make_user

pytestmark = pytest.mark.django_db


def days_ago(days: int) -> datetime.datetime:
    return timezone.now() - datetime.timedelta(days=days)


def keep(user, label, *, created=0, happened=0, answer="applied"):
    """A kept action; `created_at` is set afterwards because the field stamps itself."""
    row = DeviceAction.objects.create(
        user=user, action_id=uuid.uuid4(), target=f"target-{label}", happened_at=days_ago(happened), answer=answer
    )
    DeviceAction.objects.filter(pk=row.pk).update(created_at=days_ago(created))
    return row


def note(target, *, changed=0):
    row = TargetChange.objects.create(target=target, changed_at=timezone.now())
    TargetChange.objects.filter(pk=row.pk).update(changed_at=days_ago(changed))
    return row


def run_cleanup() -> str:
    out = StringIO()
    call_command("cleanup_device_actions", stdout=out)
    return out.getvalue()


def state():
    return {
        model.__name__: sorted(map(repr, model.objects.values_list()))
        for model in (DeviceAction, TargetChange)
    }


def test_rows_older_than_thirty_days_are_deleted_and_newer_ones_stay():
    user = make_user("one")
    old, recent = keep(user, "old", created=31), keep(user, "recent", created=29)
    # the age of the row counts, not the time the person acted
    late_but_fresh = keep(user, "late-arrival", created=0, happened=60)
    early_but_stale = keep(user, "stale", created=45, happened=0)
    old_change, recent_change = note("t-old", changed=31), note("t-recent", changed=29)

    run_cleanup()

    assert set(DeviceAction.objects.values_list("pk", flat=True)) == {recent.pk, late_but_fresh.pk}
    assert set(TargetChange.objects.values_list("pk", flat=True)) == {recent_change.pk}
    assert not DeviceAction.objects.filter(pk__in=[old.pk, early_but_stale.pk]).exists()
    assert not TargetChange.objects.filter(pk=old_change.pk).exists()


def test_running_it_twice_changes_nothing_the_second_time():
    user = make_user("one")
    keep(user, "old", created=40)
    keep(user, "recent", created=2)
    note("t-old", changed=40)
    note("t-recent", changed=2)

    run_cleanup()
    after_first = state()
    run_cleanup()

    assert state() == after_first
    assert DeviceAction.objects.count() == 1
    assert TargetChange.objects.count() == 1


def test_it_runs_on_an_empty_table():
    run_cleanup()

    assert not DeviceAction.objects.exists()
    assert not TargetChange.objects.exists()


def test_a_deleted_account_takes_its_rows_along():
    gone, staying = make_user("gone"), make_user("staying")
    keep(gone, "gone-1")
    keep(gone, "gone-2", created=5)
    kept = keep(staying, "staying")
    note("target-gone-1")

    gone.delete()

    assert list(DeviceAction.objects.all()) == [kept]
    assert TargetChange.objects.filter(target="target-gone-1").exists()  # it names no person


def test_only_person_id_target_time_and_answer_are_kept():
    assert {f.name for f in DeviceAction._meta.concrete_fields} - {"id"} == {
        "user",
        "action_id",
        "target",
        "happened_at",
        "answer",
        "created_at",
    }
    assert {f.name for f in TargetChange._meta.concrete_fields} - {"id"} == {"target", "changed_at"}


def test_an_id_is_unique_per_person_and_a_target_is_noted_once():
    one, two = make_user("one"), make_user("two")
    action_id = uuid.uuid4()
    make = lambda user, aid: DeviceAction.objects.create(  # noqa: E731
        user=user, action_id=aid, target="t", happened_at=timezone.now(), answer="applied"
    )
    make(one, action_id)

    make(two, action_id)  # another person may use the same id
    with pytest.raises(IntegrityError), transaction.atomic():
        make(one, action_id)

    note("t-once")
    with pytest.raises(IntegrityError), transaction.atomic():
        TargetChange.objects.create(target="t-once", changed_at=timezone.now())


def test_nothing_of_it_stands_in_the_log(caplog):
    user = make_user("one")
    rows = [keep(user, "old", created=40), keep(user, "recent", created=1)]
    tokens = [str(row.action_id) for row in rows] + [row.target for row in rows]
    tokens += [user.username, user.email, "t-old-change"]
    note("t-old-change", changed=40)

    with caplog.at_level(logging.DEBUG):
        run_cleanup()
        run_cleanup()

    skipped = {"exc_info", "exc_text", "stack_info"}
    logged = "\n".join(
        record.getMessage() + repr({key: value for key, value in vars(record).items() if key not in skipped})
        for record in caplog.records
    )
    for token in tokens:
        assert token not in logged
