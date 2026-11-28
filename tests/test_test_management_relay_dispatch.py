import base64
import io
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from django_core_micha.test_management import http_relay, local_proxy, relay_response
from django_core_micha.test_management.relay_pool import RelayPool


STUB = "import sys,json,base64,time\nfor line in sys.stdin:\n m=json.loads(line); time.sleep(.03); print(json.dumps({'status':200,'headers':[],'body':base64.b64encode(m['path'].encode()).decode()}),flush=True)"


def setup_handler(monkeypatch, tmp_path, pool, validate=lambda *a, **k: None):
    monkeypatch.setattr(local_proxy, 'consumer', lambda cwd: (cwd, 'app'))
    monkeypatch.setattr(local_proxy, 'project_instance', lambda *a: None)
    monkeypatch.setattr(local_proxy, 'validate_compose_file', lambda *a, **k: None)
    monkeypatch.setattr(local_proxy, '_runtime_snapshot', lambda *a: None)
    monkeypatch.setattr(local_proxy, 'validate_runtime', validate)
    monkeypatch.setattr(local_proxy, 'compose_env', lambda *a: {})
    monkeypatch.setattr(local_proxy, 'RelayPool', lambda *a: pool)
    return local_proxy.handler_for('app', tmp_path)


def invoke(handler_type, path='/api/test'):
    handler = handler_type.__new__(handler_type)
    handler.path, handler.command, handler.headers = path, 'GET', {}
    handler.rfile, handler.wfile = io.BytesIO(), io.BytesIO()
    status = []
    handler.send_response = handler.send_error = status.append
    handler.send_header = lambda *a: None
    handler.end_headers = lambda: None
    handler.handle_app()
    return status[0], handler.wfile.getvalue()


def test_handler_builds_persistent_relay_command(tmp_path, monkeypatch):
    built = []

    class Pool:
        def __init__(self, command, cwd, env):
            built.append((command, cwd, env))

        def request(self, message, before_send=None):
            before_send()
            return {'status': 200, 'headers': [], 'body': ''}

    setup_handler(monkeypatch, tmp_path, None)
    monkeypatch.setattr(local_proxy, 'RelayPool', Pool)
    handler_type = local_proxy.handler_for('app', tmp_path)
    assert invoke(handler_type)[0] == 200
    assert invoke(handler_type)[0] == 200
    assert len(built) == 1
    command = built[0][0]
    assert command[:3] == ['docker', 'compose', '-p'] and command[3] == 'app'
    assert command[-3:-1] == ['python', '-c'] and command[-1] == http_relay.persistent_command()
    assert 'exec' in command and '-T' in command and 'backend' in command


def test_shipped_loop_runs_on_container_with_old_relay_module(tmp_path):
    """The container pins an older dcm: only relay() and MAX_BYTES exist there."""
    import subprocess
    package = tmp_path / 'django_core_micha' / 'test_management'
    package.mkdir(parents=True)
    (tmp_path / 'django_core_micha' / '__init__.py').write_text('')
    (package / '__init__.py').write_text('')
    (package / 'http_relay.py').write_text(
        "MAX_BYTES = 64\n"
        "def relay(message):\n"
        "    if message.get('bad'): raise ValueError()\n"
        "    return {'status': 200, 'headers': [], 'body': message['path']}\n")
    frames = b'{"path":"a"}\n{"bad":1}\n' + b'x' * 300 + b'\n{"path":"b"}\n'
    result = subprocess.run([sys.executable, '-c', http_relay.persistent_command()], input=frames,
                            capture_output=True, timeout=20, cwd=tmp_path, env={'PYTHONPATH': str(tmp_path)})
    statuses = [json.loads(line)['status'] for line in result.stdout.decode().splitlines()]
    assert statuses == [200, 502, 502, 200]


@pytest.mark.parametrize('script', ['pass', "import sys; sys.stdin.readline(); print('bad',flush=True)", 'import sys,time; sys.stdin.readline(); time.sleep(2)'])
def test_handler_failure_replaces_process(tmp_path, monkeypatch, script):
    pool = RelayPool([sys.executable, '-u', '-c', script], tmp_path, None, size=1, timeout=.4)
    handler = setup_handler(monkeypatch, tmp_path, pool)
    try:
        assert invoke(handler)[0] == 502
        pool.command = [sys.executable, '-u', '-c', STUB]
        pool.timeout = 3
        assert invoke(handler) == (200, b'/api/test')
    finally:
        pool.close()


def test_idle_exited_process_is_replaced(tmp_path):
    pool = RelayPool([sys.executable, '-u', '-c', STUB], tmp_path, None, size=1, timeout=3)
    try:
        pool.request({'path': '/first'})
        old = pool.idle[0]
        old.kill()
        old.wait()
        response = pool.request({'path': '/second'})
        assert base64.b64decode(response['body']) == b'/second'
        assert old not in pool.processes
    finally:
        pool.close()


def test_waiter_validates_after_acquisition(tmp_path, monkeypatch):
    pool = RelayPool([sys.executable, '-u', '-c', STUB], tmp_path, None, size=1, timeout=4)
    now = [10]
    failed = [False]
    checks = []
    monkeypatch.setattr(local_proxy.time, 'monotonic', lambda: now[0])
    def validate(*a, **k):
        checks.append(now[0])
        if failed[0]: raise ValueError('invalid')
    handler = setup_handler(monkeypatch, tmp_path, pool, validate)
    try:
        assert invoke(handler)[0] == 200
        process = pool.idle.pop()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(invoke, handler, '/api/waiter')
            time.sleep(.05)
            now[0] += 3
            failed[0] = True
            with pool.condition:
                pool.idle.append(process)
                pool.condition.notify()
            assert future.result() == (502, b'')
        assert pool.idle == [process]
        failed[0] = False
        assert invoke(handler, '/api/next') == (200, b'/api/next')
        assert len(checks) == 3
    finally:
        pool.close()


def test_discard_keeps_slot_until_wait_finishes(tmp_path):
    pool = RelayPool([], tmp_path, None, size=1, timeout=3)
    waiting = threading.Event()
    release = threading.Event()
    class Process:
        def kill(self): pass
        def wait(self):
            waiting.set()
            assert release.wait(2)
    process = Process()
    pool.processes.add(process)
    worker = threading.Thread(target=pool._discard, args=(process,))
    worker.start()
    assert waiting.wait(1)
    with pool.condition:
        assert len(pool.processes) == 1
    release.set()
    worker.join()
    assert not pool.processes


def test_pool_forwards_distinct_requests_and_reuses_processes(tmp_path, monkeypatch):
    import subprocess
    real = subprocess.Popen
    spawned = []
    def spawn(*args, **kwargs):
        process = real(*args, **kwargs)
        spawned.append(process)
        return process
    monkeypatch.setattr(subprocess, 'Popen', spawn)
    pool = RelayPool([sys.executable, '-u', '-c', STUB], tmp_path, None, size=2, timeout=5)
    try:
        with ThreadPoolExecutor(max_workers=12) as executor:
            results = list(executor.map(lambda i: pool.request({'path': str(i)}), range(12)))
        assert [base64.b64decode(r['body']).decode() for r in results] == [str(i) for i in range(12)]
        assert len(spawned) <= 2
    finally:
        pool.close()


@pytest.mark.parametrize('response', [None, {}, {'status': 200, 'headers': [], 'body': '', 'extra': 1},
    *[{'status': status, 'headers': [], 'body': ''} for status in (True, '200', 99, 600)],
    *[{'status': 200, 'headers': headers, 'body': ''} for headers in ({}, [['x']], [['x', 2]], [('x', 'y')])],
    {'status': 200, 'headers': [], 'body': '!!'}])
def test_invalid_responses(response):
    with pytest.raises((ValueError, TypeError)):
        relay_response.validate_response(response)


def test_response_size_and_valid(monkeypatch):
    monkeypatch.setattr(relay_response, 'MAX_BYTES', 2)
    assert relay_response.validate_response({'status': 200, 'headers': [['x', 'y']], 'body': 'b2s='}) == b'ok'
    with pytest.raises(ValueError):
        relay_response.validate_response({'status': 200, 'headers': [], 'body': 'b29w'})
