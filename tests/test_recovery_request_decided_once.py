"""A decision about a recovery request stands: only a pending request can be decided, once."""
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.cache import SessionStore
from django.core import mail
from django.db import connection, transaction
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient

from django_core_micha.auth import services
from django_core_micha.auth.recovery import RecoveryRequest
from django_core_micha.auth.throttles import (
    CoreAnonRateThrottle,
    CoreScopedRateThrottle,
    PerEmailScopedRateThrottle,
)

pytestmark = pytest.mark.django_db

LIST_URL = "/api/support/recovery-requests/"
LEVEL_HEADER = "HTTP_X_TEST_AUTH_LEVEL"
PASSWORD = "x-test-password"
CODE = "Auth.RECOVERY_REQUEST_ALREADY_DECIDED"
Status = RecoveryRequest.Status


SESSIONS = []


class _SessionLevelMiddleware:
    """The test settings have no session app: give each request a session store.

    The level named by a header is stored in it; the store is kept in ``SESSIONS``
    so a test can inspect what the route wrote into it (the sign-in).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        session = SessionStore()
        level = request.META.get(LEVEL_HEADER)
        if level:
            session["auth_level"] = level
        request.session = session
        SESSIONS.append(session)
        return self.get_response(request)


@pytest.fixture(autouse=True)
def _settings(settings, monkeypatch):
    # The test settings carry no rates for the sign-in route; give it generous ones.
    rates = {"anon": "1000/hour", "recovery_login": "1000/hour", "email_recovery_login": "1000/hour"}
    for throttle_class in (CoreAnonRateThrottle, CoreScopedRateThrottle, PerEmailScopedRateThrottle):
        monkeypatch.setattr(throttle_class, "THROTTLE_RATES", rates)
    settings.ROOT_URLCONF = "tests.urls_social"
    settings.MIDDLEWARE = [
        "tests.test_recovery_request_decided_once._SessionLevelMiddleware",
        *settings.MIDDLEWARE,
    ]
    settings.SECURITY_LEVELS = {"basic": 0, "strong": 1}
    settings.SECURITY_DEFAULT_LEVEL = "strong"
    settings.ROLE_DEFINITIONS = {
        "user": {"level": 1, "label": "User"},
        "admin": {"level": 3, "label": "Admin"},
    }
    settings.ENV_TYPE = "production"  # the mail really goes out
    settings.DEFAULT_FROM_EMAIL = "noreply@example.com"


def _person(name, support=False):
    user = get_user_model().objects.create_user(
        username=name, email=f"{name}@example.com", password=PASSWORD
    )
    user.profile = SimpleNamespace(role="user", is_support_agent=support)
    return user


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    client.defaults[LEVEL_HEADER] = "strong"
    return client


def _snapshot(rr):
    return RecoveryRequest.objects.filter(pk=rr.pk).values().get()


def _service_request(user):
    request = RequestFactory().post("/")
    request.user = user
    return request


def _login(rr, owner):
    """Sign in with the link through the real route; return the response and the session it used."""
    SESSIONS.clear()
    response = APIClient().post(
        f"{LIST_URL}recovery-login/",
        {"token": rr.token, "email": owner.email, "password": PASSWORD},
        format="json",
    )
    return response, SESSIONS[-1]


@pytest.mark.parametrize("state", [Status.APPROVED, Status.REJECTED, Status.COMPLETED, Status.EXPIRED])
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_a_decided_request_is_refused_and_unchanged(state, action, django_capture_on_commit_callbacks):
    agent = _person("agent", support=True)
    owner = _person("locked-out")
    rr = RecoveryRequest.objects.create(user=owner, message="lost my phone")
    RecoveryRequest.objects.filter(pk=rr.pk).update(
        status=state,
        support_note="earlier note",
        resolved_by=agent,
        resolved_at=timezone.now() - timedelta(minutes=5),
        approved_at=timezone.now() - timedelta(minutes=6) if state == Status.APPROVED else None,
    )
    before = _snapshot(rr)

    with django_capture_on_commit_callbacks(execute=True):
        response = _client(agent).post(f"{LIST_URL}{rr.pk}/{action}/", {"support_note": "again"})

    assert response.status_code == 409
    assert response.json()["code"] == CODE
    assert response.json()["detail"]
    assert _snapshot(rr) == before
    assert mail.outbox == []


@pytest.mark.parametrize("state", [Status.REJECTED, Status.COMPLETED])
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_the_link_of_a_rejected_or_completed_request_signs_nobody_in(
    state, action, django_capture_on_commit_callbacks
):
    agent = _person("agent", support=True)
    owner = _person("locked-out")
    rr = RecoveryRequest.objects.create(user=owner)
    RecoveryRequest.objects.filter(pk=rr.pk).update(status=state)

    with django_capture_on_commit_callbacks(execute=True):
        _client(agent).post(f"{LIST_URL}{rr.pk}/{action}/")

    response, session = _login(rr, owner)
    assert response.status_code == 400
    assert response.json()["code"] == "Auth.RECOVERY_TOKEN_INVALID"
    assert "_auth_user_id" not in session
    assert _snapshot(rr)["status"] == state


@pytest.mark.parametrize(
    "first,second",
    [("approve", "approve"), ("approve", "reject"), ("reject", "approve"), ("reject", "reject")],
)
def test_of_two_simultaneous_decisions_one_counts(first, second, django_capture_on_commit_callbacks):
    agent = _person("agent", support=True)
    other = _person("other", support=True)
    owner = _person("locked-out")
    created = RecoveryRequest.objects.create(user=owner)
    # Both people read the request while it was pending.
    seen_by_agent = RecoveryRequest.objects.select_related("user").get(pk=created.pk)
    seen_by_other = RecoveryRequest.objects.select_related("user").get(pk=created.pk)
    decide = {"approve": services.approve_recovery_request, "reject": services.reject_recovery_request}
    final = {"approve": Status.APPROVED, "reject": Status.REJECTED}

    with django_capture_on_commit_callbacks(execute=True):
        decide[first](_service_request(agent), seen_by_agent, "first")
        with pytest.raises(services.RecoveryRequestAlreadyDecided):
            decide[second](_service_request(other), seen_by_other, "second")

    stored = _snapshot(created)
    assert stored["status"] == final[first]
    assert stored["support_note"] == "first"
    assert stored["resolved_by_id"] == agent.pk
    assert seen_by_other.status == Status.PENDING
    assert len(mail.outbox) == (1 if first == "approve" else 0)


def test_a_pending_request_older_than_a_link_lifetime_is_approved(
    settings, django_capture_on_commit_callbacks
):
    settings.RECOVERY_REQUEST_TTL_MINUTES = 15
    agent = _person("agent", support=True)
    owner = _person("locked-out")
    rr = RecoveryRequest.objects.create(user=owner)
    age = timedelta(minutes=settings.RECOVERY_REQUEST_TTL_MINUTES * 4)
    RecoveryRequest.objects.filter(pk=rr.pk).update(created_at=timezone.now() - age)
    assert RecoveryRequest.objects.get(pk=rr.pk).is_expired()

    with django_capture_on_commit_callbacks(execute=True):
        response = _client(agent).post(f"{LIST_URL}{rr.pk}/approve/", {"support_note": "ok"})

    assert response.status_code == 200
    stored = _snapshot(rr)
    assert stored["status"] == Status.APPROVED
    assert stored["approved_at"] is not None
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [owner.email]
    assert rr.token in mail.outbox[0].body
    response, session = _login(rr, owner)
    assert response.status_code == 200
    assert response.json()["code"] == "Auth.RECOVERY_LOGIN_OK"
    assert session["_auth_user_id"] == str(owner.pk)
    assert _snapshot(rr)["status"] == Status.COMPLETED


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("first,second", [("approve", "approve"), ("reject", "approve")])
def test_two_decisions_on_separate_connections_are_serialised(first, second):
    agent = _person("agent", support=True)
    other = _person("other", support=True)
    owner = _person("locked-out")
    created = RecoveryRequest.objects.create(user=owner)
    seen_by_agent = RecoveryRequest.objects.select_related("user").get(pk=created.pk)
    seen_by_other = RecoveryRequest.objects.select_related("user").get(pk=created.pk)
    decide = {"approve": services.approve_recovery_request, "reject": services.reject_recovery_request}
    outcome = []

    def second_decision():
        try:
            decide[second](_service_request(other), seen_by_other, "second")
            outcome.append(None)
        except Exception as error:  # reported to the main thread
            outcome.append(error)
        finally:
            connection.close()

    thread = threading.Thread(target=second_decision, daemon=True)
    try:
        with transaction.atomic():
            decide[first](_service_request(agent), seen_by_agent, "first")
            assert mail.outbox == []  # the decision is not committed yet
            thread.start()
            # Wait until the second connection is blocked on the row the first one holds.
            with connection.cursor() as cursor:
                for _ in range(200):
                    # PostgreSQL keeps one activity snapshot per transaction; drop it to see the waiter.
                    cursor.execute("SELECT pg_stat_clear_snapshot()")
                    cursor.execute(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                        "AND wait_event_type = 'Lock'"
                    )
                    if cursor.fetchone()[0]:
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail("the second decision never waited for the first one")
            assert outcome == []
    finally:
        thread.join(timeout=10)
    assert not thread.is_alive()

    assert len(outcome) == 1
    assert isinstance(outcome[0], services.RecoveryRequestAlreadyDecided)
    stored = _snapshot(created)
    assert stored["status"] == {"approve": Status.APPROVED, "reject": Status.REJECTED}[first]
    assert stored["support_note"] == "first"
    assert stored["resolved_by_id"] == agent.pk
    assert len(mail.outbox) == (1 if first == "approve" else 0)


def test_the_mail_waits_for_the_commit_and_a_rollback_sends_none(django_capture_on_commit_callbacks):
    agent = _person("agent", support=True)
    owner = _person("locked-out")
    rr = RecoveryRequest.objects.create(user=owner)
    seen = RecoveryRequest.objects.select_related("user").get(pk=rr.pk)

    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        with pytest.raises(RuntimeError):
            with transaction.atomic():
                services.approve_recovery_request(_service_request(agent), seen, "ok")
                assert mail.outbox == []  # decided, but not committed
                raise RuntimeError("a later step fails")

    assert callbacks == []
    assert _snapshot(rr)["status"] == Status.PENDING
    assert mail.outbox == []


@pytest.mark.parametrize("state", [Status.PENDING, Status.APPROVED, Status.REJECTED, Status.COMPLETED, Status.EXPIRED])
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_refusals_for_rights_and_own_request_come_first(state, action, django_capture_on_commit_callbacks):
    agent = _person("agent", support=True)
    outsider = _person("outsider")
    owner = _person("locked-out")
    someone_elses = RecoveryRequest.objects.create(user=owner)
    own = RecoveryRequest.objects.create(user=agent)
    RecoveryRequest.objects.filter(pk__in=[someone_elses.pk, own.pk]).update(status=state)
    before = (_snapshot(someone_elses), _snapshot(own))

    with django_capture_on_commit_callbacks(execute=True):
        no_rights = _client(outsider).post(f"{LIST_URL}{someone_elses.pk}/{action}/")
        own_request = _client(agent).post(f"{LIST_URL}{own.pk}/{action}/")

    assert no_rights.status_code == 403
    assert own_request.status_code == 403
    assert own_request.json()["code"] == "Auth.OWN_RECOVERY_REQUEST"
    assert (_snapshot(someone_elses), _snapshot(own)) == before
    assert mail.outbox == []
