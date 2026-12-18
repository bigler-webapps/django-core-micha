import json
import logging
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.test import RequestFactory, override_settings
from django.utils import timezone

from django_core_micha.billing import operator, seat_invitations, views
from django_core_micha.billing.models import TeamPackage, TeamSeat
from django_core_micha.billing.services import access_state

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache_and_inline_mail(monkeypatch):
    cache.clear()
    monkeypatch.setattr(seat_invitations, "_run_detached", lambda fn: fn())
    yield
    cache.clear()


def make_user(email, **extra):
    return get_user_model().objects.create_user(username=email, email=email, password="x", **extra)


def make_package(owner, seats=2, ends_in=3):
    now = timezone.now()
    return TeamPackage.objects.create(owner=owner, plan_key="team", seats=seats, starts_at=now - timedelta(days=1),
                                      ends_at=now + timedelta(days=ends_in), stripe_ref=f"inv-{owner.pk}-{seats}-{ends_in}")


def call(view, method, user, body=None, *args):
    factory = getattr(RequestFactory(), method)
    if method == "get":
        request = factory("/x/")
    else:
        request = factory("/x/", data=json.dumps(body or {}), content_type="application/json")
    request.user = user
    return view(request, *args)


def owner_call(method, owner, body=None):
    return call(views.team_seats, method, owner, body)


def test_owner_answer_is_identical_for_registered_unknown_and_unrelated_addresses(django_capture_on_commit_callbacks):
    owner = make_user("owner@example.test"); registered = make_user("known@example.test"); holder = make_user("held@example.test")
    pkg = make_package(owner)
    TeamSeat.objects.create(package=pkg, user=holder)
    answers = []
    with django_capture_on_commit_callbacks(execute=True):
        for email in ("known@example.test", "nobody@example.test", "held@example.test"):
            response = owner_call("post", owner, {"email": email})
            answers.append((response.status_code, response.content))
    assert len(set(answers)) == 1
    assert answers[0][0] == 202 and json.loads(answers[0][1]) == {"status": "invited"}
    assert TeamSeat.objects.filter(package=pkg, user=registered, state=TeamSeat.PENDING, active=False).count() == 1
    assert TeamSeat.objects.filter(package=pkg).count() == 2  # no row for the unknown address, none added for the holder
    assert [m.to for m in mail.outbox] == [["known@example.test"]]  # registered holder only, and only once
    assert mail.outbox[0].subject == "Einladung zu einem Team-Paket / Invitation to a team package"
    assert "Team-Paket eingeladen" in mail.outbox[0].body and "invited to a team package" in mail.outbox[0].body


def test_mail_is_not_sent_before_the_commit_callbacks_run(django_capture_on_commit_callbacks):
    owner = make_user("owner-late@example.test"); make_user("late@example.test"); make_package(owner)
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        assert owner_call("post", owner, {"email": "late@example.test"}).status_code == 202
        assert mail.outbox == []
    assert mail.outbox == []
    for callback in callbacks:
        callback()
    assert len(mail.outbox) == 1


def test_mail_cooldown_allows_one_mail_per_package_and_address(django_capture_on_commit_callbacks):
    owner = make_user("owner-cool@example.test"); target = make_user("cool@example.test"); pkg = make_package(owner)
    for _ in range(3):
        with django_capture_on_commit_callbacks(execute=True):
            assert owner_call("post", owner, {"email": target.email}).status_code == 202
        assert TeamSeat.objects.filter(package=pkg, user=target, state=TeamSeat.PENDING).count() == 1
        assert owner_call("delete", owner, {"email": target.email}).status_code == 200
        assert not TeamSeat.objects.filter(package=pkg, user=target).exists()
    assert len(mail.outbox) == 1
    cache.clear()
    with django_capture_on_commit_callbacks(execute=True):
        owner_call("post", owner, {"email": target.email})
    assert len(mail.outbox) == 2
    assert TeamSeat.objects.filter(package=pkg, user=target, state=TeamSeat.PENDING).count() == 1
    other_owner = make_user("owner-cool2@example.test"); other_pkg = make_package(other_owner)
    with django_capture_on_commit_callbacks(execute=True):
        assert owner_call("post", other_owner, {"email": target.email}).status_code == 202
    assert len(mail.outbox) == 3  # the cooldown is per package and address
    assert TeamSeat.objects.filter(package=other_pkg, user=target, state=TeamSeat.PENDING).count() == 1


def test_cache_failure_sends_no_mail_but_keeps_the_invitation(monkeypatch, caplog, django_capture_on_commit_callbacks):
    owner = make_user("owner-cachefail@example.test"); target = make_user("cachefail@example.test"); pkg = make_package(owner)

    def boom(*args, **kwargs):
        raise RuntimeError("cache down")

    monkeypatch.setattr(seat_invitations.cache, "get", boom)
    with caplog.at_level(logging.ERROR), django_capture_on_commit_callbacks(execute=True):
        assert owner_call("post", owner, {"email": target.email}).status_code == 202
    assert mail.outbox == []
    assert TeamSeat.objects.filter(package=pkg, user=target, state=TeamSeat.PENDING).count() == 1
    assert "team seat invitation mail failed" in caplog.text


def test_malformed_body_is_the_only_400_and_an_unknown_address_never_is():
    owner = make_user("owner-bad@example.test"); make_package(owner)
    assert owner_call("post", owner, {"email": "no-at-sign"}).status_code == 400
    assert owner_call("post", owner, {}).status_code == 400
    assert owner_call("post", owner, {"email": "ghost@example.test"}).status_code == 202
    assert owner_call("post", owner, {"user_id": 10**9}).status_code == 202


def test_reinvite_creates_no_second_row_and_no_second_mail(django_capture_on_commit_callbacks):
    owner = make_user("owner-re@example.test"); target = make_user("again@example.test"); pkg = make_package(owner)
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(3):
            assert owner_call("post", owner, {"email": "AGAIN@example.test"}).status_code == 202
    assert TeamSeat.objects.filter(package=pkg, user=target).count() == 1
    assert len(mail.outbox) == 1


def test_pending_invitation_is_not_billable_and_does_not_look_ended():
    owner = make_user("owner-bill@example.test"); target = make_user("pending@example.test"); pkg = make_package(owner, seats=1)
    owner_call("post", owner, {"email": target.email})
    seat = TeamSeat.objects.get(package=pkg, user=target)
    assert seat.state == TeamSeat.PENDING and seat.active is False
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


def test_owner_get_lists_active_seats_only():
    owner = make_user("owner-get@example.test"); holder = make_user("holder-get@example.test"); invited = make_user("invited-get@example.test")
    pkg = make_package(owner)
    TeamSeat.objects.create(package=pkg, user=holder)
    owner_call("post", owner, {"email": invited.email})
    assert json.loads(owner_call("get", owner).content) == {"seats": [{"user_id": holder.pk}]}


def test_owner_delete_gives_one_answer_and_cancels_a_pending_invitation():
    owner = make_user("owner-del@example.test"); invited = make_user("invited-del@example.test"); holder = make_user("holder-del@example.test")
    registered = make_user("plain-del@example.test"); pkg = make_package(owner)
    TeamSeat.objects.create(package=pkg, user=holder)
    owner_call("post", owner, {"email": invited.email})
    answers = {(r.status_code, r.content) for r in (owner_call("delete", owner, {"email": e}) for e in (
        invited.email, holder.email, registered.email, "ghost@example.test"))}
    assert len(answers) == 1
    status_code, content = answers.pop()
    assert status_code == 200 and json.loads(content) == {"status": "removed"}
    assert not TeamSeat.objects.filter(package=pkg, user=invited).exists()
    seat = TeamSeat.objects.get(package=pkg, user=holder)
    assert seat.active is False and seat.removed_at is not None


def test_holder_lists_only_own_pending_invitations_without_other_holders(monkeypatch):
    monkeypatch.setattr(views, "_plan_names", lambda: {"team": "Team"})
    owner = make_user("owner-list@example.test", first_name="Olga", last_name="Owner"); holder = make_user("list-holder@example.test")
    other = make_user("list-other@example.test"); pkg = make_package(owner)
    TeamSeat.objects.create(package=pkg, user=holder)
    owner_call("post", owner, {"email": other.email})
    own = json.loads(call(seat_invitations.invitations, "get", other).content)["invitations"]
    assert len(own) == 1 and own[0]["payer_name"] == "Olga Owner" and own[0]["plan_key"] == "team"
    assert set(own[0]) == {"id", "plan_key", "plan_name", "ends_at", "payer_name"}
    assert json.loads(call(seat_invitations.invitations, "get", holder).content) == {"invitations": []}
    assert call(seat_invitations.invitations, "get", AnonymousUser()).status_code == 401


def test_only_the_holder_can_accept_or_decline():
    owner = make_user("owner-who@example.test"); holder = make_user("who-holder@example.test"); stranger = make_user("who-stranger@example.test")
    pkg = make_package(owner)
    owner_call("post", owner, {"email": holder.email})
    seat = TeamSeat.objects.get(package=pkg, user=holder)
    for actor in (stranger, owner):
        assert call(seat_invitations.accept, "post", actor, None, seat.pk).status_code == 404
        assert call(seat_invitations.decline, "post", actor, None, seat.pk).status_code == 404
    assert call(seat_invitations.accept, "post", AnonymousUser(), None, seat.pk).status_code == 401
    seat.refresh_from_db()
    assert seat.state == TeamSeat.PENDING and seat.active is False
    assert call(seat_invitations.accept, "post", holder, None, seat.pk).status_code == 200
    seat.refresh_from_db()
    assert seat.state == TeamSeat.ACTIVE and seat.active is True
    assert access_state(holder).source == "team"
    assert call(seat_invitations.accept, "post", holder, None, seat.pk).status_code == 404  # no second activation
    assert call(seat_invitations.decline, "post", holder, None, seat.pk).status_code == 404


def test_accept_is_refused_when_the_package_is_full_or_ended():
    owner = make_user("owner-full@example.test"); holder = make_user("full-holder@example.test"); late = make_user("full-late@example.test")
    pkg = make_package(owner, seats=1)
    TeamSeat.objects.create(package=pkg, user=holder)
    owner_call("post", owner, {"email": late.email})  # the limit is not checked at invitation time
    seat = TeamSeat.objects.get(package=pkg, user=late)
    response = call(seat_invitations.accept, "post", late, None, seat.pk)
    assert response.status_code == 409 and json.loads(response.content)["detail"] == "seat_limit"
    TeamSeat.objects.filter(package=pkg, user=holder).update(active=False)
    TeamPackage.objects.filter(pk=pkg.pk).update(ends_at=timezone.now() - timedelta(minutes=1))
    response = call(seat_invitations.accept, "post", late, None, seat.pk)
    assert response.status_code == 409 and json.loads(response.content)["detail"] == "team_ended"
    seat.refresh_from_db()
    assert seat.state == TeamSeat.PENDING and seat.active is False


def test_decline_removes_the_invitation_and_a_later_reinvite_works():
    owner = make_user("owner-dec@example.test"); target = make_user("dec-target@example.test"); pkg = make_package(owner)
    owner_call("post", owner, {"email": target.email})
    seat = TeamSeat.objects.get(package=pkg, user=target)
    assert json.loads(call(seat_invitations.decline, "post", target, None, seat.pk).content) == {"status": "declined"}
    assert not TeamSeat.objects.filter(package=pkg, user=target).exists()
    owner_call("post", owner, {"email": target.email})
    assert TeamSeat.objects.filter(package=pkg, user=target, state=TeamSeat.PENDING).count() == 1


def test_mail_failure_is_logged_and_does_not_change_the_answer(monkeypatch, caplog, django_capture_on_commit_callbacks):
    owner = make_user("owner-fail@example.test"); make_user("fail-target@example.test"); make_package(owner)
    seen = {}

    def boom(*args, **kwargs):
        seen.update(kwargs)
        raise RuntimeError("smtp down")

    monkeypatch.setattr(seat_invitations, "send_mail", boom)
    with caplog.at_level(logging.ERROR), django_capture_on_commit_callbacks(execute=True):
        response = owner_call("post", owner, {"email": "fail-target@example.test"})
    assert response.status_code == 202 and json.loads(response.content) == {"status": "invited"}
    assert seen["fail_silently"] is False
    assert "team seat invitation mail failed" in caplog.text


def test_accept_with_an_existing_active_seat_is_refused_and_drops_the_pending_row():
    owner = make_user("owner-dup@example.test"); holder = make_user("dup-holder@example.test"); pkg = make_package(owner)
    TeamSeat.objects.create(package=pkg, user=holder)
    pending = TeamSeat.objects.create(package=pkg, user=holder, state=TeamSeat.PENDING, active=False)
    response = call(seat_invitations.accept, "post", holder, None, pending.pk)
    assert response.status_code == 409 and json.loads(response.content)["detail"] == "seat_exists"
    assert not TeamSeat.objects.filter(pk=pending.pk).exists()
    assert TeamSeat.objects.filter(package=pkg, user=holder, active=True).count() == 1


def test_invitations_omit_an_ended_package(monkeypatch):
    monkeypatch.setattr(views, "_plan_names", lambda: {"team": "Team"})
    owner = make_user("owner-endedlist@example.test"); target = make_user("endedlist@example.test")
    pkg = make_package(owner, ends_in=-1)
    TeamSeat.objects.create(package=pkg, user=target, state=TeamSeat.PENDING, active=False)
    assert json.loads(call(seat_invitations.invitations, "get", target).content) == {"invitations": []}


def test_holder_list_is_not_cacheable(monkeypatch):
    monkeypatch.setattr(views, "_plan_names", lambda: {"team": "Team"})
    response = call(seat_invitations.invitations, "get", make_user("nocache@example.test"))
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"


def test_invitation_on_a_not_yet_started_package_is_not_listed_and_cannot_be_accepted(monkeypatch):
    monkeypatch.setattr(views, "_plan_names", lambda: {"team": "Team"})
    owner = make_user("owner-future@example.test"); target = make_user("future@example.test"); pkg = make_package(owner)
    TeamPackage.objects.filter(pk=pkg.pk).update(starts_at=timezone.now() + timedelta(days=1))
    seat = TeamSeat.objects.create(package=pkg, user=target, state=TeamSeat.PENDING, active=False)
    assert json.loads(call(seat_invitations.invitations, "get", target).content) == {"invitations": []}
    response = call(seat_invitations.accept, "post", target, None, seat.pk)
    assert response.status_code == 409 and json.loads(response.content)["detail"] == "team_ended"
    seat.refresh_from_db()
    assert seat.state == TeamSeat.PENDING and seat.active is False


def test_reinvite_after_the_owner_deactivated_an_active_seat_creates_a_pending_invitation():
    owner = make_user("owner-readd@example.test"); target = make_user("readd@example.test"); pkg = make_package(owner)
    TeamSeat.objects.create(package=pkg, user=target)
    assert owner_call("delete", owner, {"email": target.email}).status_code == 200
    old = TeamSeat.objects.get(package=pkg, user=target)
    assert old.active is False and old.state == TeamSeat.ACTIVE
    assert owner_call("post", owner, {"email": target.email}).status_code == 202
    assert TeamSeat.objects.filter(package=pkg, user=target, state=TeamSeat.PENDING, active=False).count() == 1


def test_malformed_bodies_answer_400_through_the_view():
    owner = make_user("owner-mal@example.test"); make_package(owner)
    for body in (b"{not json", b"[]", b'{"email": 5}'):
        request = RequestFactory().post("/x/", data=body, content_type="application/json")
        request.user = owner
        assert views.team_seats(request).status_code == 400
    assert owner_call("post", owner, {"email": "ghost@example.test"}).status_code == 202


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


def test_find_target_ignores_inactive_and_ambiguous_accounts_and_rejects_bad_input():
    inactive = make_user("inactive@example.test", is_active=False)
    assert seat_invitations.find_target({"email": inactive.email}) is None
    assert seat_invitations.find_target({"user_id": inactive.pk}) is None
    User = get_user_model()
    User.objects.create_user(username="dup-a", email="Dup@example.test", password="x")
    User.objects.create_user(username="dup-b", email="dup@example.test", password="x")
    assert seat_invitations.find_target({"email": "DUP@example.test"}) is None
    with pytest.raises(ValueError):
        seat_invitations.find_target({"user_id": True})
    with pytest.raises(ValueError):
        seat_invitations.find_target({"email": "a" * 250 + "@x.test"})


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
