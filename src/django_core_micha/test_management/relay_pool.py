"""Bounded, on-demand pool of isolated container relay processes."""

import json
import queue
import subprocess
import threading
import time

from .http_relay import MAX_BYTES


class RelayPool:
    def __init__(self, command, cwd, env, size=6, timeout=150):
        self.command, self.cwd, self.env = command, cwd, env
        self.size, self.timeout = size, timeout
        self.condition = threading.Condition()
        self.idle = []
        self.processes = set()
        self.closed = False

    def _discard(self, process):
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait()
        except (OSError, subprocess.SubprocessError):
            pass
        with self.condition:
            self.processes.discard(process)
            if process in self.idle:
                self.idle.remove(process)
            self.condition.notify_all()

    def request(self, message, before_send=None):
        deadline = time.monotonic() + self.timeout
        with self.condition:
            while True:
                if self.closed:
                    raise RuntimeError("relay pool closed")
                if self.idle:
                    process = self.idle.pop()
                    if process.poll() is not None:
                        self._discard(process)
                        continue
                    break
                if len(self.processes) < self.size:
                    process = subprocess.Popen(self.command, cwd=str(self.cwd), env=self.env,
                                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                               stderr=subprocess.DEVNULL, shell=False)
                    self.processes.add(process)
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("relay pool wait timed out")
                self.condition.wait(remaining)

        if before_send is not None:
            try:
                before_send()
            except Exception:
                with self.condition:
                    if not self.closed:
                        self.idle.append(process)
                        self.condition.notify()
                raise

        result = queue.Queue(maxsize=1)

        def exchange():
            try:
                process.stdin.write((json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8"))
                process.stdin.flush()
                line = process.stdout.readline(MAX_BYTES * 2 + 1)
                if not line.endswith(b"\n") or len(line) > MAX_BYTES * 2:
                    raise ValueError("invalid relay response")
                result.put((True, json.loads(line)))
            except Exception as exc:
                result.put((False, exc))

        threading.Thread(target=exchange, daemon=True).start()
        try:
            ok, response = result.get(timeout=max(0, deadline - time.monotonic()))
            if not ok:
                raise response
            # Validate before returning the process to the pool.
            from .relay_response import validate_response
            validate_response(response)
            with self.condition:
                if self.closed or process.poll() is not None:
                    raise RuntimeError("relay process exited")
                self.idle.append(process)
                self.condition.notify()
            return response
        except Exception:
            self._discard(process)
            raise

    def close(self):
        with self.condition:
            self.closed = True
            processes = list(self.processes)
            self.condition.notify_all()
        for process in processes:
            self._discard(process)
