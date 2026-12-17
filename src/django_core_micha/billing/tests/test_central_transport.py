import io
import json
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from django_core_micha.ai_policy.transport import CostPolicyMissing, EnrollmentTransport
from django_core_micha.billing.central_payments import CentralPaymentClient, CentralUnavailable, _http_transport


@pytest.fixture
def server():
    servers = []
    def start(status=200, location=None):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.server.requests.append((self.path, self.headers.get("Authorization")))
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.end_headers()
                self.wfile.write(json.dumps({}).encode())
            def log_message(self, *args):
                pass
        instance = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        instance.requests = []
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
    settings.BCO_PAYMENTS_TOKEN = "synthetic"
    with pytest.raises(CentralUnavailable):
        _http_transport("POST", "/v1/checkouts", {}, {}, 2)


def test_public_http_requires_tls(settings):
    settings.BCO_PAYMENTS_URL = "http://bco.example.com"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    settings.BCO_PAYMENTS_TOKEN = "synthetic"
    with pytest.raises(CentralUnavailable, match="requires TLS"):
        _http_transport("POST", "/v1/checkouts", {}, {}, 2)


def test_loopback_and_redirect_never_leaks_token(settings, monkeypatch, server):
    from django_core_micha.billing import central_payments
    target, target_url = server()
    source, source_url = server(302, target_url + "/target")
    settings.BCO_PAYMENTS_URL = source_url
    settings.BCO_PAYMENTS_ENVIRONMENT = "local"
    settings.BCO_PAYMENTS_TOKEN = "synthetic"
    monkeypatch.setattr(central_payments, "_transport", _http_transport)
    with pytest.raises(CentralUnavailable):
        CentralPaymentClient("sample").create_checkout({})
    assert source.requests == [("/v1/checkouts", "Bearer synthetic")]
    assert target.requests == []
    settings.BCO_PAYMENTS_URL = target_url
    assert CentralPaymentClient("sample").create_checkout({}) == {}
    assert target.requests == [("/v1/checkouts", "Bearer synthetic")]


CREDENTIAL = "synthetic-enrollment-credential"
BASE_URL = "https://bco.example.com"


class _ErrorOpener:
    """Injected opener that answers every request with an HTTPError carrying a body."""

    def __init__(self, status, body):
        self.status, self.body, self.error = status, body, None

    def open(self, request, timeout=None):
        self.error = urllib.error.HTTPError(
            request.full_url, self.status, "synthetic", {}, io.BytesIO(self.body))
        raise self.error


def _body(payload):
    return json.dumps(payload).encode()


def _policy_transport(settings, status, body):
    settings.DCM_AI_POLICY_BASE_URL = BASE_URL
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = CREDENTIAL
    opener = _ErrorOpener(status, body)
    return EnrollmentTransport(opener=opener), opener


def test_cost_policy_missing_is_a_runtime_error():
    assert issubclass(CostPolicyMissing, RuntimeError)


def test_404_cost_policy_missing_raises_dedicated_exception(settings):
    transport, opener = _policy_transport(settings, 404, _body({"code": "cost_policy_missing"}))
    with pytest.raises(CostPolicyMissing) as exc:
        transport.get()
    assert str(exc.value) == "cost_policy_missing"
    assert exc.value.__cause__ is None and exc.value.__suppress_context__
    assert CREDENTIAL not in str(exc.value) and BASE_URL not in str(exc.value)
    assert opener.error.fp.closed


@pytest.mark.parametrize("status,body", [
    (404, _body({"code": "something_else"})),
    (404, _body({"detail": "not found"})),
    (404, _body({"code": "cost_policy_missing_x"})),
    (404, _body({"code": ["cost_policy_missing"]})),
    (404, b"<html>not found</html>"),
    (404, b""),
    (404, _body(["cost_policy_missing"])),
    (404, _body("cost_policy_missing")),
    (404, _body({"code": "cost_policy_missing", "pad": "x" * 4100})),
    (409, _body({"code": "cost_policy_missing"})),
    (500, _body({"code": "cost_policy_missing"})),
    (500, b"boom"),
    (302, _body({"code": "cost_policy_missing"})),
])
def test_other_http_errors_stay_generic_transport_errors(settings, status, body):
    transport, opener = _policy_transport(settings, status, body)
    with pytest.raises(RuntimeError) as exc:
        transport.get()
    assert not isinstance(exc.value, CostPolicyMissing)
    assert str(exc.value) == "policy_transport_error"
    assert CREDENTIAL not in str(exc.value) and BASE_URL not in str(exc.value)
    assert exc.value.__cause__ is opener.error
    assert opener.error.fp.closed


def _padded_body(size):
    head = json.dumps({"code": "cost_policy_missing", "pad": ""}).encode()
    body = json.dumps({"code": "cost_policy_missing", "pad": "x" * (size - len(head))}).encode()
    assert len(body) == size
    return body


def test_error_body_cap_boundary_is_4096_bytes(settings):
    transport, _ = _policy_transport(settings, 404, _padded_body(4096))
    with pytest.raises(CostPolicyMissing):
        transport.get()
    transport, _ = _policy_transport(settings, 404, _padded_body(4097))
    with pytest.raises(RuntimeError) as exc:
        transport.get()
    assert not isinstance(exc.value, CostPolicyMissing)
    assert str(exc.value) == "policy_transport_error"


def test_error_body_read_failure_is_a_generic_transport_error(settings):
    class BrokenBody(io.BytesIO):
        def read(self, *args):
            raise OSError("private-read-detail")

    settings.DCM_AI_POLICY_BASE_URL = BASE_URL
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = CREDENTIAL

    class Opener:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 404, "synthetic", {}, BrokenBody())

    with pytest.raises(RuntimeError) as exc:
        EnrollmentTransport(opener=Opener()).get()
    assert not isinstance(exc.value, CostPolicyMissing)
    assert str(exc.value) == "policy_transport_error"
