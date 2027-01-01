"""Reusable synthetic catalogue and feature declaration helpers."""


def subscription_entry(product_id="personal", *, features=("chat",), tokens=100):
    return {"id": product_id, "kind": "personal_monthly", "name": product_id, "prices": {"chf": 1000},
            "tokens": tokens, "features": list(features)}


def seed_entries(*entries, app_id="test-app", environment="test"):
    """Store an app configuration state whose catalogue holds ``entries``."""
    from django_core_micha.ai_policy.tests.ai_config_support import store_config
    return store_config(app_id=app_id, environment=environment, catalogue=list(entries))


def declare_features(settings, *keys):
    settings.DCM_BILLING_FEATURES = [{"key": key, "label": key.title()} for key in keys]


class FakeShopCentral:
    """A double of BCO's shop payments, installed with ``set_transport``.

    ``fail`` maps an operation to an exception it raises or to an HTTP ``(status, code)`` it answers.
    """

    def __init__(self):
        self.payments, self.calls, self.fail = {}, [], {}
        self.availability, self.pages = "available", None

    def names(self):
        return [call[0] for call in self.calls]

    def set(self, reference, **changes):
        self.payments[reference].update(changes)

    def entry(self, reference, *, status="paid", amount=1250, label="A-1", updated_at="2027-01-01T10:00:00+00:00",
              **changes):
        """An answer or list entry of the contract."""
        return {"payment_ref": reference, "status": status, "amount": amount, "refunded_amount": 0,
                "disputed": False, "paid_at": updated_at if status == "paid" else None,
                "expires_at": "2027-01-01T10:30:00+00:00",
                "url": f"https://pay.example/{reference}" if status == "open" else None,
                "label": label, "updated_at": updated_at, **changes}

    def __call__(self, method, path, body, headers, timeout):
        route, _, query = path.partition("?")
        name = {("POST", "/v1/shop-payments"): "create", ("GET", "/v1/shop-payments"): "list",
                ("POST", "/v1/shop-payments/status"): "status", ("POST", "/v1/shop-payments/expire"): "expire",
                ("GET", "/v1/shop-payments/availability"): "availability"}[method, route]
        self.calls.append((name, body if method == "POST" else query, timeout))
        failure = self.fail.get(name)
        if isinstance(failure, BaseException):
            raise failure
        if failure:
            return failure[0], {"code": failure[1]}
        return getattr(self, f"_{name}")(body, query)

    def _create(self, body, query):
        ref = body["payment_ref"]
        if ref not in self.payments:
            self.payments[ref] = self.entry(ref, status="open", amount=body["amount"], label=body["label"])
        return 200, dict(self.payments[ref])

    def _status(self, body, query):
        row = self.payments.get(body["payment_ref"])
        return (200, dict(row)) if row else (404, {"code": "not_found"})

    def _expire(self, body, query):
        row = self.payments.get(body["payment_ref"])
        if row and row["status"] == "open":
            row.update(status="expired", url=None)
        return self._status(body, query)

    def _list(self, body, query):
        if self.pages is None:
            return 200, {"payments": list(self.payments.values()), "next": None}
        page = self.pages.pop(0)
        if isinstance(page, BaseException):
            raise page
        return 200, page

    def _availability(self, body, query):
        return 200, {"state": self.availability}
