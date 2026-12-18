from io import BytesIO

from django.test import override_settings

from django_core_micha.ai_policy.transport import EnrollmentTransport


@override_settings(
    DCM_AI_POLICY_BASE_URL="https://example.test",
    DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="test-credential",
)
def test_enrollment_requests_include_expected_headers():
    class CapturingOpener:
        def __init__(self):
            self.requests = []

        def open(self, request, timeout):
            self.requests.append(request)
            return BytesIO(b"{}")

    opener = CapturingOpener()
    transport = EnrollmentTransport(opener=opener)
    transport.get()
    transport.applied(1)

    get_request, post_request = opener.requests
    for request in opener.requests:
        assert request.get_header("User-agent") == "django-core-micha/ai-policy"
        assert request.get_header("Authorization") == "Bearer test-credential"
        assert request.get_header("Accept") == "application/json"
    assert get_request.get_method() == "GET"
    assert get_request.get_header("Content-type") is None
    assert post_request.get_method() == "POST"
    assert post_request.get_header("Content-type") == "application/json"


def test_policy_get_advertises_access_and_operator_route_versions():
    class Opener:
        def __init__(self):
            self.requests = []
        def open(self, request, timeout):
            self.requests.append(request)
            return BytesIO(b"{}")
    opener = Opener()
    with override_settings(DCM_AI_POLICY_BASE_URL="https://example.test", DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="secret"):
        EnrollmentTransport(opener=opener).get()
    assert opener.requests[0].get_header("X-dcm-access-contract-versions") == "1,2"
    assert opener.requests[0].get_header("X-dcm-operator-route-versions") == "1,2"


def test_versioned_wire_fields_and_legacy_ack():
    import json
    class Opener:
        def __init__(self):
            self.requests = []
        def open(self, request, timeout):
            self.requests.append(request)
            return BytesIO(b"{}")
    opener = Opener()
    with override_settings(DCM_AI_POLICY_BASE_URL="https://example.test", DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="secret"):
        transport = EnrollmentTransport(opener=opener)
        transport.get()
        transport.applied(4294967299, operator_contract_version=1, masking_revision=3)
        transport.applied(4)
    assert opener.requests[0].get_header("X-dcm-operator-route-versions") == "1,2"
    assert json.loads(opener.requests[1].data) == {"revision": 4294967299, "operator_contract_version": 1, "masking_revision": 3}
    assert json.loads(opener.requests[2].data) == {"revision": 4}
