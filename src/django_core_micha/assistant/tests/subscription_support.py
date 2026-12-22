"""Synthetic support for the subscription route tests: a fake Claude CLI process, capability and route state.

No CLI binary, credential, provider or real data is involved. The fake process records exactly what the
driver sends on stdin, performs bridge tool calls over the driver's real private endpoint and returns
canned stream-json events. The route itself is the central rule: open to a superuser while the stored
state's ``operator_subscription`` switch is on (``store_state`` stores the state, ``Switch`` flips it).
"""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from asgiref.sync import sync_to_async

from django_core_micha.assistant.drivers.claude_cli import ClaudeCliDriver
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, install_release

SYNTHETIC_NAME = "Synthetic Alice"
APP_ID = "synthetic"


def declare(settings, workloads):
    """Declare capability for the synthetic app: `workloads` maps a workload to a WorkloadMasking."""
    settings.DCM_AI_POLICY_APP_ID = APP_ID
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, APP_ID, "test", workloads)


def declare_standard(settings, workloads=("chat", "completion", "mcp")):
    """Declare Standard masking ready for the paid API routes of the given workloads (MCP: its own route)."""
    declare(settings, {name: WorkloadMasking(True) for name in workloads})


def cli_ready(mode="standard", *, reviewed=True, route_modes=(), support=1, routes=("claude_cli",)):
    return WorkloadMasking(True, mode, reviewed, routes, route_modes, support)


def store_state(settings, *, switch=True):
    """Store the release of the synthetic app: a claude and an openai model, the subscription switch as given."""
    return install_release(settings, models=[CLAUDE_MODEL, OPENAI_MODEL], operator_subscription=switch,
                           app_id=APP_ID)


class Switch:
    """The state's operator subscription switch: ``off()`` and ``on()`` store the state again (callable from a thread)."""

    def __init__(self, settings):
        self.settings = settings

    def set(self, value):
        store_state(self.settings, switch=value)

    def off(self):
        self.set(False)

    def on(self):
        self.set(True)


class FakeCli:
    """Records driver input; `tool` is (name, arguments) to call through the bridge before answering.

    ``on_start`` runs once the fake process exists, ``after_prompt`` once the prompt has been written; both are
    plain callables that may use the database (they run off the event loop).
    """

    def __init__(self, monkeypatch, *, answer="Synthetic answer", answers=None, tool=None, stderr=b"",
                 result=None, structured=None):
        from django_core_micha.assistant.drivers import claude_cli as module
        monkeypatch.setattr(module.shutil, "which", lambda _name: "claude")
        self.answers = list(answers) if answers is not None else [answer]
        self.tool, self.stderr, self.result = tool, stderr, result
        self.structured = structured
        self.requests, self.argv, self.roots, self.tool_answers = [], [], [], []
        self.root_existed = []
        self.env = []
        self.on_start = None
        self.after_prompt = None

    def driver(self):
        return ClaudeCliDriver(process_factory=self.factory, kill_tree=lambda _proc: None)

    @property
    def calls(self):
        return len(self.requests)

    async def factory(self, *argv, cwd, env=None, **_):
        self.argv.append(argv)
        self.roots.append(cwd)
        self.root_existed.append(os.path.isdir(cwd))
        self.env.append(dict(env or {}))
        owner = self
        index = len(self.argv) - 1
        names = [item.rsplit("__", 1)[1] for item in
                 argv[argv.index("--allowedTools") + 1].split(",") if item]

        class Stdin:
            def write(self, data):
                owner.requests.append(data.decode("utf-8"))

            async def drain(self):
                if owner.after_prompt is not None:
                    await sync_to_async(owner.after_prompt)()  # e.g. the route closes once the prompt has been sent

            def close(self):
                return None

            async def wait_closed(self):
                return None

        class Stdout:
            def __init__(self):
                self.pending = ["init"] + (["tool"] if owner.tool is not None else []) + ["text", "result"]

            async def readline(self):
                if not self.pending:
                    return b""
                kind = self.pending.pop(0)
                if kind == "init":
                    servers = [{"name": "dcm_tools", "status": "connected"}] if names else []
                    tools = [f"mcp__dcm_tools__{name}" for name in names]
                    if owner.structured is not None:
                        tools.append("StructuredOutput")
                    return line({"type": "system", "subtype": "init", "tools": sorted(tools), "mcp_servers": servers})
                if kind == "tool":
                    owner.tool_answers.append(await owner.call_bridge(cwd, *owner.tool))
                    return line({"type": "system", "subtype": "note"})
                if kind == "text":
                    text = owner.answers[min(index, len(owner.answers) - 1)]
                    return line({"type": "assistant", "message": {"content": [{"type": "text", "text": text}],
                                                                   "usage": {"input_tokens": 7, "output_tokens": 2}}})
                return line(owner.result or {"type": "result", "usage": {"input_tokens": 7, "output_tokens": 2}})

        class Proc:
            pid = 1
            returncode = None

            def __init__(self):
                self.stdin, self.stdout = Stdin(), Stdout()
                self.stderr = NS(read=AsyncMock(return_value=owner.stderr))

            async def wait(self):
                self.returncode = 0
                return 0

        if owner.on_start is not None:
            await sync_to_async(owner.on_start)()  # e.g. the route closes after the start-up steps
        return Proc()

    async def call_bridge(self, cwd, name, arguments):
        config = json.loads((Path(cwd) / "bridge.json").read_text(encoding="utf-8"))
        host, _, port = config["endpoint"].removeprefix("tcp:").rpartition(":")
        reader, writer = await asyncio.open_connection(host, int(port))
        writer.write((json.dumps({"nonce": config["nonce"], "name": name, "arguments": arguments}) + "\n").encode())
        await writer.drain()
        answer = json.loads(await reader.readline())
        writer.close()
        return answer

    def sent(self):
        """Everything the CLI was given, for absence assertions."""
        return json.dumps([self.requests, [list(a) for a in self.argv], self.tool_answers])


def line(row):
    return (json.dumps(row) + "\n").encode("utf-8")
