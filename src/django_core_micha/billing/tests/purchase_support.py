"""Shared support of the central purchase tests: a fake payment transport, catalogue seeding and a URLconf."""
from datetime import timedelta

import yaml
from django.contrib.auth import get_user_model
from django.urls import include, path
from django.utils import timezone

from django_core_micha.billing import central_payments
from tests.ai_config_support import store_config

APP = "sample"
CREDENTIAL = "synthetic-enrollment-credential"
PREFIX = "/api/billing/"
FEATURES = [{"key": "export", "label": "Export"}, {"key": "reports", "label": "Reports"},
            {"key": "voice", "label": "Voice"}]
SUBSCRIPTION = {"id": "personal", "kind": "personal_monthly", "name": "Personal",
                "prices": {"chf": 1000, "usd": 1100, "eur": 900}, "tokens": 100,
                "features": ["export", "undeclared"]}
PACKAGE = {"id": "tokens-200", "kind": "token_package", "name": "Tokens", "prices": {"chf": 500}, "tokens": 200}
TRIAL = {"id": "trial", "kind": "trial", "name": "Trial", "prices": {}, "tokens": 50, "duration_days": 7,
         "features": ["reports", "undeclared"]}
CATALOGUE = [SUBSCRIPTION, PACKAGE, TRIAL]

# ``settings.ROOT_URLCONF`` of the tests that go through the URLs.
urlpatterns = [path("api/billing/", include("django_core_micha.billing.urls"))]


class FakePayments:
    """The central payment service: serves ``purchases`` and records every call."""

    def __init__(self):
        self.calls = []
        self.purchases = []
        self.replies = {}  # (method, path) -> (status, body), overrides the default answer
        self.down = False

    def __call__(self, method, path, body, headers, timeout):
        self.calls.append((method, path, dict(body) if body is not None else None, dict(headers)))
        if self.down:
            raise ConnectionError("synthetic outage")
        if (method, path) in self.replies:
            return self.replies[(method, path)]
        if (method, path) == ("GET", "/v1/purchases/"):
            return 200, {"purchases": [dict(item) if isinstance(item, dict) else item for item in self.purchases]}
        if (method, path) == ("POST", "/v1/checkouts"):
            return 200, {"provider_ref": "provider-" + body["purchase_ref"], "url": "https://pay.example.test/session",
                         "expires_at": (timezone.now() + timedelta(hours=1)).isoformat()}
        return 404, {"code": "not_found"}

    @property
    def paths(self):
        return [(method, path) for method, path, _, _ in self.calls]


def setup_central(monkeypatch, settings, tmp_path, catalogue=CATALOGUE):
    """Configure an app on the central purchase path and return its fake payment service."""
    billing_file = tmp_path / "billing.yaml"
    billing_file.write_text(yaml.safe_dump({"app": APP, "catalogue": "published", "token_rates": {}}))
    settings.DCM_BILLING_APP = APP
    settings.DCM_BILLING_FILE = billing_file
    settings.DCM_BILLING_FEATURES = FEATURES
    settings.DCM_AI_POLICY_BASE_URL = ""  # the stored configuration copy counts
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = CREDENTIAL
    settings.BCO_PAYMENTS_URL = "https://bco.example.test"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    store_config(catalogue=list(catalogue))
    fake = FakePayments()
    monkeypatch.setattr(central_payments, "_transport", fake)
    return fake


def use_billing_urls(settings):
    """Serve the billing URLs with session authentication, as a consuming app does."""
    settings.ROOT_URLCONF = __name__
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
    settings.MIDDLEWARE = [
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "allauth.account.middleware.AccountMiddleware",
    ]


def make_user(name="buyer", **fields):
    return get_user_model().objects.create_user(username=name, email=f"{name}@example.test", **fields)


def stamp(value):
    return value.isoformat() if value is not None else None


def purchase(user, purchase_id="p-1", *, kind="personal_monthly", status="active", start=None, end=None,
             tokens=100, **fields):
    """One purchase item of the contract; the default period started yesterday and runs 30 days."""
    start = start or timezone.now() - timedelta(days=1)
    end = end or start + timedelta(days=30)
    package = kind == "token_package"
    item = {"id": purchase_id, "account_ref": str(user.pk),
            "product_id": PACKAGE["id"] if package else SUBSCRIPTION["id"], "kind": kind, "status": status,
            "period_start": None if package else stamp(start), "period_end": None if package else stamp(end),
            "tokens_per_period": tokens, "updated_at": stamp(timezone.now())}
    item.update(fields)
    return item


def travel(monkeypatch, delta):
    """Move ``timezone.now`` forward by ``delta``; returns the new moment."""
    moment = timezone.now() + delta
    monkeypatch.setattr(timezone, "now", lambda: moment)
    return moment
