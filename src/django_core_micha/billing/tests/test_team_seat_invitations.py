"""The team invitation mail, and what a pending invitation does not give."""
import json
import logging

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, RequestFactory, override_settings

from django_core_micha.billing import operator, seat_invitations
from django_core_micha.billing.services import access_state
from django_core_micha.billing.team_service import invite, withdraw, withdraw_by_address
from django_core_micha.billing.tests.purchase_support import (
    PREFIX, TEAM_CATALOGUE, setup_central, use_billing_urls,
)
from django_core_micha.billing.tests.team_support import invitation_to, join, paid_team, person

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache_and_inline_mail(monkeypatch):
    cache.clear()
    monkeypatch.setattr(seat_invitations, "_run_detached", lambda fn: fn())
    yield
    cache.clear()


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


@pytest.fixture
def team(central):
    return paid_team(central, person("payer"))


def make_user(email, **extra):
    return get_user_model().objects.create_user(username=email, email=email, password="x", **extra)


def test_the_mail_is_sent_only_after_the_commit_and_in_both_languages(team, django_capture_on_commit_callbacks):
    target = person("late")
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        invite(team, team.payer, target.email)
        assert mail.outbox == []
    assert mail.outbox == []
    for callback in callbacks:
        callback()
    [message] = mail.outbox
    assert message.to == [target.email]
    assert message.subject == "Einladung zu einem Team-Paket / Invitation to a team package"
    assert "Team-Paket eingeladen" in message.body and "invited to a team package" in message.body


def test_mail_cooldown_allows_one_mail_per_team_and_address(central, team, django_capture_on_commit_callbacks):
    target = person("cool")
    for _ in range(3):
        with django_capture_on_commit_callbacks(execute=True):
            invite(team, team.payer, target.email)
        withdraw(team, team.payer, invitation_to(team, target).pk)
    assert len(mail.outbox) == 1
    cache.clear()
    with django_capture_on_commit_callbacks(execute=True):
        invite(team, team.payer, target.email)
    assert len(mail.outbox) == 2
    other = paid_team(central, person("other"), "team-2")
    with django_capture_on_commit_callbacks(execute=True):
        invite(other, other.payer, target.email)
    assert len(mail.outbox) == 3  # the cooldown is per team and address


def _invite_with_a_broken_mail_path(team, caplog, capture):
    target = person("fail")
    with caplog.at_level(logging.ERROR), capture(execute=True):
        assert invite(team, team.payer, target.email) == {"status": "invited"}
    assert mail.outbox == []
    assert invitation_to(team, target)
    assert "team seat invitation mail failed" in caplog.text


def _fail(*args, **kwargs):
    raise RuntimeError("down")


def test_a_broken_mail_cache_is_logged_and_keeps_the_invitation(team, monkeypatch, caplog,
                                                                django_capture_on_commit_callbacks):
    monkeypatch.setattr(seat_invitations.cache, "get", _fail)
    _invite_with_a_broken_mail_path(team, caplog, django_capture_on_commit_callbacks)


def test_a_mail_that_cannot_be_sent_is_logged_and_keeps_the_invitation(team, monkeypatch, caplog,
                                                                       django_capture_on_commit_callbacks):
    seen = {}

    def send(*args, **kwargs):
        seen.update(kwargs)
        _fail()

    monkeypatch.setattr(seat_invitations, "send_mail", send)
    _invite_with_a_broken_mail_path(team, caplog, django_capture_on_commit_callbacks)
    assert seen["fail_silently"] is False


def test_an_app_that_sends_the_message_itself_gets_no_mail_from_the_core(team, django_capture_on_commit_callbacks):
    target = person("quiet")
    with django_capture_on_commit_callbacks(execute=True):
        for address in (target.email, "nobody@example.test"):
            assert invite(team, team.payer, address, app_sends_message=True) == {"status": "invited"}
    assert mail.outbox == []
    assert invitation_to(team, target)
    withdraw(team, team.payer, invitation_to(team, target).pk)
    with django_capture_on_commit_callbacks(execute=True):
        invite(team, team.payer, target.email)
    assert len(mail.outbox) == 1  # the silent invitation started no cooldown


def test_the_http_api_cannot_suppress_the_mail(team, settings, django_capture_on_commit_callbacks):
    use_billing_urls(settings)
    target = person("loud")
    client = Client()
    client.force_login(team.payer)
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(f"{PREFIX}team/invitations/?app_sends_message=true",
                               data=json.dumps({"email": target.email, "app_sends_message": True}),
                               content_type="application/json")
    assert response.status_code == 202
    [message] = mail.outbox
    assert message.to == [target.email]


def test_the_app_ends_a_pending_invitation_by_its_address(central, team):
    target, member = person("reserved"), person("member")
    join(team, member)
    other = paid_team(central, person("other"), "team-2")
    invite(team, team.payer, target.email)
    invite(other, other.payer, target.email)

    assert withdraw_by_address(member, target.email) is False  # a member is not the payer
    assert withdraw_by_address(team.payer, f"  {target.email.upper()} ") is True
    assert team.invitations.get(email=target.email).status == "withdrawn"
    assert invitation_to(other, target)
    for address in (target.email, "nobody@example.test", "no address", None):
        assert withdraw_by_address(team.payer, address) is False


def test_a_pending_invitation_grants_no_access_and_does_not_look_ended(team):
    target = person("pending")
    invite(team, team.payer, target.email)
    state = access_state(target)
    assert state.status == "read_only" and state.source != "team" and state.ends_at is None
    withdraw(team, team.payer, invitation_to(team, target).pk)
    state = access_state(target)
    assert state.status == "read_only" and state.source != "team" and state.ends_at is None


def test_run_detached_runs_the_function_in_a_daemon_thread(monkeypatch):
    monkeypatch.undo()  # the autouse fixture inlines _run_detached; this test needs the real one
    import threading
    seen = {}
    done = threading.Event()

    def record():
        seen["thread"] = threading.current_thread()
        done.set()

    seat_invitations._run_detached(record)
    assert done.wait(5)
    assert seen["thread"] is not threading.main_thread() and seen["thread"].daemon is True


def test_payer_name_falls_back_to_email_then_username():
    named = make_user("named@example.test", first_name=" ", last_name=" ")
    assert seat_invitations.payer_name(named) == "named@example.test"
    nameless = get_user_model().objects.create_user(username="only-username", email="", password="x")
    assert seat_invitations.payer_name(nameless) == "only-username"


@override_settings(SECURITY_DEFAULT_LEVEL="basic", SECURITY_LEVELS=("basic", "strong"), INVITE_MIN_ROLE_LEVEL=2,
                   AUTH_POLICY_WRITE_MIN_ROLE_LEVEL=3, INVITE_ADMIN_ROLES=(), ROLE_DEFINITIONS={"user": {"level": 1}}, DEFAULT_ROLE_CODE="user")
def test_operator_accounts_show_no_team_for_a_pending_invitation(team):
    admin = make_user("op-admin@example.test", is_staff=True, is_superuser=True)
    pending = person("op-pending"); active = person("op-active")
    invite(team, team.payer, pending.email)
    join(team, active)
    request = RequestFactory().get("/operator/accounts/?page_size=100")
    request.user = admin
    request.session = {"auth_level": "strong"}
    rows = {r["user_id"]: r for r in json.loads(operator.accounts(request).content)["results"]}
    assert rows[pending.pk]["plan_key"] is None and rows[pending.pk]["access"]["source"] != "team"
    assert rows[active.pk]["plan_key"] == "team" and rows[active.pk]["access"]["source"] == "team"
