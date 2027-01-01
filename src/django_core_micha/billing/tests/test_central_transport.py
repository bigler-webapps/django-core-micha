import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from django_core_micha.billing.central_payments import CentralPaymentClient, CentralUnavailable, _http_transport


@pytest.fixture
def server():
    servers = []
    def start(status=200, location=None):
        class Handler(BaseHTTPRequestHandler):
            def answer(self, body):
                self.server.requests.append((self.path, self.headers.get("Authorization")))
                self.server.client_names.append(self.headers.get("User-Agent"))
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())
            def do_POST(self):
                self.answer({})
            def do_GET(self):
                self.answer({"purchases": []})
            def log_message(self, *args):
                pass
        instance = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        instance.requests = []
        instance.client_names = []
        Thread(target=instance.serve_forever, daemon=True).start()
        servers.append(instance)
        return instance, f"http://localhost:{instance.server_port}"
    yield start
    for instance in servers:
        instance.shutdown()
        instance.server_close()


@pytest.mark.parametrize("url", ["http://bco.example.com", "ftp://localhost", "https://user:pass@localhost", "https://localhost?x=1", "https://localhost#fragment"])
def test_invalid_bases_refused(settings, url):
    settings.BCO_PAYMENTS_URL = url
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic"
    with pytest.raises(CentralUnavailable):
        _http_transport("POST", "/v1/checkouts", {}, {}, 2)


def test_public_http_requires_tls(settings):
    settings.BCO_PAYMENTS_URL = "http://bco.example.com"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic"
    with pytest.raises(CentralUnavailable, match="requires TLS"):
        _http_transport("POST", "/v1/checkouts", {}, {}, 2)


def test_loopback_and_redirect_never_leaks_token(settings, monkeypatch, server):
    from django_core_micha.billing import central_payments
    target, target_url = server()
    source, source_url = server(302, target_url + "/target")
    settings.BCO_PAYMENTS_URL = source_url
    settings.BCO_PAYMENTS_ENVIRONMENT = "local"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic"
    monkeypatch.setattr(central_payments, "_transport", _http_transport)
    with pytest.raises(CentralUnavailable):
        CentralPaymentClient("sample").create_checkout({})
    assert source.requests == [("/v1/checkouts", "Bearer synthetic")]
    assert target.requests == []
    settings.BCO_PAYMENTS_URL = target_url
    assert CentralPaymentClient("sample").create_checkout({}) == {}
    assert target.requests == [("/v1/checkouts", "Bearer synthetic")]


def test_requests_name_their_client_on_the_wire(settings, monkeypatch, server):
    from django_core_micha.billing import central_payments
    target, target_url = server()
    settings.BCO_PAYMENTS_URL = target_url
    settings.BCO_PAYMENTS_ENVIRONMENT = "local"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic"
    monkeypatch.setattr(central_payments, "_transport", _http_transport)
    client = CentralPaymentClient("sample")
    client.create_checkout({})
    client.list_purchases()
    assert target.requests == [("/v1/checkouts", "Bearer synthetic"), ("/v1/purchases/", "Bearer synthetic")]
    assert target.client_names == ["django-core-micha/billing"] * 2


def test_shop_payment_requests_on_the_wire(settings, monkeypatch, server):
    from django_core_micha.billing import central_payments
    target, target_url = server()
    settings.BCO_PAYMENTS_URL = target_url
    settings.BCO_PAYMENTS_ENVIRONMENT = "local"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic"
    monkeypatch.setattr(central_payments, "_transport", _http_transport)
    client = CentralPaymentClient("sample")
    client.create_shop_payment({})
    client.shop_payment_status("ref")
    client.expire_shop_payment("ref")
    client.list_shop_payments(updated_since="2027-01-01T10:00:00+00:00")
    client.list_shop_payments(updated_since="ignored", cursor="next page")
    client.shop_availability()
    assert [path for path, _ in target.requests] == [
        "/v1/shop-payments", "/v1/shop-payments/status", "/v1/shop-payments/expire",
        "/v1/shop-payments?updated_since=2027-01-01T10%3A00%3A00%2B00%3A00",
        "/v1/shop-payments?cursor=next+page", "/v1/shop-payments/availability"]
    assert target.client_names == ["django-core-micha/billing"] * 6
