"""The app's switch for dictation, its system check and the availability reported to the client.

An app switches dictation on with ``DCM_ASSISTANT_DICTATION = {"provider": "elevenlabs", "api_key_setting":
"<NAME OF THE SETTING HOLDING THE KEY>"}``, optionally with ``"model"`` (default ``scribe_v2``). Without the
setting nothing changes. A wrong or incomplete setting is an error of the system check; a missing key or missing
audio tools only make dictation unavailable and are warnings.
"""
import re
from dataclasses import dataclass

from django.conf import settings
from django.core.checks import Error, Warning

from django_core_micha.ai_policy import guard_pricing
from django_core_micha.ai_policy.app_config import current_config

from .dictation_audio import MAX_SECONDS, missing_tools, tools_present

SETTING = "DCM_ASSISTANT_DICTATION"
PROVIDERS = ("elevenlabs",)
ROUTE = "elevenlabs"  # the route id of the provider in the central price list
DEFAULT_MODEL = "scribe_v2"
KEYS = frozenset({"provider", "api_key_setting", "model"})
_SETTING_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
_MODEL = re.compile(r"[A-Za-z0-9_.-]{1,64}")


@dataclass(frozen=True)
class DictationSetting:
    provider: str
    api_key_setting: str
    model: str


def problems(value):
    """What is wrong or missing in a value of ``DCM_ASSISTANT_DICTATION``, as short sentences."""
    if not isinstance(value, dict):
        return ["it must be a dict with the keys provider and api_key_setting"]
    found = [f"unknown key {key!r}" for key in sorted(map(str, set(value) - KEYS))]
    if value.get("provider") not in PROVIDERS:
        found.append("provider must be one of " + ", ".join(PROVIDERS))
    key_setting = value.get("api_key_setting")
    if not isinstance(key_setting, str) or not _SETTING_NAME.fullmatch(key_setting):
        found.append("api_key_setting must name the setting that holds the provider key (upper case)")
    if "model" in value and (not isinstance(value["model"], str) or not _MODEL.fullmatch(value["model"])):
        found.append("model must be a short model name")
    return found


def configured():
    """The valid switch of the app, or ``None`` when dictation is not switched on (or the value is invalid)."""
    value = getattr(settings, SETTING, None)
    if value is None or problems(value):
        return None
    return DictationSetting(value["provider"], value["api_key_setting"], value.get("model", DEFAULT_MODEL))


def api_key(switch):
    key = getattr(settings, switch.api_key_setting, "")
    return key.strip() if isinstance(key, str) else ""  # a trailing newline would fail every call


def _speech_route_served():
    config = current_config()
    entry = config.prices.get(ROUTE) if config is not None else None
    return bool(config is not None and config.served and entry is not None and guard_pricing.is_audio(entry))


def is_available(switch):
    """True only with the configuration served and pricing the route, the key present and the tools to measure."""
    return bool(switch and api_key(switch) and tools_present() and _speech_route_served())


def status_payload():
    """The ``dictation`` field of ``GET /assistant/status/``; ``None`` when the app has not switched it on."""
    switch = configured()
    if switch is None:
        return None
    return {"available": is_available(switch), "provider": switch.provider, "max_seconds": MAX_SECONDS}


def dictation_check(app_configs, **kwargs):
    value = getattr(settings, SETTING, None)
    if value is None:
        return []
    found = problems(value)
    if found:
        return [Error(f"{SETTING} is wrong: {reason}.", id="dcm_assistant.E010") for reason in found]
    result = []
    if not api_key(configured()):
        result.append(Warning(f"{SETTING} names {value['api_key_setting']}, which is empty; dictation is unavailable.",
                              id="dcm_assistant.W010"))
    missing = missing_tools()
    if missing:
        result.append(Warning(f"{' and '.join(missing)} not found on PATH; dictation cannot measure recordings and "
                              "is unavailable. Install ffmpeg in the app's image.", id="dcm_assistant.W011"))
    return result
