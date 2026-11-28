import io
import json
import queue
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection

import pytest

from django_core_micha.test_management import http_relay, local_proxy
from django_core_micha.test_management.relay_pool import RelayPool
from django_core_micha.scripts import isolated_test_start


OK = {"status": 200, "headers": [], "body": ""}
STUB = "import sys,json,time,base64\nfor line in sys.stdin:\n time.sleep(.2); m=json.loads(line); print(json.dumps({'status':200,'headers':[],'body':base64.b64encode(m.get('path','').encode()).decode()}),flush=True)"


def test_pool_limits_concurrency_and_closes_processes(tmp_path):
    pool = RelayPool([sys.executable, "-u", "-c", STUB], tmp_path, None, size=2, timeout=10)
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(pool.request, {}) for _ in range(8)]
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                with pool.condition:
                    count = len(pool.processes)
                if count == 2:
                    break
                time.sleep(.01)
            assert count == 2
            assert all(f.result() == OK for f in futures)
        processes = list(pool.processes)
    finally:
        pool.close()
    assert all(process.poll() is not None for process in processes)


@pytest.mark.parametrize("script", ["pass", "import sys; sys.stdin.readline(); print('bad',flush=True)",
                                    "import sys,time; sys.stdin.readline(); time.sleep(2)"])
def test_failed_process_is_discarded_and_replaced(tmp_path, script):
    pool = RelayPool([sys.executable, "-u", "-c", script], tmp_path, None, size=1, timeout=.3)
    try:
        with pytest.raises(Exception):
            pool.request({})
        assert not pool.processes
        pool.command = [sys.executable, "-u", "-c", STUB]
        pool.timeout = 3
        assert pool.request({}) == OK
    finally:
        pool.close()


def test_persistent_protocol_recovers_from_bad_frames(monkeypatch):
    calls = []
    def relay(message):
        calls.append(message)
        if message != {"valid": True}:
            raise ValueError()
        return OK
    monkeypatch.setattr(http_relay, "relay", relay)
    monkeypatch.setattr(http_relay, "MAX_BYTES", 32)
    monkeypatch.setattr(sys, "argv", ["relay", "--persistent"])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b'{"valid":true}\nnot-json\n' + b'x' * 70 + b'\n{"valid":true}\n')))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    http_relay.main()
    assert [json.loads(line)["status"] for line in out.getvalue().splitlines()] == [200, 502, 502, 200]
    assert len(calls) == 2


def test_protocol_rejects_forbidden_and_oversized_then_continues(monkeypatch):
    monkeypatch.setattr(http_relay, "MAX_BYTES", 100)
    original = http_relay.relay
    class Connection:
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self):
            class Response:
                status = 200
                def read(self, size): return b""
                def getheaders(self): return []
            return Response()
        def close(self): pass
    monkeypatch.setattr(http_relay, "relay", lambda message: original(message, Connection))
    good = {"method": "GET", "path": "/", "headers": [], "body": ""}
    bad = dict(good, path="/admin/")
    large = dict(good, body="eA==" * 101)
    frames = "\n".join(json.dumps(item) for item in (bad, large, good)) + "\n"
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(frames.encode())))
    monkeypatch.setattr(sys, "argv", ["relay", "--persistent"])
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    http_relay.main()
    assert [json.loads(line)["status"] for line in out.getvalue().splitlines()] == [502, 502, 200]


def test_startup_uses_snapshot_before_ready(tmp_path, monkeypatch, capsys):
    snapshot = object()
    checks = []
    monkeypatch.setattr(sys, "argv", ["proxy", "project", str(tmp_path)])
    monkeypatch.setattr(local_proxy, "consumer", lambda cwd: (cwd, "app"))
    monkeypatch.setattr(local_proxy, "project_instance", lambda *a: None)
    monkeypatch.setattr(local_proxy, "validate_compose_file", lambda *a, **k: None)
    monkeypatch.setattr(local_proxy, "_assert_local_docker", lambda cwd, env: env.update(DOCKER_HOST="local"))
    monkeypatch.setattr(local_proxy, "_runtime_snapshot", lambda project: snapshot)
    monkeypatch.setattr(local_proxy, "validate_runtime", lambda *a, **k: checks.append(k["inspect"]))
    monkeypatch.setattr(local_proxy.threading, "Thread", lambda **k: type("Thread", (), {"start": lambda self: None})())
    class Server:
        server_port = 1234
        def __init__(self, *args): pass
        def serve_forever(self, **kwargs): assert checks == [snapshot]
        def server_close(self): pass
    monkeypatch.setattr(local_proxy, "QuietServer", Server)
    local_proxy.main()
    assert capsys.readouterr().out == "READY 1234\n"


@pytest.mark.parametrize("ready", [True, False])
def test_launcher_waits_sixty_seconds_and_handles_missing_ready(tmp_path, monkeypatch, ready):
    class Process:
        stdout = io.StringIO("READY 1234\n")
        terminated = False
        def terminate(self): self.terminated = True
    process = Process()
    class Lines:
        def __init__(self, **kwargs): pass
        def put(self, value): pass
        def get(self, timeout):
            assert timeout == 60
            delay = 20 if ready else float("inf")
            if delay > timeout: raise queue.Empty()
            return "READY 1234\n"
    monkeypatch.setattr(isolated_test_start.subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(isolated_test_start.queue, "Queue", Lines)
    if ready:
        assert isolated_test_start._start_loopback_proxy("p", tmp_path, {}) == (process, "1234")
    else:
        with pytest.raises(isolated_test_start.IsolationError):
            isolated_test_start._start_loopback_proxy("p", tmp_path, {})
        assert process.terminated


def test_burst_is_answered_through_bounded_pool(tmp_path, monkeypatch):
    pool = RelayPool([sys.executable, "-u", "-c", STUB], tmp_path, None, size=6, timeout=20)
    monkeypatch.setattr(local_proxy, "consumer", lambda cwd: (cwd, "app"))
    monkeypatch.setattr(local_proxy, "project_instance", lambda *a: None)
    monkeypatch.setattr(local_proxy, "validate_compose_file", lambda *a, **k: None)
    monkeypatch.setattr(local_proxy, "validate_runtime", lambda *a, **k: None)
    monkeypatch.setattr(local_proxy, "_runtime_snapshot", lambda *a: None)
    monkeypatch.setattr(local_proxy, "compose_env", lambda *a: {})
    monkeypatch.setattr(local_proxy, "RelayPool", lambda *a: pool)
    with local_proxy.QuietServer(("127.0.0.1", 0), local_proxy.handler_for("app", tmp_path)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def request(index):
            connection = HTTPConnection(*server.server_address, timeout=20)
            try:
                connection.request("GET", f"/api/{index}")
                response = connection.getresponse()
                return response.status, response.read().decode()
            finally:
                connection.close()
        try:
            with ThreadPoolExecutor(max_workers=120) as executor:
                assert list(executor.map(request, range(120))) == [(200, f"/api/{i}") for i in range(120)]
        finally:
            server.shutdown()
            thread.join()
    assert not pool.processes


def test_validation_reuse_and_failure_retry(tmp_path, monkeypatch):
    clock = [10]
    checks = []
    requests = []
    class Pool:
        def __init__(self, *args): pass
        def request(self, message, before_send=None):
            before_send()
            requests.append(message)
            return OK
        def close(self): pass
    monkeypatch.setattr(local_proxy.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(local_proxy, "consumer", lambda cwd: (cwd, "app"))
    monkeypatch.setattr(local_proxy, "project_instance", lambda *a: None)
    monkeypatch.setattr(local_proxy, "validate_compose_file", lambda *a, **k: None)
    monkeypatch.setattr(local_proxy, "_runtime_snapshot", lambda *a: None)
    def validate(*args, **kwargs):
        checks.append(clock[0])
        if len(checks) == 2:
            raise ValueError()
    monkeypatch.setattr(local_proxy, "validate_runtime", validate)
    monkeypatch.setattr(local_proxy, "compose_env", lambda *a: {})
    monkeypatch.setattr(local_proxy, "RelayPool", Pool)
    handler_type = local_proxy.handler_for("app", tmp_path)
    handler = handler_type.__new__(handler_type)
    handler.path, handler.command, handler.headers = "/", "GET", {}
    handler.rfile, handler.wfile = io.BytesIO(), io.BytesIO()
    statuses = []
    handler.send_response = handler.send_error = statuses.append
    handler.send_header = lambda *a: None
    handler.end_headers = lambda: None
    def call(_):
        instance = handler_type.__new__(handler_type)
        instance.path, instance.command, instance.headers = "/", "GET", {}
        instance.rfile, instance.wfile = io.BytesIO(), io.BytesIO()
        instance.send_response = instance.send_error = statuses.append
        instance.send_header = lambda *a: None
        instance.end_headers = lambda: None
        instance.handle_app()
    with ThreadPoolExecutor(max_workers=20) as executor:
        list(executor.map(call, range(40)))
    assert len(checks) == 1 and len(requests) == 40
    clock[0] += 2
    handler.handle_app()
    assert statuses[-1] == 502 and len(requests) == 40
    handler.handle_app()
    assert statuses[-1] == 200 and len(checks) == 3 and len(requests) == 41
    handler.path = "/admin/"
    handler.handle_app()
    assert statuses[-1] == 404
    handler_type.close_pool()
    handler.path = "/"
    handler.handle_app()
    assert statuses[-1] == 502 and len(requests) == 41
