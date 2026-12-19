import os
import stat
import sys

import pytest

from django_core_micha.scripts import generate_env as ge


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_env_file_is_created_with_mode_0600(tmp_path):
    target = tmp_path / "out.env"

    ge.write_env_file(str(target), ["A=1"])

    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_replaced_world_readable_file_ends_up_0600(tmp_path):
    target = tmp_path / "out.env"
    target.write_text("OLD=1\n", encoding="utf-8")
    os.chmod(target, 0o644)

    ge.write_env_file(str(target), ["A=1"])

    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


def test_content_is_written_and_existing_file_is_replaced(tmp_path, capsys):
    target = tmp_path / "out.env"
    target.write_text("OLD=1\n", encoding="utf-8")

    ge.write_env_file(str(target), ["A=1", "B=two"])

    assert target.read_text(encoding="utf-8").splitlines() == ["A=1", "B=two"]
    assert f"Successfully wrote {target}" in capsys.readouterr().out
    assert [p.name for p in tmp_path.iterdir()] == ["out.env"]


def test_temp_file_is_created_exclusively_with_mode_0600_next_to_the_target(tmp_path, monkeypatch):
    target = tmp_path / "out.env"
    real_open = os.open
    calls = []

    def spy_open(path, flags, mode=0o777, *args, **kwargs):
        calls.append((str(path), flags, mode))
        return real_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(ge.os, "open", spy_open)

    ge.write_env_file(str(target), ["A=1"])

    assert len(calls) == 1
    temp_path, flags, mode = calls[0]
    assert temp_path != str(target)
    assert os.path.dirname(temp_path) == str(tmp_path)
    assert flags & (os.O_CREAT | os.O_EXCL) == os.O_CREAT | os.O_EXCL
    assert mode == 0o600


def test_temp_file_is_swapped_in_with_os_replace(tmp_path, monkeypatch):
    target = tmp_path / "out.env"
    real_open = os.open
    real_replace = os.replace
    opened = []
    replaced = []

    def spy_open(path, *args, **kwargs):
        opened.append(str(path))
        return real_open(path, *args, **kwargs)

    def spy_replace(src, dst):
        replaced.append((str(src), str(dst)))
        return real_replace(src, dst)

    monkeypatch.setattr(ge.os, "open", spy_open)
    monkeypatch.setattr(ge.os, "replace", spy_replace)

    ge.write_env_file(str(target), ["A=1"])

    assert replaced == [(opened[0], str(target))]


def test_write_failure_exits_and_leaves_no_temp_file(tmp_path, capsys):
    target = tmp_path / "out.env"
    target.mkdir()  # os.replace onto a directory fails

    with pytest.raises(SystemExit) as excinfo:
        ge.write_env_file(str(target), ["A=1"])

    assert excinfo.value.code == 1
    assert "Error writing file" in capsys.readouterr().out
    assert [p.name for p in tmp_path.iterdir()] == ["out.env"]
