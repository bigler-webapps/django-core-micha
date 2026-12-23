"""Shared support of the central purchase tests: a fake payment transport, catalogue seeding, stored rows and a
URLconf."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import include, path
from django.utils import timezone

from django_core_micha.billing import central_payments
from django_core_micha.billing.models import BillingTeam, BillingTeamMember, CentralPurchase
from django_core_micha.ai_policy.tests.ai_config_support import store_config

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
TEAM = {"id": "team", "kind": "team_monthly", "name": "Team plan", "prices": {"chf": 5000}, "tokens": 1000,
        "features": ["voice", "undeclared"], "max_members": 3}
TEAM_CATALOGUE = [*CATALOGUE, TEAM]

# ``settings.ROOT_URLCONF`` of the tests that go through the URLs.
urlpatterns = [path("api/billing/", include("django_core_micha.billing.urls"))]


CHECKOUT_FIELDS = {"purchase_ref", "product_id", "account_ref", "currency", "locale", "return_context"}
PRODUCT_KINDS = {SUBSCRIPTION["id"]: "personal_monthly", PACKAGE["id"]: "token_package", TEAM["id"]: "team_monthly"}


class FakePayments:
    """The central payment service: serves ``purchases`` and records every call.

    ``POST /v1/checkouts`` behaves as the real service does (bigler-consult ``checkout_views`` and
    ``central_checkout``): exactly the six body fields, ``locale`` one of de, en, fr, the same reference with the
    same body answers the same session, another body under it is 409 ``idempotency_key_reused``, a second
    subscription of a kind is 409 ``already_subscribed``, any other checkout of the account while one is pending is 409
    ``payments_refused``, a session that ended is refused 409 ``payments_refused``, and ``expires_at`` is null.

    ``POST /v1/checkouts/expire`` ends an unpaid session (``expired``), answers ``complete`` for a paid one and 404
    for a reference it does not hold.
    """

    def __init__(self):
        self.calls = []
        self.purchases = []
        self.replies = {}  # (method, path) -> (status, body), overrides the default answer
        self.down = False
        self.checkouts = {}  # purchase_ref -> {"body", "open"}

    def end_session(self, reference):
        """The hosted session ended unpaid: its purchase is over and the reference is refused from now on."""
        self.checkouts[reference]["open"] = False
        for item in self.purchases:
            if item["id"] == "pur-" + reference:
                item["status"] = "ended"

    def _checkout(self, body):
        if (not isinstance(body, dict) or set(body) != CHECKOUT_FIELDS
                or not all(isinstance(body[key], str) and 0 < len(body[key]) <= 128 for key in
                           ("purchase_ref", "product_id", "account_ref", "return_context"))
                or body["currency"] not in ("chf", "usd", "eur") or body["locale"] not in ("de", "en", "fr")):
            return 400, {"code": "payments_refused"}
        reference = body["purchase_ref"]
        known = self.checkouts.get(reference)
        if known is None:
            kind = PRODUCT_KINDS.get(body["product_id"])
            if kind is None:
                return 404, {"code": "unknown_product"}
            live = [item for item in self.purchases if item["account_ref"] == body["account_ref"]
                    and item["status"] in ("pending", "active", "cancel_scheduled")]
            if kind in ("personal_monthly", "team_monthly") and any(item["kind"] == kind for item in live):
                return 409, {"code": "already_subscribed"}
            if any(item["status"] == "pending" for item in live):
                return 409, {"code": "payments_refused"}
            known = self.checkouts[reference] = {"body": dict(body), "open": True}
            self.purchases.append({"id": "pur-" + reference, "account_ref": body["account_ref"],
                "product_id": body["product_id"], "kind": kind, "status": "pending", "period_start": None,
                "period_end": None, "tokens_per_period": 0, "updated_at": timezone.now().isoformat()})
        elif known["body"] != body:
            return 409, {"code": "idempotency_key_reused"}
        if not known["open"]:
            return 409, {"code": "payments_refused"}
        return 200, {"provider_ref": "provider-" + reference, "url": "https://pay.example.test/session",
                     "expires_at": None}

    def _expire(self, reference):
        if reference not in self.checkouts:
            return 404, {"code": "not_found"}
        if any(item.get("id") == "pur-" + reference and item["status"] not in ("pending", "ended")
               for item in self.purchases):
            return 200, {"status": "complete"}
        self.end_session(reference)
        return 200, {"status": "expired"}

    def __call__(self, method, path, body, headers, timeout):
        self.calls.append((method, path, dict(body) if body is not None else None, dict(headers)))
        if self.down:
            raise ConnectionError("synthetic outage")
        if (method, path) in self.replies:
            return self.replies[(method, path)]
        if (method, path) == ("GET", "/v1/purchases/"):
            return 200, {"purchases": [dict(item) if isinstance(item, dict) else item for item in self.purchases]}
        if (method, path) == ("POST", "/v1/checkouts"):
            return self._checkout(body)
        if (method, path) == ("POST", "/v1/checkouts/expire"):
            return self._expire(body["purchase_ref"])
        return 404, {"code": "not_found"}

    @property
    def paths(self):
        return [(method, path) for method, path, _, _ in self.calls]


def setup_central(monkeypatch, settings, _tmp_path, catalogue=CATALOGUE):
    """Configure a paid app on the central purchase path and return its fake payment service."""
    cache.clear()  # no test may inherit another one's slot of the request-triggered sync
    settings.DCM_AI_PAID = True
    settings.DCM_BILLING_APP = APP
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


def stored_purchase(user, purchase_id="p-1", *, app=APP, kind="personal_monthly", product_id=SUBSCRIPTION["id"],
                    status="active", end=None):
    """A purchase row as a sync run stores it, without a token grant; by default it ends in 30 days."""
    end = end or timezone.now() + timedelta(days=30)
    return CentralPurchase.objects.create(user=user, app=app, purchase_id=purchase_id, product_id=product_id,
        kind=kind, status=status, period_start=end - timedelta(days=30), period_end=end)


def stored_team(payer, *members, app=APP, purchase_id="team-1"):
    """The stored rows of a running team purchase, without a pool grant."""
    bought = stored_purchase(payer, purchase_id, app=app, kind="team_monthly", product_id=TEAM["id"])
    team = BillingTeam.objects.create(payer=payer, purchase=bought)
    for member in members:
        BillingTeamMember.objects.create(team=team, user=member)
    return team


def travel(monkeypatch, delta):
    """Move ``timezone.now`` forward by ``delta``; returns the new moment."""
    moment = timezone.now() + delta
    monkeypatch.setattr(timezone, "now", lambda: moment)
    return moment
