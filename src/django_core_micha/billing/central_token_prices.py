"""Validated enrollment snapshots and live central token-price lookup."""
import hashlib
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.apps import apps
from django.conf import settings
from django.db import transaction

from django_core_micha.ai_policy.policy import policy_enabled
from django_core_micha.ai_policy.transport import EnrollmentTransport

PATH = "/api/ai-policy/cost-policy/enrollment/"
RATE_KEYS = ("input", "output", "cache_read", "cache_write")
REQUIRED = {"model", "revision", "currency", "input_per_million", "output_per_million"}
OPTIONAL = {"cache_read_per_million", "cache_write_per_million"}
_UNSCOPED = object()
_snapshot = ContextVar("central_token_price_snapshot", default=_UNSCOPED)


def _require(condition):
    if not condition:
        raise ValueError("invalid_token_price_policy")


def _identity(data):
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _price(value):
    _require(type(value) in (str, int))
    if isinstance(value, str):
        _require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is not None)
    try:
        number = Decimal(value)
        _require(number.is_finite() and number >= 0)
        scale = max(0, -number.as_tuple().exponent)
        _require(scale <= 12 and max(0, number.adjusted() + 1) + scale <= 28)
        return format(number, "f")
    except InvalidOperation as exc:
        raise ValueError("invalid_token_price_policy") from exc


def _entries(data):
    _require(isinstance(data, dict) and set(data) <= {
        "monthly_limit_chf", "request_limit_chf", "warning_threshold_chf", "tariffs", "speech_tariffs"})
    rows = data.get("tariffs", [])
    _require(isinstance(rows, list))
    result = {}
    for item in rows:
        _require(isinstance(item, dict) and REQUIRED <= set(item) <= REQUIRED | OPTIONAL)
        model = item["model"]
        _require(isinstance(model, str) and model.strip() == model and 0 < len(model) <= 200)
        _require(model not in result and item["currency"] == "USD")
        _require(type(item["revision"]) is int and 0 < item["revision"] <= 2147483647)
        rates = {key: _price(item[key + "_per_million"]) for key in RATE_KEYS
                 if key + "_per_million" in item}
        for key in ("cache_read", "cache_write"):
            rates.setdefault(key, rates["input"])
        result[model] = {"revision": item["revision"], "currency": "USD", **rates}
    return result


def _app_id():
    billing_app = getattr(settings, "DCM_BILLING_APP", "")
    policy_app = getattr(settings, "DCM_AI_POLICY_APP_ID", "")
    _require(not (billing_app and policy_app and billing_app != policy_app))
    return policy_app or billing_app


def sync(transport=None):
    """Refuse invalid publications without changing the last accepted snapshot."""
    from .models import CentralTokenPricePolicy

    _require(policy_enabled())
    app_id = _app_id()
    _require(isinstance(app_id, str) and 0 < len(app_id) <= 128)
    previous = CentralTokenPricePolicy.objects.filter(pk=1).first()
    if previous:
        _require(previous.app_id == app_id and previous.identity == _identity(previous.data))
    query = urlencode({"revision": previous.revision if previous else 0,
                       "identity": previous.identity if previous else ""})
    response = (transport or EnrollmentTransport())._request("GET", PATH + "?" + query)
    _require(isinstance(response, dict) and set(response) == {"app_id", "revision", "identity", "data"})
    revision, data = response["revision"], response["data"]
    _require(response["app_id"] == app_id and type(revision) is int and 0 < revision <= 2147483647)
    _require(response["identity"] == _identity(data))
    entries = _entries(data)
    with transaction.atomic():
        # The singleton serializes first imports as well as concurrent refreshes.
        CentralTokenPricePolicy.objects.get_or_create(pk=1, defaults={"app_id": app_id})
        current = CentralTokenPricePolicy.objects.select_for_update().get(pk=1)
        _require(current.app_id == app_id and revision >= current.revision)
        if current.revision:
            _require(current.identity == _identity(current.data))
        if revision == current.revision:
            _require(response["identity"] == current.identity)
            return current
        history = dict(current.tariff_history)
        for model, item in entries.items():
            old = history.get(model)
            if old:
                _require(item["revision"] >= old["revision"])
                changed = any(Decimal(item[key]) != Decimal(old[key]) for key in RATE_KEYS)
                _require(not changed or item["revision"] > old["revision"])
            history[model] = item
        current.revision, current.identity, current.data = revision, response["identity"], data
        current.tariff_history = history
        current.save()
        return current


def _load_snapshot():
    if not policy_enabled() or not apps.is_installed("django_core_micha.billing"):
        return None
    app_id = _app_id()
    if not app_id:
        return None
    from .models import CentralTokenPricePolicy

    current = CentralTokenPricePolicy.objects.filter(pk=1, app_id=app_id).first()
    if not current or not current.revision:
        return None
    _require(current.identity == _identity(current.data))
    return current, _entries(current.data)


@contextmanager
def snapshot_scope():
    """Reuse one validated snapshot for this computation, never across requests."""
    current = _snapshot.get()
    token = _snapshot.set(_load_snapshot() if current is _UNSCOPED else current)
    try:
        yield
    finally:
        _snapshot.reset(token)


def price_row(model):
    """Read live prices unless a caller explicitly scopes one snapshot."""
    snapshot = _snapshot.get()
    if snapshot is _UNSCOPED:
        snapshot = _load_snapshot()
    if snapshot is None:
        return None
    current, entries = snapshot
    item = entries.get(model)
    if item is None:
        return None
    basis = {"source": "central", "policy_revision": current.revision,
             "tariff_revision": item["revision"], "policy_identity": current.identity}
    return {**{key: item[key] for key in RATE_KEYS}, "currency": "USD", "price_basis": basis,
            "version": f"central:{current.revision}:{item['revision']}:{current.identity[:16]}"}
