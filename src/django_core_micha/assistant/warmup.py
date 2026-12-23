"""Load the provider packages in the background of a server process, so that no answer waits for the import.

Only a server process loads them (gunicorn, daphne, uvicorn); management commands, migrations and tests do not.
A package that cannot be loaded here is left to the call, which reports it.
"""
import asyncio
import importlib
import logging
import os
import sys
import threading
from pathlib import Path

from django.conf import settings

log = logging.getLogger(__name__)

# The SDKs import their resources on first use, so the one a driver calls is named as well.
PACKAGES = {"openai_api": ("openai", "openai.resources.responses"),
            "anthropic_api": ("anthropic", "anthropic.resources.messages")}
SERVERS = ("gunicorn", "daphne", "uvicorn")

_thread = None


def _server():
    """The server program this process was started with, else ``None``."""
    path = Path(sys.argv[0] if sys.argv else "")
    name = path.parent.name if path.stem == "__main__" else path.stem
    return name if name in SERVERS else None


def _in_gunicorn_worker():
    frame = sys._getframe()
    while frame is not None:
        if frame.f_globals.get("__name__", "").startswith("gunicorn.workers"):
            return True
        frame = frame.f_back
    return False


def usable_routes():
    """The API routes with a configured credential. A source that names no driver can serve either."""
    from django_core_micha.ai_policy import resolver

    routes = set()
    for source in resolver.configured_sources():
        config = resolver.source_config(source)
        if config is None or config.get("enabled", True) is False:
            continue
        setting_name = resolver.credential_setting(config)
        if not isinstance(setting_name, str) or not setting_name or not getattr(settings, setting_name, ""):
            continue
        routes.update([config["driver"]] if config.get("driver") else PACKAGES)
    return tuple(route for route in PACKAGES if route in routes)


def _load(route):
    for name in PACKAGES[route]:
        try:
            importlib.import_module(name)
        except Exception as exc:
            log.warning("Provider package %s could not be loaded in advance (%s)", name, type(exc).__name__)
            return


def _start(routes):
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=lambda: [_load(route) for route in routes],
                                   name="dcm-provider-warmup", daemon=True)
        _thread.start()


def start_in_server():
    server = _server()
    if server is None:
        return
    routes = usable_routes()
    if not routes:
        return
    if server == "gunicorn" and not _in_gunicorn_worker():
        # ``--preload``: this is the master. A fork during an import can deadlock the worker, so each worker loads.
        master = os.getpid()
        os.register_at_fork(after_in_child=lambda: _start(routes) if os.getppid() == master else None)
        return
    _start(routes)


async def wait_for_route(route):
    """While the loading runs, wait off the event loop for the packages of ``route``."""
    if route in PACKAGES and _thread is not None and _thread.is_alive():
        await asyncio.to_thread(_load, route)
