"""A seat the payer gives in one step, the page's answers with ``DCM_BILLING_PROJECTS`` and the seat mails."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.db import connections
from django.test import Client

from django_core_micha.billing import seat_invitations
from django_core_micha.billing.services import access_state
from django_core_micha.billing.team_service import TeamError, give_seat, invite, leave, source_balance
from django_core_micha.billing.tests.purchase_support import (
    PREFIX, TEAM, TEAM_CATALOGUE, setup_central, stored_purchase, use_billing_urls,
)
from django_core_micha.billing.tests.team_support import join, paid_team, person, refusal

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache_and_inline_mail(monkeypatch):
    cache.clear()
    monkeypatch.setattr(seat_invitations, "_run_detached", lambda fn: fn())
    yield
    cache.clear()


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    use_billing_urls(settings)
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


@pytest.fixture
def team(central):
    return paid_team(central, person("payer"))


@pytest.fixture
def target(team, projects):
    """A member of the payer's projects without a seat."""
    user = person("target")
    projects.add_member(team.payer, user)
    projects.owned["p-payer"] = team.payer_id
    return user


def call(user, method, path, body=None):
    client = Client()
    client.force_login(user)
    options = {} if body is None else {"data": json.dumps(body), "content_type": "application/json"}
    response = getattr(client, method)(PREFIX + path, **options)
    return response.status_code, response.json()


def seat(payer, user_id):
    return call(payer, "post", "team/seats/", {"user_id": user_id})


def places(team):
    return team.members.count(), team.invitations.filter(status="pending").count()


def test_a_given_seat_is_valid_at_once_and_can_be_given_back(team, target):
    assert seat(team.payer, target.pk) == (200, {"status": "seated"})
    assert access_state(target).source == "team"
    assert source_balance(target, "p-payer")["source"] == "team_pool"
    assert seat(team.payer, target.pk) == (200, {"status": "seated"}) and places(team) == (1, 0)
    assert call(target, "post", "team/leave/") == (200, {"status": "left"})
    assert places(team) == (0, 0)


def test_only_a_member_of_the_payers_projects_gets_a_seat(team, target, projects, django_capture_on_commit_callbacks):
    stranger, invited = person("stranger"), person("invited")
    projects.add_invitation(team.payer, invited.email)
    with django_capture_on_commit_callbacks(execute=True):
        for user_id in (stranger.pk, invited.pk, team.payer_id, stranger.pk + 1000):
            assert seat(team.payer, user_id) == (404, {"detail": "not_project_member"})
    assert places(team) == (0, 0) and mail.outbox == []


@pytest.mark.parametrize("reason", [
    "seat_elsewhere", "pays_a_team", "unfinished_purchase", "no_account", "inactive", "no_address",
])
def test_whoever_could_lose_or_not_be_told_gets_none_and_every_reason_reads_alike(
        central, team, target, projects, reason, django_capture_on_commit_callbacks):
    user_id = target.pk
    if reason == "seat_elsewhere":
        join(paid_team(central, person("other"), "team-2"), target)
    elif reason == "pays_a_team":
        paid_team(central, target, "team-3")
    elif reason == "unfinished_purchase":
        stored_purchase(target, "open-1", kind="team_monthly", product_id=TEAM["id"], status="pending")
    elif reason == "inactive":
        get_user_model().objects.filter(pk=target.pk).update(is_active=False)
    elif reason == "no_address":
        get_user_model().objects.filter(pk=target.pk).update(email="")
    else:
        user_id = target.pk + 1000
        projects.listed[team.payer_id].append({"user_id": user_id, "email": None, "name": "Gone"})
    with django_capture_on_commit_callbacks(execute=True):
        assert seat(team.payer, user_id) == (409, {"detail": "cannot_take_seat"})
    assert places(team) == (0, 0) and mail.outbox == []


def test_only_the_payer_gives_seats(team, target):
    member, outsider = person("member"), person("outsider")
    join(team, member)
    for actor in (member, outsider, target):
        for user_id in (target.pk, target.pk + 1000, "broken"):
            assert seat(actor, user_id) == (403, {"detail": "not_team_payer"})
    assert seat(team.payer, str(target.pk)) == (400, {"detail": "invalid_user"})
    assert call(team.payer, "post", "team/seats/", {}) == (400, {"detail": "invalid_user"})
    assert places(team) == (1, 0)


def test_a_full_team_gives_no_seat_and_keeps_the_invitations(team, target, django_capture_on_commit_callbacks):
    join(team, person("first"))
    other = person("waiting")
    invite(team, team.payer, other.email)
    with django_capture_on_commit_callbacks(execute=True):
        assert seat(team.payer, target.pk) == (409, {"detail": "team_full"})
    assert places(team) == (1, 1) and mail.outbox == []


@pytest.mark.parametrize("address", ["verified", "named_by_the_app"])
def test_a_pending_invitation_of_the_person_holds_no_second_place(team, projects, address):
    target = person("target")
    named = "named@example.test" if address == "named_by_the_app" else None
    projects.add_member(team.payer, target, email=named)
    join(team, person("first"))
    invite(team, team.payer, named or target.email)
    assert places(team) == (1, 1)  # the payer, a member and the invitation: full
    give_seat(team, team.payer, target.pk)
    assert places(team) == (2, 0)


@pytest.mark.django_db(transaction=True)
def test_two_requests_for_the_last_seat_give_it_once(team, projects):
    join(team, person("first"))
    candidates = [person("one"), person("two")]
    for user in candidates:
        projects.add_member(team.payer, user)
    start = threading.Barrier(2)

    def give(user):
        try:
            start.wait(10)
            give_seat(team, team.payer, user.pk)
            return "seated"
        except TeamError as exc:
            return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(give, candidates))
    assert results == ["seated", "team_full"] and places(team) == (2, 0)


def test_one_seat_mail_per_payer_and_person_in_24_hours(team, target, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        give_seat(team, team.payer, target.pk)
        give_seat(team, team.payer, target.pk)
    [message] = mail.outbox
    assert message.to == [target.email]
    assert message.subject == "Du hast einen Platz in einem Abo / You have a seat in a subscription"
    assert "Du hast" in message.body and "in a subscription" in message.body and "give the seat back" in message.body
    text = f"{message.subject} {message.body}"
    assert "team" not in text.lower() and "@" not in text and "CHF" not in text

    leave(target)
    with django_capture_on_commit_callbacks(execute=True):
        give_seat(team, team.payer, target.pk)
    assert len(mail.outbox) == 1
    leave(target)
    cache.clear()
    with django_capture_on_commit_callbacks(execute=True):
        give_seat(team, team.payer, target.pk)
    assert len(mail.outbox) == 2


def test_the_invitation_mail_speaks_of_a_seat_and_shares_the_limit(team, target, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        invite(team, team.payer, target.email)
    [message] = mail.outbox
    assert message.subject == "Einladung zu einem Platz in einem Abo / Invitation to a seat in a subscription"
    assert "Du wurdest" in message.body and "invited to a seat in a subscription" in message.body
    # The only mail within the limit, so it has to say how a seat can arrive and how to give it back.
    for part in ("ohne deine Zustimmung", "in den Abo-Einstellungen zurück", "kein Abo mit mehreren Plätzen",
                 "without your consent", "give back a seat", "cannot buy a subscription with several seats"):
        assert part in message.body
    assert "nichts zugeordnet" not in message.body and "Nothing is attached" not in message.body
    text = f"{message.subject} {message.body}"
    assert "team" not in text.lower() and "@" not in text and "CHF" not in text
    with django_capture_on_commit_callbacks(execute=True):
        give_seat(team, team.payer, target.pk)
    assert len(mail.outbox) == 1


def test_the_mail_limit_counts_each_payer_and_person_alone(
        central, team, target, projects, django_capture_on_commit_callbacks):
    second = person("second")
    projects.add_member(team.payer, second)
    other_team = paid_team(central, person("other"), "team-2")
    projects.add_member(other_team.payer, target)
    with django_capture_on_commit_callbacks(execute=True):
        give_seat(team, team.payer, target.pk)
        give_seat(team, team.payer, second.pk)
    assert [message.to for message in mail.outbox] == [[target.email], [second.email]]
    leave(target)
    with django_capture_on_commit_callbacks(execute=True):
        give_seat(other_team, other_team.payer, target.pk)
    assert [message.to for message in mail.outbox] == [[target.email], [second.email], [target.email]]


def test_the_new_routes_need_a_session_and_giving_a_seat_the_csrf_token(team, target):
    for method, path in (("post", "team/seats/"), ("get", "team/people/")):
        response = getattr(Client(), method)(PREFIX + path)
        assert (response.status_code, response.json()) == (401, {"detail": "authentication_required"}), path
    client = Client(enforce_csrf_checks=True)
    client.force_login(team.payer)
    body = json.dumps({"user_id": target.pk})
    assert client.post(PREFIX + "team/seats/", data=body, content_type="application/json").status_code == 403
    assert places(team) == (0, 0)


def test_the_payer_reads_the_persons_of_the_own_projects(team, projects):
    seated, unseated = person("seated"), person("unseated")
    join(team, seated)
    projects.add_member(team.payer, seated, name="Sam")
    projects.add_member(team.payer, unseated, email="Shown@example.test", name="Uma")
    projects.add_invitation(team.payer, "open@example.test", name="Open")
    invite(team, team.payer, "shown@example.test")

    assert call(team.payer, "get", "team/people/") == (200, {"people": [
        {"user_id": seated.pk, "email": None, "name": "Sam", "seat": True, "invited": False},
        {"user_id": unseated.pk, "email": "Shown@example.test", "name": "Uma", "seat": False, "invited": True},
        {"user_id": None, "email": "open@example.test", "name": "Open", "seat": False, "invited": False},
    ]})
    for actor in (seated, unseated):
        assert call(actor, "get", "team/people/") == (403, {"detail": "not_team_payer"})


def test_each_person_is_listed_once_and_the_payer_not_at_all(team, projects):
    member = person("member")
    projects.add_member(team.payer, team.payer, name="Payer")
    projects.add_member(team.payer, member, name="Mo")
    projects.add_member(team.payer, member, email="Mo@example.test", name="Mo")
    projects.add_invitation(team.payer, "mo@example.test")

    assert call(team.payer, "get", "team/people/") == (200, {"people": [
        {"user_id": member.pk, "email": "Mo@example.test", "name": "Mo", "seat": False, "invited": False},
    ]})


@pytest.mark.parametrize("named", [None, "other@example.test"], ids=["no-address", "another-address"])
def test_invited_compares_only_the_address_the_app_names(team, projects, named):
    member = person("member")
    projects.add_member(team.payer, member, email=named)
    invite(team, team.payer, member.email)  # pending for the account's address

    status, body = call(team.payer, "get", "team/people/")
    assert status == 200
    [row] = body["people"]
    assert (row["email"], row["invited"]) == (named, False)


@pytest.mark.parametrize("answer", [
    None, "text", [{"name": "No key"}], [{"user_id": "1", "name": "Text id"}], [{"user_id": 1}],
], ids=["nothing", "text", "no-key", "text-id", "no-name"])
def test_an_unusable_list_of_persons_is_an_error_and_gives_no_seat(team, target, projects, monkeypatch, answer):
    monkeypatch.setattr(projects, "people", lambda _payer: answer)
    unavailable = (503, {"detail": "project_people_unavailable"})
    assert call(team.payer, "get", "team/people/") == unavailable
    assert seat(team.payer, target.pk) == unavailable
    assert places(team) == (0, 0)


def test_every_member_row_has_a_name_from_the_account_or_the_app(team, projects):
    named, nameless = person("named", first_name="Nia", last_name="Named"), person("nameless")
    join(team, named)
    join(team, nameless)
    projects.add_member(team.payer, named, name="Other")
    projects.add_member(team.payer, nameless, name="From the app")

    def names():
        status, body = call(team.payer, "get", "team/")
        assert status == 200
        return [row["name"] for row in body["team"]["members"]]

    assert names() == ["Nia Named", "From the app"]
    projects.failure = RuntimeError("down")
    assert names() == ["Nia Named", ""]


def test_the_page_learns_that_projects_count_by_owner(team, projects):
    assert call(person("nobody"), "get", "team/") == (
        200, {"team": None, "invitations": [], "projects_by_owner": True})
    status, body = call(team.payer, "get", "team/")
    assert status == 200 and body["projects_by_owner"] is True and body["team"]["projects"] == []
    for method in ("put", "delete"):
        assert call(team.payer, method, "team/bindings/p-1/") == (409, {"detail": "projects_follow_owner"})
    assert not team.projects.exists()


def test_without_the_setting_there_are_no_given_seats(team, settings):
    settings.DCM_BILLING_PROJECTS = None
    absent = (404, {"detail": "projects_not_by_owner"})
    assert call(team.payer, "get", "team/people/") == absent
    assert seat(team.payer, team.payer_id + 1000) == absent
    assert refusal(give_seat, team, team.payer, team.payer_id + 1000) == ("projects_not_by_owner", 404)
    assert "projects_by_owner" not in call(team.payer, "get", "team/")[1]
