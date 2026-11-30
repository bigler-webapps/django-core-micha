"""Concurrent start and instance identity evidence for single-use runs."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
import json
import time
import uuid

import pytest
from django.db import close_old_connections, connection
from django.test import override_settings

from django_core_micha.scripts import isolated_test_start as starter
from django_core_micha.scripts import test_management_disposal as disposal
from django_core_micha.test_management import activation, services
from django_core_micha.test_management.models import TestRun
from tests.test_test_management import INSTANCE
from tests.test_test_management_disposal import ENV, FIRST, SECOND, runtime
from tests.test_test_management_single_use import CONFIG, SingleUseAdapter, client, start


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_postgresql_serializes_competing_first_starts(client):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locking")
    instance = activation.ensure_instance()
    entered, release = Event(), Event()
    backend_pids = {}
    contender_ready = Event()

    def hold_start(self, *, run, baseline):
        entered.set()
        assert release.wait(10)
        return {}

    def create(key):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                backend_pids[key] = cursor.fetchone()[0]
            if key == "second":
                contender_ready.set()
            return services.create_run({"idempotency_key": key, "mode": "single_use", "instance_id": instance.instance_id})
        except activation.TestManagementError as exc:
            return exc.code
        finally:
            close_old_connections()

    with patch.object(services, "ensure_instance", return_value=instance), patch.object(SingleUseAdapter, "start_run", hold_start):
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(create, "first")
            try:
                assert entered.wait(10)
                second = pool.submit(create, "second")
                assert contender_ready.wait(10)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_blocking_pids(%s)", [backend_pids["second"]])
                        if backend_pids["first"] in cursor.fetchone()[0]:
                            break
                    assert not second.done(), "Competing start completed without waiting for the parent lock"
                    time.sleep(0.05)
                else:
                    pytest.fail("Competing start did not reach a blocked lock acquisition")
            finally:
                release.set()
            assert first.result(timeout=10).idempotency_key == "first"
            assert second.result(timeout=10) == "single_use_conflict"
    assert TestRun.objects.filter(instance=instance).count() == 1


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_persisted_instance_identity_matches_project_completion(client, runtime):
    # The launcher fixture simulates Docker; this proves identity mapping only.
    root, _, _, _, _ = runtime
    handle = start(client).data["handle"]
    run = TestRun.objects.select_related("instance").get(handle=handle)
    assert run.instance.instance_id == uuid.UUID(INSTANCE)
    project = "alpha-tm-" + run.instance.instance_id.hex
    assert starter.project_instance(project, "alpha") == run.instance.instance_id
    assert starter.project_instance(FIRST, "alpha") != run.instance.instance_id
    starter.dispose_isolated_instance(root, FIRST, ENV)
    marker = disposal._journal_path(FIRST).with_suffix(".completed.json")
    assert json.loads(marker.read_text()) == {"project": FIRST, "state": "disposed"}
    assert not disposal._journal_path(project).with_suffix(".completed.json").exists()
    assert not disposal._journal_path(SECOND).with_suffix(".completed.json").exists()
    run.refresh_from_db()
    assert run.instance.instance_id == uuid.UUID(INSTANCE)


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_matching_project_completion_has_same_instance_identifier(client, runtime):
    root, _, _, _, _ = runtime
    handle = start(client).data["handle"]
    run = TestRun.objects.select_related("instance").get(handle=handle)
    run.instance.instance_id = starter.project_instance(FIRST, "alpha")
    run.instance.save(update_fields=["instance_id"])
    starter.dispose_isolated_instance(root, FIRST, ENV)
    marker = json.loads(disposal._journal_path(FIRST).with_suffix(".completed.json").read_text())
    run.refresh_from_db()
    assert marker["state"] == "disposed"
    assert starter.project_instance(marker["project"], "alpha") == run.instance.instance_id


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_interrupted_disposal_has_no_completion_for_persisted_instance(client, runtime):
    root, _, _, _, state = runtime
    handle = start(client).data["handle"]
    run = TestRun.objects.select_related("instance").get(handle=handle)
    run.instance.instance_id = starter.project_instance(FIRST, "alpha")
    run.instance.save(update_fields=["instance_id"])
    state["interrupt"] = True
    with pytest.raises(starter.IsolationError):
        starter.dispose_isolated_instance(root, FIRST, ENV)
    marker = disposal._journal_path(FIRST).with_suffix(".completed.json")
    assert not marker.exists()
    marker.write_text(json.dumps({"project": SECOND, "state": "disposed"}))
    with pytest.raises(starter.IsolationError):
        starter.dispose_isolated_instance(root, FIRST, ENV)
    run.refresh_from_db()
    assert starter.project_instance(json.loads(marker.read_text())["project"], "alpha") != run.instance.instance_id
