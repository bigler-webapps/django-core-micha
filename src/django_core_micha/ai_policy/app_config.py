"""The app's AI configuration from BCO (``GET /api/app-config/``): validation, local copy and read accessors.

One current state, no revisions. The state carries no provider credentials. Without a received
copy and without a local file the state is absent and every model call is denied ``not_served``.
"""

import json
import logging
import math
import os
from dataclasses import dataclass

from django.conf import settings
from django.db import DatabaseError

log = logging.getLogger(__name__)

GROUPS = ("user", "privileged", "operator")
TIERS = ("spitze", "gross", "standard", "schnell")
EFFORTS = ("low", "medium", "high", "max")
TOKEN_PRICE_KEYS = ("usd_per_million_input", "usd_per_million_output",
                    "tokens_per_million_input", "tokens_per_million_output")
AUDIO_PRICE_KEYS = ("usd_per_audio_second", "tokens_per_audio_second")


class ConfigError(ValueError):
    """The body does not match the endpoint contract; ``code`` is stable."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _fail(code="invalid_app_config"):
    raise ConfigError(code)


def validate_config(body, *, expected_app_id=None, expected_environment=None):
    """Return the known fields of a valid body (unknown fields dropped) or raise ``ConfigError``."""
    if not isinstance(body, dict):
        _fail()
    app_id, environment = body.get("app_id"), body.get("environment")
    if not _text(app_id) or not _text(environment):
        _fail()
    if (expected_app_id and app_id != expected_app_id) or (expected_environment and environment != expected_environment):
        _fail("app_config_target_mismatch")
    if type(body.get("served")) is not bool or type(body.get("operator_subscription")) is not bool:
        _fail()
    models = body.get("models")
    if not isinstance(models, list):
        _fail()
    checked_models, ids = [], set()
    for row in models:
        if not isinstance(row, dict) or not _text(row.get("id")) or not _text(row.get("family")) or row["id"] in ids:
            _fail()
        efforts = row.get("efforts")
        if (row.get("tier") not in TIERS or not isinstance(efforts, list) or not efforts
                or any(e not in EFFORTS for e in efforts) or len(set(efforts)) != len(efforts)
                or row.get("default_effort") not in efforts):
            _fail()
        ids.add(row["id"])
        checked_models.append({key: row[key] for key in ("id", "family", "tier", "efforts", "default_effort")})
    providers = body.get("providers")
    if not isinstance(providers, dict) or any(not _text(k) or not _text(v) for k, v in providers.items()):
        _fail()
    default_model = body.get("default_model")
    if not ((default_model in ids) if ids else default_model in (None, "")):
        _fail()
    groups = body.get("groups")
    if not isinstance(groups, dict):
        _fail()
    checked_groups = {}
    for name in GROUPS:
        row = groups.get(name)
        if not isinstance(row, dict) or not _number(row.get("monthly_cap_usd")):
            _fail()
        checked_groups[name] = {"monthly_cap_usd": row["monthly_cap_usd"]}
    prices = body.get("prices")
    if not isinstance(prices, dict):
        _fail()
    checked_prices = {}
    for model_id, row in prices.items():
        if not _text(model_id) or not isinstance(row, dict):
            _fail()
        keys = next((k for k in (TOKEN_PRICE_KEYS, AUDIO_PRICE_KEYS) if all(_number(row.get(x)) for x in k)), None)
        if keys is None:
            _fail()
        checked_prices[model_id] = {x: row[x] for x in keys}
    if not isinstance(body.get("catalogue"), list):
        _fail()
    return {"app_id": app_id, "environment": environment, "served": body["served"], "models": checked_models,
            "providers": dict(providers), "default_model": default_model or "",
            "operator_subscription": body["operator_subscription"], "groups": checked_groups,
            "prices": checked_prices, "catalogue": list(body["catalogue"])}


@dataclass(frozen=True)
class AppConfig:
    """A validated state. ``data`` is the output of ``validate_config``."""

    data: dict

    @property
    def app_id(self):
        return self.data["app_id"]

    @property
    def served(self):
        return self.data["served"]

    @property
    def models(self):
        return self.data["models"]

    @property
    def providers(self):
        return self.data["providers"]

    @property
    def default_model(self):
        return self.data["default_model"]

    @property
    def operator_subscription(self):
        return self.data["operator_subscription"]

    @property
    def prices(self):
        return self.data["prices"]

    @property
    def catalogue(self):
        return self.data["catalogue"]

    def sells(self):
        return bool(self.data["catalogue"])

    def group_cap_usd(self, group):
        return self.data["groups"][group]["monthly_cap_usd"]

    def model(self, model_id):
        return next((row for row in self.data["models"] if row["id"] == model_id), None)


def bco_configured():
    return bool(getattr(settings, "DCM_AI_POLICY_BASE_URL", "") and getattr(settings, "DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", ""))


def local_file():
    return str(getattr(settings, "DCM_AI_CONFIG_FILE", "") or "")


def _expected():
    """The target the body must name; with BCO configured an unset target fails closed."""
    app_id = getattr(settings, "DCM_AI_POLICY_APP_ID", "") or None
    environment = getattr(settings, "DCM_AI_POLICY_ENVIRONMENT", "") or None
    if bco_configured() and not (app_id and environment):
        _fail("app_config_target_unconfigured")
    return {"expected_app_id": app_id, "expected_environment": environment}


_file_cache = {}


def read_local_state(path=None):
    """The validated local file state; raises ``ConfigError`` when it is missing or invalid."""
    path = path or local_file()
    try:
        stat = os.stat(path)
        key = (path, stat.st_mtime_ns, stat.st_size)
        if _file_cache.get("key") != key:
            with open(path, encoding="utf-8") as handle:
                _file_cache.update(key=key, data=validate_config(json.load(handle), **_expected()))
        return _file_cache["data"]
    except ConfigError:
        raise
    except (OSError, ValueError):
        raise ConfigError("local_app_config_unreadable") from None


def current_config():
    """The state in force, or ``None`` (absent: every call is denied ``not_served``).

    With BCO configured only the received copy counts; without BCO the local file counts when set,
    otherwise a previously received copy.
    """
    if not bco_configured() and local_file():
        try:
            return AppConfig(read_local_state())
        except ConfigError as exc:
            log.error("Local AI configuration unusable (%s)", exc.code)
            return None
    from .models import AIConfigState
    try:
        row = AIConfigState.objects.filter(pk=1).first()
        if row is None:
            return None
        return AppConfig(validate_config(row.body, **_expected()))
    except ConfigError as exc:
        log.error("Stored AI configuration unusable (%s)", exc.code)
        return None
    except DatabaseError:
        log.error("Stored AI configuration unreadable")
        return None


def _config_or_none(read):
    config = current_config()
    return read(config) if config else None


def served():
    return bool(_config_or_none(lambda c: c.served))


def models():
    return _config_or_none(lambda c: list(c.models)) or []


def providers():
    return _config_or_none(lambda c: dict(c.providers)) or {}


def default_model():
    return _config_or_none(lambda c: c.default_model) or ""


def operator_subscription():
    return bool(_config_or_none(lambda c: c.operator_subscription))


def group_cap_usd(group):
    return _config_or_none(lambda c: c.group_cap_usd(group)) or 0


def prices():
    return _config_or_none(lambda c: dict(c.prices)) or {}


def catalogue():
    return _config_or_none(lambda c: list(c.catalogue)) or []


def sells():
    return bool(_config_or_none(lambda c: c.sells()))
