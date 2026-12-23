import io
import urllib.error
from io import BytesIO

import pytest
from django.test import override_settings

from django_core_micha.ai_policy.transport import EnrollmentTransport


@override_settings(
    DCM_AI_POLICY_BASE_URL="https://example.test",
    DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="test-credential",
)
def test_config_request_includes_expected_headers():
    class CapturingOpener:
        def __init__(self):
            self.requests = []

        def open(self, request, timeout):
            self.requests.append(request)
            return BytesIO(b"{}")

    opener = CapturingOpener()
    EnrollmentTransport(opener=opener).get_config()

    (request,) = opener.requests
    assert request.get_header("User-agent") == "django-core-micha/ai-policy"
    assert request.get_header("Authorization") == "Bearer test-credential"
    assert request.get_header("Accept") == "application/json"
    assert request.get_method() == "GET"
    assert request.get_header("Content-type") is None


@pytest.mark.parametrize("status", [404, 500, 302])
@override_settings(
    DCM_AI_POLICY_BASE_URL="https://example.test",
    DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="test-credential",
)
def test_http_errors_are_generic_transport_errors_without_the_credential_or_url(status):
    class Opener:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, status, "synthetic", {}, io.BytesIO(b"{}"))

    with pytest.raises(RuntimeError) as exc:
        EnrollmentTransport(opener=Opener()).get_config()
    assert str(exc.value) == "policy_transport_error"
    assert "test-credential" not in str(exc.value) and "example.test" not in str(exc.value)


@pytest.mark.parametrize("content,code", [
    (b'{"code": "invalid_report"}', "invalid_report"),
    (b'{"code": "Not an identifier"}', "http_error"),
    (b'{"code": "' + b"a" * 5000 + b'"}', "http_error"),
])
@override_settings(
    DCM_AI_POLICY_BASE_URL="https://example.test",
    DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="test-credential",
)
def test_a_refusal_names_its_status_and_only_a_short_identifier(content, code):
    class Opener:
        def open(self, request, timeout):
            raise urllib.error.HTTPError(request.full_url, 400, "synthetic", {}, io.BytesIO(content))

    with pytest.raises(RuntimeError) as exc:
        EnrollmentTransport(opener=Opener()).put_ai_usage("2026-12", [])
    assert (exc.value.status, exc.value.code) == (400, code)


@override_settings(
    DCM_AI_POLICY_BASE_URL="https://example.test",
    DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="test-credential",
)
def test_an_oversized_usage_report_is_not_sent():
    class Opener:
        def open(self, request, timeout):
            pytest.fail("sent")

    with pytest.raises(RuntimeError, match="policy_request_too_large"):
        EnrollmentTransport(opener=Opener()).put_ai_usage("2026-12", ["x" * 1024] * 2048)
