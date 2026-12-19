"""Tests for run-dev's celery auto-detection, the --java opt-in flag, and DCM-DX-5's
UV_FLAGS/pnpm-drift/readiness/traefik-ownership pure functions."""
import io
import json
import subprocess

import pytest
import yaml

from django_core_micha.scripts import run_dev
from django_core_micha.scripts.run_dev import (
    compute_active_local_profiles,
    load_compose_service_names,
    OPTIONAL_LOCAL_SERVICE_PROFILES,
    resolve_build_and_uv_flags,
    frontend_needs_pnpm_install,
    wait_for_backend_ready,
    format_ready_line,
    format_timeout_line,
    parse_compose_port_output,
    should_remove_traefik_container,
    compute_expected_compose_project_name,
    load_project_yaml_name,
)


def _write_compose(path, services):
    path.write_text(yaml.safe_dump({"services": {name: {} for name in services}}), encoding="utf-8")


def test_load_compose_service_names_merges_across_files(tmp_path):
    base = tmp_path / "docker-compose.yml"
    local = tmp_path / "docker-compose.local.yml"
    _write_compose(base, ["backend", "db", "celery_worker", "java_backend"])
    _write_compose(local, ["celery_worker", "java_backend"])  # overlay redeclares, adds nothing new

    names = load_compose_service_names(["-f", str(base), "-f", str(local)])

    assert names == {"backend", "db", "celery_worker", "java_backend"}


def test_load_compose_service_names_ignores_missing_files(tmp_path):
    missing = tmp_path / "does-not-exist.yml"
    names = load_compose_service_names(["-f", str(missing)])
    assert names == set()


def test_celery_auto_detected_from_compose_without_the_flag():
    state = compute_active_local_profiles(
        celery_flag=False,
        java_flag=False,
        local_profiles_eligible=True,
        compose_service_names={"backend", "celery_worker"},
    )
    assert state == {"celery": True, "java": False}


def test_celery_flag_still_forces_it_even_if_not_defined():
    state = compute_active_local_profiles(
        celery_flag=True,
        java_flag=False,
        local_profiles_eligible=True,
        compose_service_names={"backend"},
    )
    assert state["celery"] is True


def test_java_is_opt_in_only_never_auto_detected():
    # A project defining java_backend must NOT auto-enable it -- only --java does.
    state = compute_active_local_profiles(
        celery_flag=False,
        java_flag=False,
        local_profiles_eligible=True,
        compose_service_names={"backend", "java_backend"},
    )
    assert state["java"] is False

    state = compute_active_local_profiles(
        celery_flag=False,
        java_flag=True,
        local_profiles_eligible=True,
        compose_service_names={"backend"},
    )
    assert state["java"] is True


def test_no_local_profiles_outside_edge_or_spool_eligibility():
    # Mirrors edge/spool mode: optional services run unconditionally there, with no
    # profile gate at all, so run-dev must not report either as "active" via profiles.
    state = compute_active_local_profiles(
        celery_flag=True,
        java_flag=True,
        local_profiles_eligible=False,
        compose_service_names={"celery_worker", "java_backend"},
    )
    assert state == {"celery": False, "java": False}


def test_optional_local_service_profiles_covers_celery_and_java():
    assert set(OPTIONAL_LOCAL_SERVICE_PROFILES) == {"celery", "java"}
    assert OPTIONAL_LOCAL_SERVICE_PROFILES["celery"] == ["celery_worker", "celery_beat"]
    assert OPTIONAL_LOCAL_SERVICE_PROFILES["java"] == ["java_backend"]


# --- DCM-DX-5 ---------------------------------------------------------------


def test_build_alone_does_not_refresh_uv_deps():
    should_build, uv_flags = resolve_build_and_uv_flags(build=True, refresh_deps=False, refresh=False)
    assert should_build is True
    assert uv_flags == ""


def test_refresh_deps_forces_refresh_and_implies_build():
    should_build, uv_flags = resolve_build_and_uv_flags(build=False, refresh_deps=True, refresh=False)
    assert should_build is True
    assert uv_flags == "--refresh"


def test_deprecated_refresh_still_means_build_without_refreshing():
    # The deprecated alias must not be silently repurposed to mean --refresh-deps.
    should_build, uv_flags = resolve_build_and_uv_flags(build=False, refresh_deps=False, refresh=True)
    assert should_build is True
    assert uv_flags == ""


def test_pnpm_install_runs_when_node_modules_absent():
    assert frontend_needs_pnpm_install(node_modules_exists=False, marker_mtime=None, source_mtimes=[]) is True


def test_pnpm_install_runs_when_lockfile_newer_than_marker():
    assert frontend_needs_pnpm_install(node_modules_exists=True, marker_mtime=100.0, source_mtimes=[200.0]) is True


def test_pnpm_install_skipped_when_marker_newer_than_lockfile():
    assert frontend_needs_pnpm_install(node_modules_exists=True, marker_mtime=200.0, source_mtimes=[100.0]) is False


def test_readiness_reports_ready_line_on_success():
    result = wait_for_backend_ready(
        is_ready=lambda: True,
        url="http://localhost:8000/",
        timeout_seconds=5,
        poll_interval_seconds=1,
        sleep_fn=lambda _seconds: None,
        now_fn=lambda: 0.0,
    )
    assert result == format_ready_line("http://localhost:8000/")
    assert result == "READY http://localhost:8000/"


def test_readiness_reports_timeout_line_when_exhausted():
    clock = {"t": 0.0}

    def fake_now():
        return clock["t"]

    def fake_sleep(seconds):
        clock["t"] += seconds

    result = wait_for_backend_ready(
        is_ready=lambda: False,
        url="http://localhost:8000/",
        timeout_seconds=5,
        poll_interval_seconds=1,
        sleep_fn=fake_sleep,
        now_fn=fake_now,
    )
    assert result == format_timeout_line(5)
    assert result == "TIMEOUT after 5s"


def test_parse_compose_port_output_extracts_port():
    assert parse_compose_port_output("0.0.0.0:32771\n") == "32771"


def test_parse_compose_port_output_handles_empty_output():
    assert parse_compose_port_output("") is None
    assert parse_compose_port_output("\n") is None


def test_traefik_removed_when_it_belongs_to_own_project():
    assert should_remove_traefik_container("myapp", "myapp") is True


def test_traefik_kept_when_it_belongs_to_a_foreign_project():
    assert should_remove_traefik_container("webapp-management", "myapp") is False


def test_traefik_no_op_when_no_container():
    assert should_remove_traefik_container(None, "myapp") is False


def test_expected_project_name_mirrors_generate_env_formula():
    # generate_env.py writes COMPOSE_PROJECT_NAME=f"{project_name}_{env_name}" into
    # .env (auto-loaded by docker-compose) -- the directory basename is not involved.
    name = compute_expected_compose_project_name(
        explicit_override=None, project_name_from_yaml="hram", env_mode="local", fallback_name="fallback",
    )
    assert name == "hram_local"


def test_expected_project_name_explicit_override_wins():
    name = compute_expected_compose_project_name(
        explicit_override="custom_name", project_name_from_yaml="hram", env_mode="local", fallback_name="fallback",
    )
    assert name == "custom_name"


def test_expected_project_name_falls_back_without_project_yaml():
    name = compute_expected_compose_project_name(
        explicit_override=None, project_name_from_yaml=None, env_mode="local", fallback_name="fallback",
    )
    assert name == "fallback"


def test_load_project_yaml_name_reads_project_name(tmp_path):
    (tmp_path / "project.yaml").write_text("project_name: hram\n", encoding="utf-8")
    assert load_project_yaml_name(tmp_path) == "hram"


def test_load_project_yaml_name_missing_file_returns_none(tmp_path):
    assert load_project_yaml_name(tmp_path) is None


class _FakeComposeProcess:
    def __init__(self, *, stdout="", stderr="", returncode=0):
        self.stdout = io.StringIO(stdout)
        self.stderr = io.StringIO(stderr)
        self.returncode = returncode

    def wait(self):
        return self.returncode


def test_run_command_redacts_compose_variable_warning_and_preserves_normal_error(monkeypatch, capsys):
    process = _FakeComposeProcess(
        stderr=(
            'WARN[0000] The "SYNTHETIC_ENV_NAME" variable is not set. Defaulting to a blank string.\n'
            "normal error line\n"
        ),
        returncode=17,
    )
    monkeypatch.setattr(run_dev.subprocess, "Popen", lambda *args, **kwargs: process)

    with pytest.raises(SystemExit) as exc_info:
        run_dev.run_command(["docker-compose", "up"])

    assert exc_info.value.code == 17
    captured = capsys.readouterr()
    assert "SYNTHETIC_ENV_NAME" not in captured.err
    assert "1 Compose variable diagnostic(s) redacted; see the app's secrets.yaml." in captured.err
    assert "normal error line" in captured.err


def test_stream_docker_logs_redacts_compose_variable_warning(monkeypatch, capsys):
    process = _FakeComposeProcess(
        stdout='The "STREAM_ONLY_ENV" variable is not set. Defaulting to a blank string.\n',
    )
    monkeypatch.setattr(run_dev.subprocess, "Popen", lambda *args, **kwargs: process)

    run_dev.stream_docker_logs([], ["backend"])

    captured = capsys.readouterr()
    assert "STREAM_ONLY_ENV" not in captured.out
    assert "Compose variable diagnostic(s) redacted; see the app's secrets.yaml." in captured.out


def test_interactive_migration_prompt_keeps_stdout_attached(monkeypatch):
    process = _FakeComposeProcess(stderr='The "SYNTHETIC_ENV_NAME" variable is not set.\n')
    options = {}
    def popen(*args, **kwargs):
        options.update(kwargs)
        return process
    monkeypatch.setattr(run_dev.subprocess, "Popen", popen)
    run_dev._run_compose_command(["docker-compose", "exec", "-T", "backend", "python", "manage.py", "makemigrations"])
    assert options["stdout"] is None


@pytest.mark.parametrize("line", [
    "required variable SYNTHETIC_NAME is missing a value: required\n",
    "invalid interpolation format for service: ${SYNTHETIC_NAME:?required}\n",
    "./.env line 3: unexpected character in variable name SYNTHETIC_NAME\n",
])
def test_compose_redacts_other_variable_diagnostics(line):
    output = io.StringIO()
    run_dev._forward_compose_output(io.StringIO(line), output, {"compose": 0})
    assert "SYNTHETIC_NAME" not in output.getvalue()
    assert "secrets.yaml" in output.getvalue()
    if "required variable" in line or "invalid interpolation" in line:
        assert output.getvalue().startswith("[ERROR]")


def test_literal_interpolation_in_an_ordinary_log_is_preserved():
    line = "backend | rendered template contains ${user}\n"
    output = io.StringIO()
    run_dev._forward_compose_output(io.StringIO(line), output, {"compose": 0})
    assert output.getvalue() == line


def test_service_log_that_resembles_compose_diagnostic_is_preserved():
    line = 'backend-1 | required variable describes an application rule\n'
    output = io.StringIO()
    run_dev._forward_compose_output(io.StringIO(line), output, {"compose": 0})
    assert output.getvalue() == line


def test_emit_drift_warnings_replaces_environment_variable_names(capsys):
    run_dev.emit_drift_warnings([
        ".env is missing key(s) project.yaml/secrets.yaml now declare (values not shown): DRIFT_ENV_NAME",
        "fix with `generate-env --env local`",
        "backend/.venv is missing pinned package(s): ordinary-package",
    ])

    output = capsys.readouterr().out
    assert "DRIFT_ENV_NAME" not in output
    assert "1 environment-file drift warning(s) redacted; see the app's secrets.yaml." in output
    assert "ordinary-package" in output


def test_env_generation_redacts_names_without_changing_exit_code(monkeypatch, capsys):
    def fake_generator():
        print("   [WARN] Missing value for SYNTHETIC_SECRET_NAME (using empty value)")
        print("   [INFO] Skipping SYNTHETIC_SECRET_NAME from secrets.yaml (exclude_from_env)")
        print("normal generation message")
        raise SystemExit(17)

    monkeypatch.setattr(run_dev.generate_env, "main", fake_generator)
    with pytest.raises(SystemExit) as exit_info:
        run_dev.run_env_generation()
    assert exit_info.value.code == 17
    output = capsys.readouterr().out
    assert "SYNTHETIC_SECRET_NAME" not in output
    assert "Environment variable diagnostic redacted" in output
    assert "normal generation message" in output


@pytest.mark.parametrize("resume", [None, "innoservice-tm-" + "a" * 32])
def test_test_management_uses_isolated_launcher_before_ordinary_setup(monkeypatch, tmp_path, resume):
    from django_core_micha.scripts import isolated_test_start
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", "--test-management"] + (["--test-management-resume", resume] if resume else []))
    monkeypatch.setattr(isolated_test_start, "start_isolated_instance", lambda cwd: calls.append(("start", cwd)))
    monkeypatch.setattr(isolated_test_start, "resume_isolated_instance", lambda cwd, project: calls.append(("resume", cwd, project)))
    monkeypatch.setattr(run_dev, "collect_drift_warnings", lambda *args: pytest.fail("ordinary environment setup was reached"))
    run_dev.main()
    assert calls == ([("resume", tmp_path, resume)] if resume else [("start", tmp_path)])


def test_test_management_stop_uses_isolated_launcher(monkeypatch, tmp_path):
    from django_core_micha.scripts import isolated_test_start
    calls = []
    project = "innoservice-tm-" + "a" * 32
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", "--test-management", "--test-management-stop", project])
    monkeypatch.setattr(isolated_test_start, "stop_isolated_instance", lambda cwd, name: calls.append((cwd, name)))
    monkeypatch.setattr(run_dev, "collect_drift_warnings", lambda *args: pytest.fail("ordinary environment setup was reached"))
    run_dev.main()
    assert calls == [(tmp_path, project)]


def test_test_management_dispose_uses_isolated_launcher(monkeypatch, tmp_path):
    from django_core_micha.scripts import isolated_test_start
    calls = []
    project = "innoservice-tm-" + "a" * 32
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", "--test-management", "--test-management-dispose", project])
    monkeypatch.setattr(isolated_test_start, "dispose_isolated_instance", lambda cwd, name: calls.append((cwd, name)))
    monkeypatch.setattr(run_dev, "collect_drift_warnings", lambda *args: pytest.fail("ordinary environment setup was reached"))
    run_dev.main()
    assert calls == [(tmp_path, project)]


@pytest.mark.parametrize("flags", [
    ["--test-management-resume", "innoservice-tm-" + "a" * 32],
    ["--test-management-stop", "innoservice-tm-" + "a" * 32],
    ["--test-management-dispose", "innoservice-tm-" + "a" * 32],
    ["--test-management", "--test-management-dispose", "innoservice-tm-" + "a" * 32,
     "--test-management-resume", "innoservice-tm-" + "a" * 32],
    ["--test-management", "--test-management-resume", "innoservice-tm-" + "a" * 32,
     "--test-management-stop", "innoservice-tm-" + "a" * 32],
    ["--test-management", "--migrate"],
    ["--test-management", "--release"],
    ["--test-management", "--seed", "seed_e2e"],
])
def test_test_management_rejects_incompatible_cli_modes(monkeypatch, tmp_path, flags):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", *flags])
    with pytest.raises(SystemExit) as result:
        run_dev.main()
    assert result.value.code == 2


# --- --release: local stack from the backend release image (DCM-DX-32-T1) ---

_DIGEST = "sha256:" + "a" * 64


def _completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


def _start(monkeypatch, tmp_path, flags, docker):
    """Run main() in a temp app dir; record docker calls and compose commands."""
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.local.yml").write_text("services: {}\n", encoding="utf-8")
    monkeypatch.setattr(run_dev.os, "environ", dict(run_dev.os.environ))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "systmp").mkdir(exist_ok=True)
    monkeypatch.setattr(run_dev.tempfile, "gettempdir", lambda: str(tmp_path / "systmp"))
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", *flags])
    monkeypatch.setattr(run_dev, "collect_drift_warnings", lambda *a: [])
    monkeypatch.setattr(run_dev, "get_traefik_container_project", lambda: None)
    monkeypatch.setattr(run_dev, "cleanup_optional_local_services", lambda *a: None)
    monkeypatch.setattr(run_dev, "announce_backend_readiness", lambda *a: None)
    docker_calls, commands = [], []
    monkeypatch.setattr(run_dev.subprocess, "run", lambda cmd, **kw: (docker_calls.append(cmd), docker(cmd))[1])
    monkeypatch.setattr(run_dev, "run_command", lambda cmd, **kw: commands.append(cmd))
    monkeypatch.setattr(run_dev, "_run_compose_command", lambda cmd, **kw: commands.append(cmd))
    run_dev.main()
    return docker_calls, commands


def _docker_ok(cmd):
    return _completed(stdout=f"ghcr.io/x@{_DIGEST}\n") if cmd[1] == "image" else _completed()


def _ports_file(tmp_path):
    app = run_dev.normalize_project_name(tmp_path.name)
    return str(tmp_path / "systmp" / f"run-dev-{app}-release-ports.yml")


def test_release_publishes_only_the_backend_port_through_a_generated_override(monkeypatch, tmp_path):
    extra = tmp_path / "extra.yml"
    extra.write_text("services: {}\n", encoding="utf-8")
    _, commands = _start(
        monkeypatch, tmp_path, ["--release", "v1", "--compose-file", "extra.yml", "--no-log-stream"], _docker_ok,
    )
    files = ["-f", "docker-compose.yml", "-f", _ports_file(tmp_path), "-f", "extra.yml"]
    assert commands[0][:7] == ["docker-compose", *files]
    assert all(cmd[:7] == ["docker-compose", *files] for cmd in commands)
    content = (tmp_path / "systmp" / f"run-dev-{run_dev.normalize_project_name(tmp_path.name)}-release-ports.yml").read_text(
        encoding="utf-8")
    parsed = yaml.safe_load(content)
    assert parsed == {"services": {"backend": {"ports": ["${WEB_PORT:-8000}:8000"]}}}
    assert "volumes" not in content and "build" not in content


def test_release_starts_the_pulled_image_without_build_or_source_mount(monkeypatch, tmp_path, capsys):
    docker_calls, commands = _start(monkeypatch, tmp_path, ["--release", "v1.2.3", "--no-log-stream"], _docker_ok)

    reference = f"ghcr.io/bigler-webapps/{run_dev.normalize_project_name(tmp_path.name)}-backend:v1.2.3"
    assert docker_calls[0] == ["docker", "pull", reference]
    up = commands[0]
    assert up[:5] == ["docker-compose", "-f", "docker-compose.yml", "-f", _ports_file(tmp_path)]
    assert up[5] == "up" and "--no-build" in up
    assert "docker-compose.local.yml" not in " ".join(up)
    assert not any("build" in cmd[1:] for cmd in commands)
    assert run_dev.os.environ["IMAGE_TAG"] == "v1.2.3"
    assert reference.startswith(run_dev.os.environ["IMAGE_NAME"] + ":")
    out = capsys.readouterr().out
    assert reference in out and out.count(_DIGEST) == 1 and "release-image" in out


def _run(run_id, attempt=1, conclusion="success"):
    return {"databaseId": run_id, "attempt": attempt, "headSha": f"{run_id:040x}", "conclusion": conclusion}


def _tag(run, attempt=None):
    return f"release-{run['databaseId']}-{attempt or run['attempt']}-{run['headSha']}"


def _gh_docker(runs, pull_failures=None, remote="https://github.com/acme/shop.git\n", remote_ok=True, gh_ok=True):
    """git/gh/docker fake: `pull_failures` maps a tag to the stderr its pull fails with."""
    pull_failures = pull_failures or {}

    def docker(cmd):
        if cmd[0] == "git":
            return _completed(0 if remote_ok else 1, stdout=remote)
        if cmd[0] == "gh":
            if not gh_ok:
                raise FileNotFoundError("gh")
            return _completed(stdout=json.dumps(runs))
        if cmd[1] == "pull":
            stderr = pull_failures.get(cmd[2].rpartition(":")[2])
            return _completed(1, stderr=stderr) if stderr else _completed()
        return _completed(stdout=f"ghcr.io/x@{_DIGEST}\n")
    return docker


def _pulled_tags(docker_calls):
    return [cmd[2].rpartition(":")[2] for cmd in docker_calls if cmd[:2] == ["docker", "pull"]]


def _gh_calls(docker_calls):
    return [cmd for cmd in docker_calls if cmd[0] == "gh"]


def test_release_without_tag_uses_the_newest_successful_run(monkeypatch, tmp_path, capsys):
    runs = [_run(30), _run(20)]
    docker_calls, commands = _start(monkeypatch, tmp_path, ["--release", "--no-log-stream"], _gh_docker(runs))
    assert ["git", "remote", "get-url", "origin"] in docker_calls
    assert _gh_calls(docker_calls) == [[
        "gh", "run", "list", "-R", "acme/shop", "--workflow", "release-build.yml", "--branch", "develop",
        "--event", "push", "--limit", "10", "--json", "databaseId,attempt,headSha,conclusion",
    ]]
    assert _pulled_tags(docker_calls) == [_tag(runs[0])]
    assert run_dev.os.environ["IMAGE_TAG"] == _tag(runs[0])
    out = capsys.readouterr().out
    assert "run 30" in out and runs[0]["headSha"] in out
    assert "up" in commands[0] and "--no-build" in commands[0]


def test_release_without_tag_skips_runs_that_did_not_succeed(monkeypatch, tmp_path):
    runs = [_run(30, conclusion="failure"), _run(25, conclusion="cancelled"), _run(20)]
    docker_calls, _ = _start(monkeypatch, tmp_path, ["--release", "--no-log-stream"], _gh_docker(runs))
    assert _pulled_tags(docker_calls) == [_tag(runs[2])]


def test_release_without_tag_moves_on_when_the_newest_image_expired(monkeypatch, tmp_path):
    runs = [_run(30), _run(20)]
    docker_calls, _ = _start(
        monkeypatch, tmp_path, ["--release", "--no-log-stream"],
        _gh_docker(runs, {_tag(runs[0]): "manifest unknown"}),
    )
    assert _pulled_tags(docker_calls) == [_tag(runs[0]), _tag(runs[1])]
    assert run_dev.os.environ["IMAGE_TAG"] == _tag(runs[1])


def test_release_without_tag_falls_back_to_a_lower_attempt(monkeypatch, tmp_path):
    runs = [_run(30, attempt=2)]
    docker_calls, _ = _start(
        monkeypatch, tmp_path, ["--release", "--no-log-stream"],
        _gh_docker(runs, {_tag(runs[0], 2): "Error: not found"}),
    )
    assert _pulled_tags(docker_calls) == [_tag(runs[0], 2), _tag(runs[0], 1)]
    assert run_dev.os.environ["IMAGE_TAG"] == _tag(runs[0], 1)


def test_release_without_tag_stops_at_once_on_an_access_error(monkeypatch, tmp_path, capsys):
    runs = [_run(30), _run(20)]
    docker_calls = []
    failures = {_tag(runs[0]): "pull access denied, may require authorization"}
    with pytest.raises(SystemExit) as result:
        _start(monkeypatch, tmp_path, ["--release", "--no-log-stream"], _record(docker_calls, _gh_docker(runs, failures)))
    assert result.value.code == 1
    assert _pulled_tags(docker_calls) == [_tag(runs[0])]
    assert "no access" in capsys.readouterr().out


def test_release_without_tag_fails_when_nothing_is_pullable(monkeypatch, tmp_path, capsys):
    runs = [_run(30), _run(20)]
    failures = {_tag(run): "manifest unknown" for run in runs}
    with pytest.raises(SystemExit) as result:
        _start(monkeypatch, tmp_path, ["--release"], _gh_docker(runs, failures))
    assert result.value.code == 1
    out = capsys.readouterr().out
    assert "no release image found for the newest develop release builds" in out
    assert "kept 7 days" in out and "read access" in out


def test_release_without_tag_fails_without_a_successful_run(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as result:
        _start(monkeypatch, tmp_path, ["--release"], _gh_docker([_run(30, conclusion="failure")]))
    assert result.value.code == 1
    assert "no successful develop release build found" in capsys.readouterr().out


def test_release_without_tag_names_a_gh_failure(monkeypatch, tmp_path, capsys):
    missing = _gh_docker([], gh_ok=False)
    inner = _gh_docker([])
    not_logged_in = lambda cmd: _completed(1) if cmd[0] == "gh" else inner(cmd)
    for docker in (missing, not_logged_in):
        with pytest.raises(SystemExit) as result:
            _start(monkeypatch, tmp_path, ["--release"], docker)
        assert result.value.code == 1
        assert "could not list the develop release builds (is `gh` installed and logged in?)" in capsys.readouterr().out


def test_release_without_tag_names_an_unreadable_origin(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as result:
        _start(monkeypatch, tmp_path, ["--release"], _gh_docker([], remote_ok=False))
    assert result.value.code == 1
    assert "could not read the origin repository" in capsys.readouterr().out


@pytest.mark.parametrize("remote", [
    "https://github.com/acme/shop.git",
    "https://github.com/acme/shop",
    "git@github.com:acme/shop.git",
    "ssh://git@github.com/acme/shop.git",
])
def test_origin_remote_forms_parse_to_owner_and_name(monkeypatch, remote):
    monkeypatch.setattr(run_dev.subprocess, "run", lambda cmd, **kw: _completed(stdout=remote + "\n"))
    assert run_dev.origin_repository_slug() == "acme/shop"


def test_release_with_explicit_tag_makes_no_search(monkeypatch, tmp_path):
    docker_calls = []
    tag = "release-7-1-" + "b" * 40
    _start(monkeypatch, tmp_path, ["--release", tag, "--no-log-stream"], _record(docker_calls, _gh_docker([])))
    assert _pulled_tags(docker_calls) == [tag]
    assert not any(cmd[0] in ("git", "gh") for cmd in docker_calls)


def _record(calls, docker):
    """Keep the calls visible to the test even when main() exits before _start returns."""
    def wrapped(cmd):
        calls.append(cmd)
        return docker(cmd)
    return wrapped


def test_seed_runs_after_the_stack_is_up(monkeypatch, tmp_path, capsys):
    _, commands = _start(monkeypatch, tmp_path, ["--release", "v1", "--seed", "seed_e2e", "--no-log-stream"], _docker_ok)
    assert commands[0][5] == "up"
    assert commands[-1] == [
        "docker-compose", "-f", "docker-compose.yml", "-f", _ports_file(tmp_path), "exec", "-T", "backend", "python", "manage.py", "seed_e2e",
    ]
    assert "No seed requested" not in capsys.readouterr().out


def test_release_without_seed_says_no_seed_was_requested(monkeypatch, tmp_path, capsys):
    _, commands = _start(monkeypatch, tmp_path, ["--release", "v1", "--no-log-stream"], _docker_ok)
    assert not any("manage.py" in cmd for cmd in commands)
    assert capsys.readouterr().out.count("No seed requested") == 1


def test_failed_seed_names_the_error_and_exits_1(monkeypatch, tmp_path, capsys):
    def compose(cmd, **kw):
        return 3 if "manage.py" in cmd else None

    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    monkeypatch.setattr(run_dev.os, "environ", dict(run_dev.os.environ))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", "--release", "v1", "--seed", "seed_e2e", "--no-log-stream"])
    monkeypatch.setattr(run_dev, "collect_drift_warnings", lambda *a: [])
    monkeypatch.setattr(run_dev.subprocess, "run", lambda cmd, **kw: _docker_ok(cmd))
    monkeypatch.setattr(run_dev, "run_command", lambda cmd, **kw: None)
    monkeypatch.setattr(run_dev, "_run_compose_command", compose)
    monkeypatch.setattr(run_dev, "announce_backend_readiness", lambda *a: pytest.fail("ran after a failed seed"))
    with pytest.raises(SystemExit) as result:
        run_dev.main()
    assert result.value.code == 1
    assert "Seed failed" in capsys.readouterr().out


def test_seed_without_release_is_a_usage_error(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", "--seed", "seed_e2e"])
    with pytest.raises(SystemExit) as result:
        run_dev.main()
    assert result.value.code == 2


@pytest.mark.parametrize("stderr, reason", [
    ("pull access denied, repository does not exist or may require authorization", "no access"),
    ("manifest unknown", "unknown tag"),
    ("dial tcp: lookup ghcr.io: no such host", "no network"),
])
def test_failed_pull_starts_nothing_and_names_the_reason(monkeypatch, tmp_path, capsys, stderr, reason):
    commands = []
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", "--release", "v1"])
    monkeypatch.setattr(run_dev.subprocess, "run", lambda cmd, **kw: _completed(1, stderr=stderr))
    monkeypatch.setattr(run_dev, "run_command", lambda cmd, **kw: commands.append(cmd))
    monkeypatch.setattr(run_dev, "_run_compose_command", lambda cmd, **kw: commands.append(cmd))
    with pytest.raises(SystemExit) as result:
        run_dev.main()
    assert result.value.code == 1
    assert commands == []
    out = capsys.readouterr().out
    assert reason in out and "no fallback to a source build" in out


@pytest.mark.parametrize("flag", [
    "--edge", "--vite", "--watch", "--spool", "--build", "--refresh", "--refresh-deps",
    "--translate", "--makemigrations", "--celery", "--java",
])
def test_release_rejects_incompatible_flags_and_starts_nothing(monkeypatch, tmp_path, flag):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_dev.sys, "argv", ["run-dev", "--release", "v1", flag])
    monkeypatch.setattr(run_dev.subprocess, "run", lambda cmd, **kw: pytest.fail("nothing may run"))
    monkeypatch.setattr(run_dev, "run_command", lambda cmd, **kw: pytest.fail("nothing may start"))
    monkeypatch.setattr(run_dev, "_run_compose_command", lambda cmd, **kw: pytest.fail("nothing may start"))
    with pytest.raises(SystemExit) as result:
        run_dev.main()
    assert result.value.code == 2


def test_multi_argument_seed_is_split_into_tokens(monkeypatch, tmp_path):
    _, commands = _start(monkeypatch, tmp_path,
                         ["--release", "v1", "--seed", "seed_e2e --flag x", "--no-log-stream"], _docker_ok)
    assert commands[-1][-4:] == ["manage.py", "seed_e2e", "--flag", "x"]


def test_seed_with_unbalanced_quote_names_the_error_and_exits_1(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as result:
        _start(monkeypatch, tmp_path, ["--release", "v1", "--seed", "seed_e2e 'unbalanced", "--no-log-stream"],
               _docker_ok)
    assert result.value.code == 1
    assert "Seed failed: the --seed command could not be read" in capsys.readouterr().out


@pytest.mark.parametrize("inspect_result", [_completed(1, stderr="boom"), _completed(stdout="not-a-digest\n")])
def test_unresolvable_digest_starts_nothing(monkeypatch, tmp_path, capsys, inspect_result):
    def docker(cmd):
        return inspect_result if cmd[1] == "image" else _completed()

    with pytest.raises(SystemExit) as result:
        _start(monkeypatch, tmp_path, ["--release", "v1", "--no-log-stream"], docker)
    assert result.value.code == 1
    assert "the digest of the pulled image could not be resolved" in capsys.readouterr().out


def test_unrecognized_pull_error_reports_a_generic_registry_failure(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as result:
        _start(monkeypatch, tmp_path, ["--release", "v1"], lambda cmd: _completed(1, stderr="something odd"))
    assert result.value.code == 1
    assert "the registry pull failed" in capsys.readouterr().out


def test_source_mode_invocation_is_unchanged(monkeypatch, tmp_path):
    def no_docker(cmd):
        pytest.fail("source mode must not pull")

    _, commands = _start(monkeypatch, tmp_path, ["--no-log-stream"], no_docker)
    assert commands[0] == [
        "docker-compose", "-f", "docker-compose.yml", "-f", "docker-compose.local.yml",
        "up", "-d", "--remove-orphans", "--renew-anon-volumes",
    ]
