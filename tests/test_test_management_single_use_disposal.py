import json
import uuid

import pytest

from django_core_micha.scripts import isolated_test_start as starter
from django_core_micha.scripts import test_management_disposal as disposal
from tests.test_test_management_disposal import runtime, FIRST, SECOND, ENV


def test_completion_binds_official_project_to_instance(runtime):
    root, _, _, _, _ = runtime
    instance = starter.project_instance(FIRST, "alpha")
    assert FIRST == f"alpha-tm-{instance.hex}"
    starter.dispose_isolated_instance(root, FIRST, ENV)
    journal = disposal._journal_path(FIRST)
    started = json.loads(journal.read_text())
    completed = json.loads(journal.with_suffix(".completed.json").read_text())
    assert started["project"] == FIRST and started["checkout"] == str(root.resolve())
    assert completed == {"project": FIRST, "state": "disposed"}
    assert starter.project_instance(SECOND, "alpha") != instance
    assert not disposal._journal_path(SECOND).with_suffix(".completed.json").exists()


def test_interruption_and_mismatched_marker_are_not_completion(runtime):
    root, _, _, _, state = runtime
    state["interrupt"] = True
    with pytest.raises(starter.IsolationError):
        starter.dispose_isolated_instance(root, FIRST, ENV)
    journal = disposal._journal_path(FIRST)
    completed = journal.with_suffix(".completed.json")
    assert journal.exists() and not completed.exists()
    completed.write_text(json.dumps({"project": SECOND, "state": "disposed"}))
    with pytest.raises(starter.IsolationError):
        starter.dispose_isolated_instance(root, FIRST, ENV)


def test_failed_official_disposal_has_no_completion(runtime, monkeypatch):
    root, _, _, _, _ = runtime
    original = starter._run_private

    def fail_volume_removal(command, **kwargs):
        if command[:3] == ["docker", "volume", "rm"]:
            raise starter.IsolationError("simulated volume removal failure")
        return original(command, **kwargs)

    monkeypatch.setattr(starter, "_run_private", fail_volume_removal)
    with pytest.raises(starter.IsolationError, match="volume removal failure"):
        starter.dispose_isolated_instance(root, FIRST, ENV)
    journal = disposal._journal_path(FIRST)
    assert journal.exists()
    assert not journal.with_suffix(".completed.json").exists()
