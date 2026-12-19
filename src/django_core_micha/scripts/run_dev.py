# webapp-management/src/django_core_micha/scripts/run_dev.py
import argparse
import builtins
import contextlib
import functools
import json
import re
import shlex
import subprocess
import sys
import shutil
import tempfile
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

# Import existing scripts as modules
from django_core_micha.scripts import generate_env
from django_core_micha.scripts.drift_check import collect_drift_warnings

# DCM-DX-5: unbuffered output -- a long `--build`/`--watch` run must not look like a
# stall to an agent following AGENTS.md's ">5 min silence = suspected stall" rule.
print = functools.partial(builtins.print, flush=True)

BACKEND_READINESS_TIMEOUT_SECONDS = 60
BACKEND_READINESS_POLL_INTERVAL_SECONDS = 1.0
FRONTEND_WATCH_HEARTBEAT_SECONDS = 60


# Optional local-dev-only services, gated behind a same-named Compose profile in
# docker-compose.local.yml (never in the base/prod compose file). Celery's need is
# auto-detected from whether the project's compose files define it at all; java has
# no auto-detection (most consumers never need it) and stays an explicit opt-in.
OPTIONAL_LOCAL_SERVICE_PROFILES = {
    "celery": ["celery_worker", "celery_beat"],
    "java": ["java_backend"],
}

_COMPOSE_MISSING_VARIABLE_RE = re.compile(
    r"(?:\bvariables?\s+(?:is|are)\s+not\s+set\b|"
    r"\b(?:required|missing|unset)\s+variables?\b|"
    r"\bvariables?\b[^\n]{0,160}\b(?:missing|not set|not been set|unset|required)\b|"
    r"\b(?:invalid|failed|error)\b[^\n]{0,160}\binterpolat(?:ion|ing)\b|"
    r"(?:^|[\\/])\.env(?:\.[\w-]+)?(?:\s+line\s+\d+|:).*(?:error|invalid|unexpected))",
    re.IGNORECASE,
)
_ENV_DRIFT_WARNING_RE = re.compile(
    r"^\.env (?:is missing key\(s\)|disagrees with project\.yaml)"
)
_COMPOSE_SERVICE_LOG_RE = re.compile(r"^\s*\S+\s+\|\s")


def _is_compose_command(command):
    if not isinstance(command, (list, tuple)) or not command:
        return False
    executable = str(command[0]).replace("\\", "/").rsplit("/", 1)[-1].lower()
    if executable in {"docker-compose", "docker-compose.exe"}:
        return True
    return executable in {"docker", "docker.exe"} and len(command) > 1 and command[1] == "compose"


def _redacted_compose_line(line, warning_number):
    if line.endswith("\r\n"):
        ending = "\r\n"
    elif line.endswith("\n"):
        ending = "\n"
    else:
        ending = ""
    level = "ERROR" if re.search(r"\b(?:error|invalid|required|unexpected)\b", line, re.I) and not re.search(r"\bwarn(?:ing)?\b", line, re.I) else "WARN"
    return f"[{level}] {warning_number} Compose variable diagnostic(s) redacted; see the app's secrets.yaml.{ending}"


def _forward_compose_output(stream, target, counts):
    for line in iter(stream.readline, ""):
        if not _COMPOSE_SERVICE_LOG_RE.match(line) and _COMPOSE_MISSING_VARIABLE_RE.search(line):
            counts["compose"] += 1
            line = _redacted_compose_line(line, counts["compose"])
        target.write(line)
        target.flush()


def _run_compose_command(command, *, cwd=None, check=True):
    """Run Compose while forwarding output and redacting missing-variable diagnostics."""
    # Django's interactive prompts do not end in a newline. They are application
    # output, so keep stdout attached to the terminal while filtering diagnostics.
    interactive_migrations = "exec" in command and "makemigrations" in command
    process = subprocess.Popen(
        command,
        cwd=cwd,
        shell=(sys.platform == "win32"),
        stdout=None if interactive_migrations else subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    counts = {"compose": 0}
    readers = [threading.Thread(target=_forward_compose_output, args=(process.stderr, sys.stderr, counts), daemon=True)]
    if not interactive_migrations:
        readers.append(threading.Thread(target=_forward_compose_output, args=(process.stdout, sys.stdout, counts), daemon=True))
    for reader in readers:
        reader.start()
    try:
        returncode = process.wait()
    except BaseException:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise
    finally:
        for reader in readers:
            reader.join(timeout=5)
    if check and returncode:
        raise subprocess.CalledProcessError(returncode, command)
    return returncode


def emit_drift_warnings(warnings):
    """Keep environment-file drift useful without exposing declared variable names."""
    redacted_count = 0
    for warning in warnings:
        if _ENV_DRIFT_WARNING_RE.match(warning):
            redacted_count += 1
        elif warning.startswith("fix with `generate-env --env "):
            continue
        else:
            print(f"[WARN] {warning}")
    if redacted_count:
        print(
            f"[WARN] {redacted_count} environment-file drift warning(s) redacted; "
            "see the app's secrets.yaml."
        )


class _EnvGenerationOutput:
    """Filter known generator diagnostics without inspecting the environment file."""

    def __init__(self, target):
        self.target = target
        self.pending = ""
        self.redacting_detail = False

    def write(self, text):
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            self._line(line, "\n")
        return len(text)

    def _line(self, line, ending):
        if "Error parsing" in line:
            self.redacting_detail = True
            self.target.write("[WARN] Environment configuration diagnostic redacted; see the app's secrets.yaml." + ending)
            return
        if self.redacting_detail:
            if not re.match(r"^\s*\[(?:INFO|WARN|ERROR)\]", line):
                return
            self.redacting_detail = False
        if (("Skipping " in line and " from " in line) or "Missing value for " in line or
                "SECRETS_CONTEXT" in line or _COMPOSE_MISSING_VARIABLE_RE.search(line)):
            self.target.write("[WARN] Environment variable diagnostic redacted; see the app's secrets.yaml." + ending)
        else:
            self.target.write(line + ending)

    def flush(self):
        self.target.flush()

    def finish(self):
        if self.pending:
            self._line(self.pending, "")
            self.pending = ""
        self.target.flush()


def run_env_generation():
    stdout, stderr = _EnvGenerationOutput(sys.stdout), _EnvGenerationOutput(sys.stderr)
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            generate_env.main()
    except Exception:
        print("[ERROR] Environment generation failed; see the app's configuration.", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        stdout.finish()
        stderr.finish()


RELEASE_REGISTRY_NAMESPACE = "ghcr.io/bigler-webapps"
# `--release` without a value: resolve the newest develop release from the app's release-build runs.
# With `release_contract: v1` images are tagged `release-<run id>-<attempt>-<full commit sha>`;
# there is no bare-SHA tag and no moving `develop` or `latest` tag.
NEWEST_DEVELOP_RELEASE = "<newest-develop>"
DEVELOP_RELEASE_RUN_LIMIT = 10
_REMOTE_SLUG_RE = re.compile(r"[:/]([^/:\s]+)/([^/:\s]+?)(?:\.git)?/?$")
UNKNOWN_TAG_REASON = "unknown tag"


class ReleaseImageError(Exception):
    """Release-image pull or digest resolution failed; nothing is started."""


class UnknownReleaseTagError(ReleaseImageError):
    """The registry has no image under the requested tag."""


def release_image_reference(app_name, tag):
    """GHCR reference of the app's backend image for one explicit tag."""
    return f"{RELEASE_REGISTRY_NAMESPACE}/{app_name}-backend:{tag}"


def origin_repository_slug(cwd=None):
    """`owner/name` of the app directory's `origin` remote (https or ssh form)."""
    unreadable = ReleaseImageError("could not read the origin repository")
    try:
        result = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, cwd=cwd)
    except OSError:
        raise unreadable from None
    match = _REMOTE_SLUG_RE.search(result.stdout.strip()) if result.returncode == 0 else None
    if not match:
        raise unreadable
    return f"{match.group(1)}/{match.group(2)}"


def successful_develop_release_runs(slug):
    """Successful release-build runs on develop, newest first, as dicts with
    databaseId, attempt and headSha."""
    unlisted = ReleaseImageError("could not list the develop release builds (is `gh` installed and logged in?)")
    try:
        listed = subprocess.run(
            ["gh", "run", "list", "-R", slug, "--workflow", "release-build.yml", "--branch", "develop",
             "--event", "push", "--limit", str(DEVELOP_RELEASE_RUN_LIMIT),
             "--json", "databaseId,attempt,headSha,conclusion"],
            capture_output=True, text=True,
        )
        if listed.returncode != 0:
            raise unlisted
        runs = json.loads(listed.stdout)
        return [run for run in runs if run["conclusion"] == "success" and run["databaseId"] and run["headSha"]]
    except (OSError, ValueError, KeyError, TypeError):
        raise unlisted from None


def resolve_and_pull_release(app_name, tag, cwd=None):
    """Pull the release image; returns (reference, digest). An explicit tag is used as is.

    Without a tag, take the newest successful develop release builds (via `gh`) and try
    `release-<run id>-<attempt>-<sha>` per run, attempt downwards. Only an unknown tag moves
    on; any other failure stops."""
    if tag != NEWEST_DEVELOP_RELEASE:
        reference = release_image_reference(app_name, tag)
        print(f"[INFO] Release-image mode: pulling {reference} ...")
        return reference, pull_release_image(reference)
    runs = successful_develop_release_runs(origin_repository_slug(cwd))
    if not runs:
        raise ReleaseImageError("no successful develop release build found")
    for run in runs:
        try:
            attempts = max(int(run.get("attempt") or 1), 1)
        except (TypeError, ValueError):
            attempts = 1
        for attempt in range(attempts, 0, -1):
            candidate = f"release-{run['databaseId']}-{attempt}-{run['headSha']}"
            reference = release_image_reference(app_name, candidate)
            print(f"[INFO] Release-image mode: pulling {reference} ...")
            try:
                digest = pull_release_image(reference)
            except UnknownReleaseTagError:
                continue
            print(f"[INFO] Newest develop release image: run {run['databaseId']} (attempt {attempt}), commit {run['headSha']}.")
            return reference, digest
        print(f"[INFO] No release image for run {run['databaseId']}; trying the next develop release build.")
    raise ReleaseImageError(
        "no release image found for the newest develop release builds (develop release images are kept "
        "7 days; the image may have expired, or this Docker login has no read access to the package)"
    )


def _pull_failure_reason(output):
    text = (output or "").lower()
    if any(m in text for m in ("denied", "unauthorized", "authentication required", "forbidden")):
        return "no access to the registry (check the local Docker login)"
    if any(m in text for m in ("manifest unknown", "not found", "no such manifest")):
        return UNKNOWN_TAG_REASON
    if any(m in text for m in ("no such host", "timeout", "timed out", "connection refused",
                               "network is unreachable", "dial tcp", "temporary failure")):
        return "no network connection to the registry"
    return "the registry pull failed"


def pull_release_image(reference):
    """Pull first, then read the digest actually present locally. Raises ReleaseImageError."""
    try:
        pulled = subprocess.run(["docker", "pull", reference], capture_output=True, text=True)
    except OSError as exc:
        raise ReleaseImageError(f"docker could not be run: {exc.__class__.__name__}") from None
    if pulled.returncode != 0:
        reason = _pull_failure_reason(f"{pulled.stdout}\n{pulled.stderr}")
        if reason == UNKNOWN_TAG_REASON:
            raise UnknownReleaseTagError(reason)
        raise ReleaseImageError(reason)
    try:
        inspected = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", reference],
            capture_output=True, text=True,
        )
    except OSError as exc:
        raise ReleaseImageError(f"docker could not be run: {exc.__class__.__name__}") from None
    digest = inspected.stdout.strip().rpartition("@")[2]
    if inspected.returncode != 0 or not digest.startswith("sha256:"):
        raise ReleaseImageError("the digest of the pulled image could not be resolved")
    return digest


RELEASE_PORTS_OVERRIDE = (
    "services:\n"
    "  backend:\n"
    "    ports:\n"
    '      - "${WEB_PORT:-8000}:8000"\n'
)


def write_release_ports_override(app_name):
    """The base compose file publishes no ports (the mapping lives in the source-mounting local
    file), so release mode adds a ports-only override. Fixed name per app, rewritten every run."""
    path = Path(tempfile.gettempdir()) / f"run-dev-{app_name}-release-ports.yml"
    path.write_text(RELEASE_PORTS_OVERRIDE, encoding="utf-8")
    return str(path)


def release_compose_files_args(app_name, extra_compose_files):
    """Release mode uses the base compose file plus the ports override: no local file, hence no
    source mount. The user's extra files come last."""
    args = ["-f", "docker-compose.yml", "-f", write_release_ports_override(app_name)]
    for compose_file in extra_compose_files:
        args.extend(["-f", compose_file])
    return args


def release_up_command(compose_files_args, up_flags):
    return ["docker-compose"] + compose_files_args + ["up", "--no-build"] + up_flags


def normalize_project_name(name: str) -> str:
    normalized = "".join(char if char.isalnum() or char in {"-", "_"} else "-" for char in name.lower())
    normalized = normalized.strip("-_")
    return normalized or "spool"

def run_command(command, cwd=None, ignore_errors=False, shell=False, capture_output=False):
    """Helper function to execute shell commands."""
    if not capture_output:
        print(f"[INFO] Running: {' '.join(command) if isinstance(command, list) else command}")
    
    try:
        is_windows = sys.platform == "win32"
        use_shell = shell or is_windows
        
        if capture_output:
            return subprocess.Popen(command, cwd=cwd, shell=use_shell, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        
        if not capture_output and _is_compose_command(command):
            _run_compose_command(command, cwd=cwd, check=True)
        else:
            subprocess.run(command, check=True, cwd=cwd, shell=use_shell)
    except subprocess.CalledProcessError as e:
        detail = f"with exit code {e.returncode}" if _is_compose_command(command) else str(e)
        if ignore_errors:
            print(f"[WARN] Command failed (ignored): {detail}")
        else:
            print(f"[ERROR] Command failed: {detail}")
            sys.exit(e.returncode)

def load_compose_service_names(compose_files_args):
    """Best-effort parse of the compose files passed via `-f` flags to discover which
    services they define (merged across base + overlays), so run-dev can auto-detect
    optional local-dev services (e.g. celery) without requiring a manual flag."""
    names = set()
    it = iter(compose_files_args)
    for token in it:
        if token != "-f":
            continue
        try:
            file_path = next(it)
        except StopIteration:
            break
        path = Path(file_path)
        if not path.exists():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (yaml.YAMLError, OSError, UnicodeDecodeError):
            continue
        names.update((data.get("services") or {}).keys())
    return names


def resolve_build_and_uv_flags(build, refresh_deps, refresh):
    """`--build` alone matches staging's default `ARG UV_FLAGS=""` (hits the Dockerfile's
    uv cache mount in full); only `--refresh-deps` sets UV_FLAGS=--refresh and it implies
    --build. The deprecated `--refresh` keeps meaning exactly --build, not a refresh."""
    should_build = bool(build or refresh_deps or refresh)
    uv_flags = "--refresh" if refresh_deps else ""
    return should_build, uv_flags


def compute_active_local_profiles(*, celery_flag, java_flag, local_profiles_eligible, compose_service_names):
    """Decide which OPTIONAL_LOCAL_SERVICE_PROFILES entries are active for this run.

    Celery is auto-detected (active whenever the project's own compose files already
    define a `celery_worker` service, or `--celery` forces it); java has no
    auto-detection and is active only via the explicit `--java` flag. Neither applies
    outside local dev (edge/spool run every optional service unconditionally, with no
    profile gate at all, so this function is never consulted there).
    """
    if not local_profiles_eligible:
        return {"celery": False, "java": False}
    return {
        "celery": bool(celery_flag or "celery_worker" in compose_service_names),
        "java": bool(java_flag),
    }


def compute_expected_compose_project_name(explicit_override, project_name_from_yaml, env_mode, fallback_name):
    """Mirror generate_env.py's own COMPOSE_PROJECT_NAME formula
    (`f"{project_name}_{env_name}"`, written into `.env` and auto-loaded by
    docker-compose) instead of guessing from the directory name -- an explicit
    `--compose-project-name`/`--spool` override always wins; `project.yaml` is read
    directly (never `.env`, which this codebase must not read)."""
    if explicit_override:
        return explicit_override
    if project_name_from_yaml:
        return f"{project_name_from_yaml}_{env_mode}"
    return fallback_name


def load_project_yaml_name(base_dir, config_path="project.yaml"):
    path = base_dir / config_path
    if not path.exists():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, OSError, UnicodeDecodeError):
        return None
    return data.get("project_name")


def should_remove_traefik_container(container_project, own_project_name):
    """A local traefik container is removed only when it belongs to THIS invocation's
    own Compose project -- a foreign one (in practice webapp-management's) is left
    alone. No container at all is handled by the caller before this is even consulted."""
    if not container_project:
        return False
    return container_project == own_project_name


def get_traefik_container_project():
    """Best-effort read of the local traefik container's own Compose project label.
    Returns None when no such container exists (nothing to remove, nothing to keep)."""
    try:
        result = subprocess.run(
            ["docker", "inspect", "-f", '{{ index .Config.Labels "com.docker.compose.project" }}', "traefik"],
            capture_output=True,
            text=True,
            check=True,
            shell=(sys.platform == "win32"),
        )
    except subprocess.CalledProcessError:
        return None
    project = result.stdout.strip()
    return project or None


def parse_compose_port_output(output):
    """Parse `docker-compose ... port backend 8000` output (e.g. '0.0.0.0:32771')."""
    first_line = (output or "").strip().splitlines()[0].strip() if (output or "").strip() else ""
    if ":" not in first_line:
        return None
    port = first_line.rsplit(":", 1)[-1]
    return port if port.isdigit() else None


def resolve_backend_port(compose_files_args):
    """Resolve the backend's published port via Compose itself -- never by reading
    `.env` (AGENTS.md forbids reading it; WEB_PORT lives there)."""
    try:
        result = subprocess.run(
            ["docker-compose"] + compose_files_args + ["port", "backend", "8000"],
            capture_output=True,
            text=True,
            check=True,
            shell=(sys.platform == "win32"),
        )
    except subprocess.CalledProcessError:
        return None
    return parse_compose_port_output(result.stdout)


def check_http_ready(url, timeout_seconds=2):
    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds):
            return True
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def format_ready_line(url):
    return f"READY {url}"


def format_timeout_line(seconds):
    return f"TIMEOUT after {seconds}s"


def wait_for_backend_ready(is_ready, url, timeout_seconds, poll_interval_seconds,
                            sleep_fn=time.sleep, now_fn=time.monotonic):
    """Poll `is_ready()` until it returns True or `timeout_seconds` elapses, using
    injectable clock/sleep so this is testable without real waiting or Docker."""
    deadline = now_fn() + timeout_seconds
    while now_fn() < deadline:
        if is_ready():
            return format_ready_line(url)
        sleep_fn(poll_interval_seconds)
    return format_timeout_line(timeout_seconds)


def announce_backend_readiness(compose_files_args):
    """The `--no-log-stream` readiness gate: gives agent sessions the same
    parse-one-line contract AGENTS.md already relies on for Codex (RESULT: DONE|BLOCKED)."""
    port = resolve_backend_port(compose_files_args)
    if port is None:
        print("[WARN] Could not resolve the backend port via 'docker-compose ... port backend 8000'; skipping readiness wait.")
        return
    url = f"http://localhost:{port}/"
    print(f"[INFO] Waiting for backend to become ready at {url} (timeout {BACKEND_READINESS_TIMEOUT_SECONDS}s)...")
    print(wait_for_backend_ready(
        lambda: check_http_ready(url),
        url,
        BACKEND_READINESS_TIMEOUT_SECONDS,
        BACKEND_READINESS_POLL_INTERVAL_SECONDS,
    ))


def stream_docker_logs(compose_files_args, services):
    """
    Runs in a separate thread to stream docker logs while frontend is running.
    """
    print("[INFO] Starting Docker Log Stream...")
    cmd = ["docker-compose"] + compose_files_args + ["logs", "-f", "--tail=10"] + services
    
    try:
        # Explicitly piping stdout/stderr to the current process's streams
        _run_compose_command(cmd, check=False)
    except Exception:
        print("[WARN] Log stream interrupted.")


def frontend_needs_pnpm_install(node_modules_exists, marker_mtime, source_mtimes):
    """Decide whether `pnpm install` must run: missing node_modules (existing
    behaviour, unbroken), no install-state marker yet, or package.json/pnpm-lock.yaml
    newer than pnpm's own marker (`node_modules/.modules.yaml`)."""
    if not node_modules_exists:
        return True
    if marker_mtime is None:
        return True
    return any(source_mtime > marker_mtime for source_mtime in source_mtimes)


def ensure_frontend_node_modules(frontend_dir):
    node_modules = frontend_dir / "node_modules"
    marker = node_modules / ".modules.yaml"
    source_paths = [frontend_dir / "package.json", frontend_dir / "pnpm-lock.yaml"]

    marker_mtime = marker.stat().st_mtime if marker.exists() else None
    source_mtimes = [path.stat().st_mtime for path in source_paths if path.exists()]

    if not frontend_needs_pnpm_install(node_modules.exists(), marker_mtime, source_mtimes):
        return

    if not node_modules.exists():
        print("[INFO] node_modules not found. Running pnpm install...")
    else:
        print("[INFO] package.json/pnpm-lock.yaml changed since the last install. Running pnpm install...")
    subprocess.run("pnpm install", cwd=str(frontend_dir), shell=True, check=True)


def frontend_cli_executable(name):
    if sys.platform == "win32":
        return f"{name}.cmd"
    return name


def run_host_frontend_process(frontend_dir, compose_files_args, log_services, command, label):
    """Run a host-side frontend process while streaming relevant docker logs."""
    log_thread = threading.Thread(
        target=stream_docker_logs,
        args=(compose_files_args, log_services),
        daemon=True,
    )
    log_thread.start()

    try:
        ensure_frontend_node_modules(frontend_dir)
        print(f"[INFO] Executing '{command}' in {frontend_dir}...")
        subprocess.run(command, cwd=str(frontend_dir), shell=True, check=True)
    except KeyboardInterrupt:
        print(f"\n[INFO] Stopping {label}...")
    except subprocess.CalledProcessError as e:
        print(f"[ERROR] {label} process failed: {e}")


FRONTEND_ACTIVE_BUILD_DIR = "build_current"
FRONTEND_NEXT_BUILD_DIR = "build_next"
FRONTEND_PREV_BUILD_DIR = "build_prev"
FRONTEND_LOCAL_HOST_BUILD_MODE = "local-host-build"
FRONTEND_WATCH_POLL_SECONDS = 1.0
FRONTEND_WATCH_DEBOUNCE_SECONDS = 0.75


def atomic_frontend_build_paths(frontend_dir):
    return {
        "active": frontend_dir / FRONTEND_ACTIVE_BUILD_DIR,
        "next": frontend_dir / FRONTEND_NEXT_BUILD_DIR,
        "previous": frontend_dir / FRONTEND_PREV_BUILD_DIR,
    }


def cleanup_path(path):
    if not path.exists():
        return
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


def sync_priority(entry):
    if entry.is_dir():
        if entry.name == "static":
            return (0, entry.name)
        return (10, entry.name)

    if entry.name in {"index.js", "index.css"}:
        return (90, entry.name)
    if entry.name == "index.html":
        return (100, entry.name)
    return (20, entry.name)


def sync_tree(source, destination):
    destination.mkdir(parents=True, exist_ok=True)

    source_entries = {
        entry.name: entry
        for entry in sorted(source.iterdir(), key=sync_priority)
    }
    destination_entries = {entry.name: entry for entry in destination.iterdir()}

    for name, source_entry in source_entries.items():
        destination_entry = destination / name
        if source_entry.is_dir():
            if destination_entry.exists() and not destination_entry.is_dir():
                destination_entry.unlink()
            sync_tree(source_entry, destination_entry)
        else:
            destination_entry.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_entry, destination_entry)

    for name, destination_entry in destination_entries.items():
        if name in source_entries:
            continue
        cleanup_path(destination_entry)


def run_host_frontend_build_once(frontend_dir):
    ensure_frontend_node_modules(frontend_dir)
    build_paths = atomic_frontend_build_paths(frontend_dir)

    cleanup_path(build_paths["next"])

    print(f"[INFO] Executing atomic frontend build into '{build_paths['next'].name}'...")
    frontend_env = os.environ.copy()
    frontend_env["VITE_LOCAL_HOST_BUILD"] = "1"
    subprocess.run(
        [
            frontend_cli_executable("pnpm"),
            "exec",
            "vite",
            "build",
            "--mode",
            FRONTEND_LOCAL_HOST_BUILD_MODE,
            "--outDir",
            build_paths["next"].name,
        ],
        cwd=str(frontend_dir),
        check=True,
        env=frontend_env,
    )

    next_index = build_paths["next"] / "index.html"
    next_static = build_paths["next"] / "static"
    if not next_index.is_file() or not next_static.is_dir():
        raise RuntimeError("Atomic frontend build did not produce index.html and static/ in build_next.")

    print(f"[INFO] Syncing '{build_paths['next'].name}' into stable '{build_paths['active'].name}'...")
    sync_tree(build_paths["next"], build_paths["active"])
    cleanup_path(build_paths["next"])


def local_compose_uses_host_frontend_build(base_dir):
    compose_path = base_dir / "docker-compose.local.yml"
    if not compose_path.exists():
        return False
    try:
        content = compose_path.read_text(encoding="utf-8")
    except OSError:
        return False
    return "FRONTEND_BUILD_DIR=" in content


def iter_frontend_watch_files(frontend_dir):
    ignored_dirs = {
        "node_modules",
        ".git",
        FRONTEND_ACTIVE_BUILD_DIR,
        FRONTEND_NEXT_BUILD_DIR,
        FRONTEND_PREV_BUILD_DIR,
        "build",
        "dist",
        ".vite",
    }
    for path in frontend_dir.rglob("*"):
        if not path.is_file():
            continue
        if any(part in ignored_dirs for part in path.parts):
            continue
        yield path


def snapshot_frontend_files(frontend_dir):
    snapshot = {}
    for path in iter_frontend_watch_files(frontend_dir):
        try:
            snapshot[str(path)] = path.stat().st_mtime_ns
        except FileNotFoundError:
            continue
    return snapshot


def run_host_frontend_watch_loop(frontend_dir, compose_files_args, log_services):
    log_thread = threading.Thread(
        target=stream_docker_logs,
        args=(compose_files_args, log_services),
        daemon=True,
    )
    log_thread.start()

    previous_snapshot = snapshot_frontend_files(frontend_dir)
    print(f"[INFO] Watching frontend sources in {frontend_dir}...")
    seconds_since_heartbeat = 0.0

    try:
        while True:
            time.sleep(FRONTEND_WATCH_POLL_SECONDS)
            seconds_since_heartbeat += FRONTEND_WATCH_POLL_SECONDS
            current_snapshot = snapshot_frontend_files(frontend_dir)
            if current_snapshot == previous_snapshot:
                if seconds_since_heartbeat >= FRONTEND_WATCH_HEARTBEAT_SECONDS:
                    print(f"[INFO] Still watching {frontend_dir} (no change in the last {FRONTEND_WATCH_HEARTBEAT_SECONDS}s)...")
                    seconds_since_heartbeat = 0.0
                continue
            seconds_since_heartbeat = 0.0
            previous_snapshot = current_snapshot
            time.sleep(FRONTEND_WATCH_DEBOUNCE_SECONDS)
            previous_snapshot = snapshot_frontend_files(frontend_dir)
            print("[INFO] Frontend source change detected. Rebuilding atomically...")
            run_host_frontend_build_once(frontend_dir)
    except KeyboardInterrupt:
        print("\n[INFO] Stopping frontend build loop...")
    except subprocess.CalledProcessError as e:
        print(f"[ERROR] Frontend build loop failed: {e}")
    except RuntimeError as e:
        print(f"[ERROR] Frontend build loop failed: {e}")


def run_backend_maintenance(compose_files_args, args):
    """Run optional Django maintenance commands inside the backend container."""
    if not (args.migrate or args.makemigrations or args.translate):
        return

    base_cmd = ["docker-compose"] + compose_files_args + ["exec", "-T", "backend", "python", "manage.py"]
    maintenance_steps = []

    if args.makemigrations:
        maintenance_steps.append(("[INFO] Running Django makemigrations...", ["makemigrations"]))

    if args.migrate:
        maintenance_steps.append(("[INFO] Running Django migrate...", ["migrate"]))

    if args.translate:
        maintenance_steps.append(("[INFO] Updating translation files (.po)...", ["makemessages", "-a"]))
        maintenance_steps.append(("[INFO] Compiling translation files (.mo)...", ["compilemessages"]))

    for message, command_suffix in maintenance_steps:
        print(message)
        run_command(base_cmd + command_suffix)


def cleanup_optional_local_services(compose_files_args, args, active_profiles):
    """Remove optional local-only services that are not part of THIS run, so a
    service started by an earlier invocation with different flags (e.g. --celery
    or --java on a previous run) doesn't silently keep running."""
    if args.spool or args.edge or not Path("docker-compose.local.yml").exists():
        return

    stale_services = [
        service
        for profile, services in OPTIONAL_LOCAL_SERVICE_PROFILES.items()
        if profile not in active_profiles
        for service in services
    ]
    if not stale_services:
        return

    previous_profiles = os.environ.get("COMPOSE_PROFILES")
    try:
        # Enable every optional profile temporarily so compose can target and remove them.
        os.environ["COMPOSE_PROFILES"] = ",".join(OPTIONAL_LOCAL_SERVICE_PROFILES.keys())
        for service in stale_services:
            print(f"[INFO] Removing stale local {service} container...")
            run_command(
                ["docker-compose"] + compose_files_args + ["rm", "-f", "-s", service],
                ignore_errors=True,
            )
    finally:
        if previous_profiles is None:
            os.environ.pop("COMPOSE_PROFILES", None)
        else:
            os.environ["COMPOSE_PROFILES"] = previous_profiles


def run_release_seed(compose_files_args, seed_command):
    """Run the app's own seed command in the backend; a failure stops, nothing replaces it."""
    if not seed_command:
        print("[INFO] No seed requested (--seed COMMAND); data is whatever the image/database holds.")
        return
    try:
        seed_args = shlex.split(seed_command)
    except ValueError:
        seed_args = []
    if not seed_args:
        print("[ERROR] Seed failed: the --seed command could not be read. No other data was substituted.")
        sys.exit(1)
    print(f"[INFO] Running seed command: manage.py {seed_command}")
    command = ["docker-compose"] + compose_files_args + ["exec", "-T", "backend", "python", "manage.py"] + seed_args
    if _run_compose_command(command, check=False):
        print(f"[ERROR] Seed failed: 'manage.py {seed_command}' exited with an error. "
              "No other data was substituted.")
        sys.exit(1)


def run_release_mode(args, base_dir, env_mode):
    """Start the stack from the pulled release image: no source mount, no build."""
    app_name = normalize_project_name(load_project_yaml_name(base_dir) or base_dir.name)
    try:
        reference, digest = resolve_and_pull_release(app_name, args.release, cwd=str(base_dir))
    except ReleaseImageError as exc:
        print(f"[ERROR] Release image pull failed: {exc}. Nothing was started; "
              "there is no fallback to a source build.")
        sys.exit(1)
    print(f"[INFO] Started mode: release-image | image: {reference} | digest: {digest}")

    image_name, _, image_tag = reference.rpartition(":")
    os.environ["IMAGE_NAME"] = image_name
    os.environ["IMAGE_TAG"] = image_tag
    os.environ["UV_FLAGS"] = ""
    os.environ.pop("COMPOSE_PROFILES", None)

    emit_drift_warnings(collect_drift_warnings(base_dir, env_mode))
    if args.env:
        print(f"[INFO] Generating .env for {env_mode}...")
        sys.argv = ["generate-env", "--env", env_mode]
        run_env_generation()

    for compose_file in args.compose_files:
        if not Path(compose_file).exists():
            print(f"[ERROR] compose file not found: {compose_file}")
            sys.exit(1)
    compose_files_args = release_compose_files_args(app_name, args.compose_files)
    print(f"[INFO] Compose files: {' '.join(compose_files_args)}")

    run_command(release_up_command(compose_files_args, ["-d", "--remove-orphans", "--renew-anon-volumes"]))
    run_backend_maintenance(compose_files_args, args)
    run_release_seed(compose_files_args, args.seed)
    if args.no_log_stream:
        print("[INFO] --no-log-stream active, leaving containers running in detached mode.")
        announce_backend_readiness(compose_files_args)
        return
    print("[INFO] Streaming logs for backend (Ctrl+C to stop)...")
    try:
        _run_compose_command(["docker-compose"] + compose_files_args + ["logs", "-f", "backend"], check=True)
    except KeyboardInterrupt:
        print("\n[INFO] Stopping containers...")
        run_command(["docker-compose"] + compose_files_args + ["stop"])


def main():
    parser = argparse.ArgumentParser(description="Developer Runner for Docker setup")
    parser.add_argument("--edge", action="store_true", help="Set environment to edge")
    parser.add_argument("--env", action="store_true", help="Generate local .env file")
    parser.add_argument("--vite", action="store_true", help="Use Hot-Reloading Mode (Vite on Host)")
    parser.add_argument(
        "--build",
        action="store_true",
        help=(
            "Build Docker images before starting the stack. Uses the Dockerfile's "
            "default uv cache (fast, matches staging); pass --refresh-deps as well "
            "to force a dependency refresh."
        ),
    )
    parser.add_argument(
        "--refresh-deps",
        action="store_true",
        help=(
            "Force a uv dependency refresh during the build (bypasses the uv cache "
            "mount) -- for when a dependency's contents changed without its pin "
            "changing. Implies --build."
        ),
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help=(
            "Run a full 'vite build' host-side after every frontend source change -- "
            "not HMR (use --vite for Hot Module Reloading). Slower per change than "
            "--vite, but serves through the same atomic production-build path as --build."
        ),
    )
    parser.add_argument(
        "--celery",
        action="store_true",
        help=(
            "Force-enable the optional celery_worker/celery_beat in local development. "
            "Usually unnecessary: run-dev auto-enables them when the project's compose "
            "files already define a celery_worker service."
        ),
    )
    parser.add_argument(
        "--java",
        action="store_true",
        help=(
            "Start the optional java_backend in local development. Off by default -- "
            "most projects no longer need it; pass this only when a task genuinely "
            "requires the Java backend (e.g. a legacy-engine run in hram)."
        ),
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--migrate",
        "--m",
        dest="migrate",
        action="store_true",
        help="Run Django migrate after the backend is up",
    )
    parser.add_argument(
        "--makemigrations",
        "--mm",
        dest="makemigrations",
        action="store_true",
        help="Run Django makemigrations after the backend is up",
    )
    parser.add_argument(
        "--translate",
        "--t",
        dest="translate",
        action="store_true",
        help="Run makemessages and compilemessages after the backend is up",
    )
    parser.add_argument(
        "--no-log-stream",
        action="store_true",
        help="Start the configured services and exit without attaching to logs or host frontend processes",
    )
    parser.add_argument(
        "--compose-file",
        dest="compose_files",
        action="append",
        default=[],
        help="Add an extra compose file after the default mode-specific compose files.",
    )
    parser.add_argument(
        "--compose-project-name",
        help="Override COMPOSE_PROJECT_NAME for this run.",
    )
    parser.add_argument(
        "--spool",
        action="store_true",
        help="Run in isolated spool mode with its own compose project name and docker-compose.spool.yml.",
    )
    parser.add_argument(
        "--release",
        nargs="?",
        const=NEWEST_DEVELOP_RELEASE,
        default=None,
        metavar="TAG",
        help=(
            "Start the stack from the app's backend release image "
            f"({RELEASE_REGISTRY_NAMESPACE}/<app>-backend) instead of building from source. "
            "Without TAG: the newest develop release, i.e. the newest of the last "
            f"{DEVELOP_RELEASE_RUN_LIMIT} successful develop release builds (listed with `gh`, tag "
            "release-<run id>-<attempt>-<commit sha>) that still has an image; with TAG: exactly "
            "that full tag (e.g. release-...), no search and no `gh` call. No source "
            "mount, no build. A failed pull stops with a named reason and never falls back to "
            "a source build. Needs an existing local Docker login to GHCR."
        ),
    )
    parser.add_argument(
        "--seed",
        metavar="COMMAND",
        help=(
            "Only with --release: after the stack is up, run 'manage.py COMMAND' in the backend "
            "container (e.g. the app's own seed command). A failing seed stops with an error; "
            "no other data is substituted. Without --seed the data is whatever the "
            "image/database holds."
        ),
    )
    parser.add_argument(
        "--test-management",
        action="store_true",
        help="Bootstrap the opt-in disposable local test-management environment.",
    )
    parser.add_argument(
        "--test-management-resume",
        metavar="INSTANCE",
        help="Explicitly resume a stopped isolated test-management instance.",
    )
    parser.add_argument(
        "--test-management-stop",
        metavar="INSTANCE",
        help="Stop a verified isolated instance without deleting its data.",
    )
    parser.add_argument(
        "--test-management-dispose",
        metavar="INSTANCE",
        help="Permanently dispose of one verified isolated instance and its data.",
    )

    args = parser.parse_args()

    # --- KONFIGURATION (FIX) ---
    # Wir nutzen das aktuelle Arbeitsverzeichnis (wo du den Befehl ausführst),
    # nicht den Speicherort des Skripts.
    BASE_DIR = Path.cwd()
    frontend_dir = BASE_DIR / "frontend"
    
    env_mode = "edge" if args.edge else "local"
    MODE = "VITE" if args.vite else "CLASSIC"
    FORCE_ENV = args.env
    uses_host_frontend_build = frontend_dir.exists() and local_compose_uses_host_frontend_build(BASE_DIR)

    if args.vite and args.watch:
        print("[ERROR] --watch cannot be combined with --vite.")
        sys.exit(1)

    if args.watch and args.no_log_stream:
        print(
            "[INFO] --watch + --no-log-stream: performing one atomic host frontend "
            "build, then leaving containers running in detached mode -- the "
            "continuous watch loop does not start (nothing to watch for once detached)."
        )

    if args.refresh and not args.build:
        print("[WARN] --refresh is deprecated; use --build instead.")

    should_build, uv_flags_value = resolve_build_and_uv_flags(args.build, args.refresh_deps, args.refresh)

    if args.compose_project_name:
        os.environ["COMPOSE_PROJECT_NAME"] = args.compose_project_name

    if args.spool:
        project_name = args.compose_project_name or f"{normalize_project_name(BASE_DIR.name)}_spool"
        os.environ["COMPOSE_PROJECT_NAME"] = project_name
        os.environ["CONTAINER_NAME_PREFIX"] = project_name
        os.environ["TRAEFIK_ENABLE"] = "false"
        os.environ["USE_EXTERNAL_PROXY"] = "false"
        os.environ["BACKUP_ENABLE"] = "false"
        os.environ["DB_VOLUME_NAME"] = f"{project_name}_postgres_data"
        os.environ["MEDIA_VOLUME_NAME"] = f"{project_name}_media_volume"
        os.environ["EXCEL_VOLUME_NAME"] = f"{project_name}_excel_volume"

    if (args.test_management_resume or args.test_management_stop or args.test_management_dispose) and not args.test_management:
        parser.error("Test-management instance operations require --test-management.")
    if sum(bool(value) for value in (args.test_management_resume, args.test_management_stop, args.test_management_dispose)) > 1:
        parser.error("Choose only one test-management instance operation.")
    if args.test_management:
        if (args.edge or args.env or args.vite or args.watch or args.spool or args.compose_files or
                args.compose_project_name or args.celery or args.java or args.migrate or args.makemigrations or args.translate or
                args.refresh or args.refresh_deps or args.release is not None or args.seed):
            parser.error("Test-management startup cannot be combined with other modes or maintenance options.")
        from django_core_micha.scripts.isolated_test_start import IsolationError, dispose_isolated_instance, resume_isolated_instance, start_isolated_instance, stop_isolated_instance
        try:
            if args.test_management_dispose:
                dispose_isolated_instance(BASE_DIR, args.test_management_dispose)
            elif args.test_management_stop:
                stop_isolated_instance(BASE_DIR, args.test_management_stop)
            elif args.test_management_resume:
                resume_isolated_instance(BASE_DIR, args.test_management_resume)
            else:
                start_isolated_instance(BASE_DIR)
        except IsolationError as exc:
            print(f"[ERROR] {exc}")
            raise SystemExit(1) from None
        return

    if args.seed and args.release is None:
        parser.error("--seed is only valid together with --release.")
    if args.release is not None and (args.edge or args.vite or args.watch or args.spool or args.build or
                                     args.refresh_deps or args.refresh or args.translate or args.makemigrations or
                                     args.celery or args.java):
        parser.error("--release cannot be combined with --edge, --vite, --watch, --spool, --build, "
                     "--refresh, --refresh-deps, --translate, --makemigrations, --celery or --java.")
    if args.release is not None:
        run_release_mode(args, BASE_DIR, env_mode)
        return

    os.environ["UV_FLAGS"] = uv_flags_value
    if should_build:
        if uv_flags_value:
            print("[INFO] Docker build ACTIVE: image rebuild will also force-refresh Python dependencies (--refresh-deps).")
        else:
            print("[INFO] Docker build ACTIVE: using the Dockerfile's default uv cache (pass --refresh-deps to force a refresh).")

    # DEBUG OUTPUT: Damit wir sehen, wo er sucht
    print(f"[DEBUG] Searching for frontend in: {frontend_dir}")

    # DX-4: warn (never block) when .env has outlived project.yaml, or the local
    # venv has outlived requirements.txt. Silent on a clean start.
    emit_drift_warnings(collect_drift_warnings(BASE_DIR, env_mode))

    # --- SCHRITT 1: ENV GENERATION ---
    if FORCE_ENV:
        print(f"[INFO] Generating .env for {env_mode}...")
        sys.argv = ["generate-env", "--env", env_mode]
        run_env_generation()

        frontend_env_path = frontend_dir / ".env"
        if frontend_dir.exists():
            shutil.copy(".env", frontend_env_path)
    else:
        print("[INFO] Skipping .env generation (use --env to force; for pushing to GitHub use `sync-secrets --server`)")


    # --- SCHRITT 2: DOCKER FILES ---
    compose_files_args = ["-f", "docker-compose.yml"]
    if args.edge:
        if Path("docker-compose.edge.yml").exists():
            compose_files_args.extend(["-f", "docker-compose.edge.yml"])
    elif MODE == "VITE":
        if Path("docker-compose.local.yml").exists():
            compose_files_args.extend(["-f", "docker-compose.local.yml"])
        else:
            print("[ERROR] --vite requires docker-compose.local.yml!")
            sys.exit(1)
    elif MODE == "CLASSIC":
        # New default: prefer local compose even in CLASSIC mode.
        # This keeps local mount protections (templates/static) consistent.
        if args.spool:
            if Path("docker-compose.spool.yml").exists():
                compose_files_args.extend(["-f", "docker-compose.spool.yml"])
            else:
                print("[ERROR] --spool requires docker-compose.spool.yml!")
                sys.exit(1)
        elif Path("docker-compose.local.yml").exists():
            compose_files_args.extend(["-f", "docker-compose.local.yml"])
        elif Path("docker-compose.override.yml").exists():
            print("[WARN] docker-compose.local.yml not found, falling back to docker-compose.override.yml")
            compose_files_args.extend(["-f", "docker-compose.override.yml"])

    for compose_file in args.compose_files:
        if not Path(compose_file).exists():
            print(f"[ERROR] compose file not found: {compose_file}")
            sys.exit(1)
        compose_files_args.extend(["-f", compose_file])

    print(f"[INFO] Compose files: {' '.join(compose_files_args)}")
    print(f"[INFO] Compose project: {os.environ.get('COMPOSE_PROJECT_NAME', '(default)')}")

    # Optional local-dev services (celery, java): gated behind a Compose profile that
    # only exists in docker-compose.local.yml, so this never applies to edge/spool.
    local_profiles_eligible = not args.edge and not args.spool and Path("docker-compose.local.yml").exists()
    compose_service_names = load_compose_service_names(compose_files_args) if local_profiles_eligible else set()
    profile_state = compute_active_local_profiles(
        celery_flag=args.celery,
        java_flag=args.java,
        local_profiles_eligible=local_profiles_eligible,
        compose_service_names=compose_service_names,
    )
    celery_active = profile_state["celery"]
    java_active = profile_state["java"]

    active_profiles = [profile for profile, active in profile_state.items() if active]

    if active_profiles:
        os.environ["COMPOSE_PROFILES"] = ",".join(active_profiles)
        print(f"[INFO] Local profiles enabled: {', '.join(active_profiles)}")
    else:
        os.environ.pop("COMPOSE_PROFILES", None)

    print(f"==================================================")
    print(
        f"[INFO] RUN-DEV | Mode: {MODE} | Env-Regen: {FORCE_ENV} | "
        f"Celery: {celery_active} | Java: {java_active} | Build: {should_build} | Watch: {args.watch}"
    )
    print(f"==================================================")

    log_services = ["backend"]
    if celery_active:
        log_services.append("celery_worker")

    # --- SCHRITT 3: CLEANUP ---
    if args.spool:
        print("[INFO] Spool mode active, skipping local cleanup steps.")
    else:
        print("[INFO] Stopping containers...")
        own_project_name = compute_expected_compose_project_name(
            os.environ.get("COMPOSE_PROJECT_NAME"),
            load_project_yaml_name(BASE_DIR),
            env_mode,
            normalize_project_name(BASE_DIR.name),
        )
        traefik_project = get_traefik_container_project()
        if traefik_project is None:
            pass  # no local traefik container -- nothing to remove
        elif should_remove_traefik_container(traefik_project, own_project_name):
            print("[INFO] Removing this project's traefik container...")
            run_command(["docker", "rm", "-f", "traefik"], ignore_errors=True)
        else:
            print(f"[INFO] Leaving foreign traefik container (project: {traefik_project}) untouched.")
        cleanup_optional_local_services(compose_files_args, args, active_profiles)


    # --- SCHRITT 4: START ---
    # Always renew anonymous volumes to avoid stale frontend static/templates artifacts.
    up_flags = ["-d", "--remove-orphans", "--renew-anon-volumes"]
    
    if MODE == "CLASSIC":
        if should_build:
            print("[INFO] Starting Classic Docker Build...")
            run_command(["docker-compose"] + compose_files_args + ["build"])
        else:
            print("[INFO] Skipping Docker build (use --build to rebuild images).")
        
        print("[INFO] Starting Containers (Detached)...")
        # 1. Alles im Hintergrund starten (damit Java uns nicht vollquatscht)
        if (should_build or args.watch) and not args.spool and uses_host_frontend_build:
            print("[INFO] Local compose uses host frontend build artifacts. Preparing atomic host frontend build...")
            run_host_frontend_build_once(frontend_dir)
        run_command(["docker-compose"] + compose_files_args + ["up"] + up_flags)
        run_backend_maintenance(compose_files_args, args)

        if args.no_log_stream:
            print("[INFO] --no-log-stream active, leaving containers running in detached mode.")
            announce_backend_readiness(compose_files_args)
            return

        if args.watch:
            if frontend_dir.exists():
                print("[INFO] Starting frontend build loop...")
                try:
                    run_host_frontend_watch_loop(
                        frontend_dir,
                        compose_files_args,
                        log_services,
                    )
                finally:
                    print("\n[INFO] Stopping containers...")
                    run_command(["docker-compose"] + compose_files_args + ["stop"])
            else:
                print(f"[WARN] No frontend directory found at {frontend_dir}!")
                print(f"[INFO] Streaming logs for {' & '.join(log_services)} (Ctrl+C to stop)...")
                try:
                    cmd = ["docker-compose"] + compose_files_args + ["logs", "-f"] + log_services
                    _run_compose_command(cmd, check=True)
                except KeyboardInterrupt:
                    print("\n[INFO] Stopping containers...")
                    run_command(["docker-compose"] + compose_files_args + ["stop"])
            return
        
        print(f"[INFO] Streaming logs for {' & '.join(log_services)} (Ctrl+C to stop)...")
        try:
            # 2. Nur RELEVANTE Logs anzeigen (Main Thread blockiert hier)
            cmd = ["docker-compose"] + compose_files_args + ["logs", "-f"] + log_services
            _run_compose_command(cmd, check=True)
        except KeyboardInterrupt:
            print("\n[INFO] Stopping containers...")
            # 3. Aufräumen: Wenn du CTRL+C drückst, stoppen wir alles (wie beim normalen 'up')
            run_command(["docker-compose"] + compose_files_args + ["stop"])

    elif MODE == "VITE":
        # 1. Backend starten
        if should_build:
            print("[INFO] Starting Docker Build for Vite mode...")
            run_command(["docker-compose"] + compose_files_args + ["build"])
        else:
            print("[INFO] Skipping Docker build for Vite mode (use --build to rebuild images).")
        print("[INFO] Starting Backend Containers...")
        run_command(["docker-compose"] + compose_files_args + ["up"] + up_flags)
        run_backend_maintenance(compose_files_args, args)

        if args.no_log_stream:
            print("[INFO] --no-log-stream active, leaving backend containers running in detached mode.")
            announce_backend_readiness(compose_files_args)
            return
        
        # 2. Frontend
        if frontend_dir.exists():
            print("\n[INFO] Starting Vite...")
            try:
                run_host_frontend_process(
                    frontend_dir,
                    compose_files_args,
                    log_services,
                    "pnpm dev",
                    "Frontend",
                )
            except KeyboardInterrupt:
                print("\n[INFO] Stopping...")
        else:
             print(f"[WARN] No frontend directory found at {frontend_dir}!")
             run_command(["docker-compose"] + compose_files_args + ["logs", "-f"] + log_services)

if __name__ == "__main__":
    main()
