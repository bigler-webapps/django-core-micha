"""The team invitation mail, and the rules that still hold for legacy team seat rows."""
import json
import logging
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.test import RequestFactory, override_settings
from django.utils import timezone

from django_core_micha.billing import operator, seat_invitations
from django_core_micha.billing.models import TeamPackage, TeamSeat
from django_core_micha.billing.services import access_state
from django_core_micha.billing.team_service import invite, withdraw
from django_core_micha.billing.tests.purchase_support import TEAM_CATALOGUE, setup_central
from django_core_micha.billing.tests.team_support import invitation_to, paid_team, person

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


def make_package(owner, seats=2, ends_in=3):
    now = timezone.now()
    return TeamPackage.objects.create(owner=owner, plan_key="team", seats=seats, starts_at=now - timedelta(days=1),
                                      ends_at=now + timedelta(days=ends_in), stripe_ref=f"inv-{owner.pk}-{seats}-{ends_in}")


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


def test_pending_seat_is_not_billable_and_does_not_look_ended():
    owner = make_user("owner-bill@example.test"); target = make_user("pending@example.test"); pkg = make_package(owner, seats=1)
    seat = TeamSeat.objects.create(package=pkg, user=target, state=TeamSeat.PENDING, active=False)
    state = access_state(target)
    assert state.status == "read_only" and state.source != "team" and state.ends_at is None
    assert not TeamSeat.objects.filter(user=target, active=True).exists()
    TeamSeat.objects.filter(pk=seat.pk).update(removed_at=timezone.now())
    state = access_state(target)
    assert state.status == "read_only" and state.source != "team" and state.ends_at is None


def test_metering_seat_check_refuses_a_pending_holder_and_allows_an_active_one(monkeypatch):
    from django_core_micha.billing import team_billing
    owner = make_user("owner-meter@example.test"); pending = make_user("meter-pending@example.test")
    active = make_user("meter-active@example.test"); pkg = make_package(owner, seats=2)
    TeamSeat.objects.create(package=pkg, user=pending, state=TeamSeat.PENDING, active=False)
    TeamSeat.objects.create(package=pkg, user=active)
    monkeypatch.setattr(team_billing, "bound_package", lambda actor, context: (pkg, None))

    def outcome(actor):
        try:
            team_billing._access(actor, None)
        except team_billing.MeteringError as exc:
            return str(exc)
        except Exception:
            return "past_seat_check"  # the fixture package has no purchase attempt, so later steps fail
        return "allowed"

    assert outcome(pending) == "team_seat_required"
    assert outcome(active) != "team_seat_required"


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


def test_pending_row_constraints():
    owner = make_user("owner-con@example.test"); target = make_user("con-target@example.test"); pkg = make_package(owner)
    TeamSeat.objects.create(package=pkg, user=target, state=TeamSeat.PENDING, active=False)
    with pytest.raises(IntegrityError), transaction.atomic():
        TeamSeat.objects.create(package=pkg, user=target, state=TeamSeat.PENDING, active=False)
    other = make_user("con-other@example.test")
    with pytest.raises(IntegrityError), transaction.atomic():
        TeamSeat.objects.create(package=pkg, user=other, state="pending", active=True)


@override_settings(SECURITY_DEFAULT_LEVEL="basic", SECURITY_LEVELS=("basic", "strong"), INVITE_MIN_ROLE_LEVEL=2,
                   AUTH_POLICY_WRITE_MIN_ROLE_LEVEL=3, INVITE_ADMIN_ROLES=(), ROLE_DEFINITIONS={"user": {"level": 1}}, DEFAULT_ROLE_CODE="user")
def test_operator_accounts_show_no_seat_for_a_pending_invitation():
    admin = make_user("op-admin@example.test", is_staff=True, is_superuser=True)
    pending = make_user("op-pending@example.test"); active = make_user("op-active@example.test")
    pkg = make_package(admin)
    TeamSeat.objects.create(package=pkg, user=pending, state=TeamSeat.PENDING, active=False)
    TeamSeat.objects.create(package=pkg, user=active)
    request = RequestFactory().get("/operator/accounts/?page_size=100")
    request.user = admin
    request.session = {"auth_level": "strong"}
    rows = {r["user_id"]: r for r in json.loads(operator.accounts(request).content)["results"]}
    assert rows[pending.pk]["plan_key"] is None and rows[pending.pk]["access"]["source"] != "team"
    assert rows[active.pk]["plan_key"] == "team" and rows[active.pk]["access"]["source"] == "team"


def test_rows_created_without_a_state_are_active_seats_and_the_migration_keeps_them_active():
    owner = make_user("owner-mig@example.test"); member = make_user("mig-member@example.test"); pkg = make_package(owner)
    seat = TeamSeat.objects.create(package=pkg, user=member)  # what a consumer endpoint or pre-existing data looks like
    assert seat.state == TeamSeat.ACTIVE and seat.active is True
    assert TeamSeat._meta.get_field("state").default == "active"
    loader = MigrationLoader(connection)
    migration = loader.get_migration("dcm_billing", "0025_team_seat_invitations")
    assert ("dcm_billing", "0024_token_debit_sources") in migration.dependencies
    field = loader.project_state(("dcm_billing", "0025_team_seat_invitations")).models["dcm_billing", "teamseat"].fields["state"]
    assert field.default == "active" and field.max_length == 8
