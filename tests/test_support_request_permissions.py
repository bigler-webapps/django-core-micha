"""One rule for who sees and decides recovery requests, through the real routes."""
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from django_core_micha.auth.permissions import (
    IsAssignedSupportOrAdmin,
    IsSupportAgent,
    can_view_support,
)
from django_core_micha.auth.recovery import RecoveryRequest
from django_core_micha.auth.serializers import BaseUserSerializer

pytestmark = pytest.mark.django_db

LIST_URL = "/api/support/recovery-requests/"
LEVEL_HEADER = "HTTP_X_TEST_AUTH_LEVEL"


class _SessionLevelMiddleware:
    """The test settings have no session app: give each request the level named by a header."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        level = request.META.get(LEVEL_HEADER)
        request.session = {"auth_level": level} if level else {}
        return self.get_response(request)


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.ROOT_URLCONF = "tests.urls_social"
    settings.MIDDLEWARE = [
        "tests.test_support_request_permissions._SessionLevelMiddleware",
        *settings.MIDDLEWARE,
    ]
    settings.SECURITY_LEVELS = {"basic": 0, "strong": 1}
    settings.SECURITY_DEFAULT_LEVEL = "strong"
    settings.SECURITY_ENFORCE_STRONG_AUTH = True  # administrators need the strong level
    settings.ROLE_DEFINITIONS = {
        "user": {"level": 1, "label": "User"},
        "manager": {"level": 2, "label": "Manager"},
        "admin": {"level": 3, "label": "Admin"},
    }
    settings.ENV_TYPE = "local"  # the recovery mail is only logged


# kind -> (role, is_support_agent, is_superuser, session level, may see and decide)
PEOPLE = {
    "support_low_role": ("user", True, False, "strong", True),
    "support_basic_session": ("user", True, False, "basic", True),
    "admin_no_support": ("admin", False, False, "strong", True),
    "superuser": ("user", False, True, "strong", True),
    "neither": ("user", False, False, "strong", False),
    "below_level": ("manager", False, False, "strong", False),
    "admin_under_policy": ("admin", False, False, "basic", False),
    "admin_support_under_policy": ("admin", True, False, "basic", False),
    "superuser_under_policy": ("user", False, True, "basic", False),
}


def _make_user(kind):
    role, is_support, is_superuser, _level, _allowed = PEOPLE[kind]
    user = get_user_model().objects.create_user(
        username=kind, email=f"{kind}@example.com", password="x-test-password"
    )
    user.is_superuser = is_superuser
    user.save()
    user.profile = SimpleNamespace(role=role, is_support_agent=is_support)
    return user


def _client(kind, user):
    client = APIClient()
    client.force_authenticate(user=user)
    client.defaults[LEVEL_HEADER] = PEOPLE[kind][3]
    return client


def _pending_request_of_someone_else():
    owner = get_user_model().objects.create_user(
        username="locked-out", email="locked-out@example.com", password="x-test-password"
    )
    return RecoveryRequest.objects.create(user=owner, message="lost my phone")


def _flag(kind, user):
    request = APIRequestFactory().get("/")
    request.session = {"auth_level": PEOPLE[kind][3]}
    force_authenticate(request, user=user)
    request.user = user
    serializer = BaseUserSerializer(context={"request": request})
    return serializer.get_ui_permissions(user)["can_view_support"]


def _listed_ids(response):
    data = response.json()
    entries = data["results"] if isinstance(data, dict) else data
    return [entry["id"] for entry in entries]


def _status(rr):
    rr.refresh_from_db()
    return rr.status


@pytest.mark.parametrize("kind", list(PEOPLE))
def test_list_and_retrieve_follow_the_flag(kind):
    user = _make_user(kind)
    rr = _pending_request_of_someone_else()
    allowed = PEOPLE[kind][4]
    client = _client(kind, user)

    listed = client.get(LIST_URL)
    detail = client.get(f"{LIST_URL}{rr.pk}/")

    assert listed.status_code == (200 if allowed else 403)
    assert detail.status_code == (200 if allowed else 403)
    assert _flag(kind, user) is allowed
    if allowed:
        assert str(rr.pk) in _listed_ids(listed)
    for response in (listed, detail):
        assert rr.token not in response.content.decode()
        assert '"token"' not in response.content.decode()


@pytest.mark.parametrize("kind", list(PEOPLE))
@pytest.mark.parametrize("action,new_status", [("approve", "approved"), ("reject", "rejected")])
def test_decision_follows_the_same_rule(kind, action, new_status):
    user = _make_user(kind)
    rr = _pending_request_of_someone_else()
    allowed = PEOPLE[kind][4]

    response = _client(kind, user).post(f"{LIST_URL}{rr.pk}/{action}/", {"support_note": "ok"})

    assert response.status_code == (200 if allowed else 403)
    assert _status(rr) == (new_status if allowed else "pending")
    assert rr.token not in response.content.decode()


def test_anonymous_caller_is_refused():
    rr = _pending_request_of_someone_else()
    client = APIClient()

    assert client.get(LIST_URL).status_code in (401, 403)
    assert client.get(f"{LIST_URL}{rr.pk}/").status_code in (401, 403)
    assert client.post(f"{LIST_URL}{rr.pk}/approve/").status_code in (401, 403)
    assert client.post(f"{LIST_URL}{rr.pk}/reject/").status_code in (401, 403)
    assert _status(rr) == "pending"


@pytest.mark.parametrize("kind", ["support_low_role", "admin_no_support", "superuser"])
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_nobody_decides_the_own_request(kind, action):
    user = _make_user(kind)
    own = RecoveryRequest.objects.create(user=user, message="my own")
    client = _client(kind, user)

    response = client.post(f"{LIST_URL}{own.pk}/{action}/")

    assert response.status_code == 403
    assert response.json()["code"] == "Auth.OWN_RECOVERY_REQUEST"
    assert "another person" in response.json()["detail"].lower()
    assert own.token not in response.content.decode()
    assert _status(own) == "pending"
    seen = client.get(f"{LIST_URL}{own.pk}/")
    assert seen.status_code == 200
    assert own.token not in seen.content.decode()
    listed = client.get(LIST_URL)
    assert str(own.pk) in _listed_ids(listed)
    assert own.token not in listed.content.decode()


@pytest.mark.parametrize("permission", [IsSupportAgent])
def test_a_call_without_a_request_is_refused(permission):
    user = _make_user("superuser")

    assert can_view_support(user) is False
    assert permission().has_permission(None, None) is False
    assert permission().has_object_permission(None, None, None) is False


def test_assigned_support_or_admin_stays_the_rule_for_managing_support_agents():
    def _request(kind):
        user = _make_user(kind)
        request = APIRequestFactory().get("/")
        request.session = {"auth_level": PEOPLE[kind][3]}
        force_authenticate(request, user=user)
        request.user = user
        return request

    permission = IsAssignedSupportOrAdmin()
    support = _request("support_low_role")
    admin = _request("admin_no_support")

    assert permission.has_permission(support, None) is False
    assert permission.has_object_permission(support, None, None) is False
    assert permission.has_permission(admin, None) is True
    assert permission.has_object_permission(admin, None, None) is True
