"""With ``DCM_BILLING_PROJECTS`` the pool pays in the payer's own projects; guard and API name the same source."""
from types import SimpleNamespace

import pytest
from django.core.checks import run_checks
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone

from django_core_micha.ai_policy.ai_guard import AIUsageDenied, reserve, settle
from django_core_micha.ai_policy.groups import set_group
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.billing.config import ProjectsUnavailable
from django_core_micha.billing.models import BillingTeam
from django_core_micha.billing.services import debit_tokens, grant_tokens, token_balance
from django_core_micha.billing.team_service import bind, leave, source_balance
from django_core_micha.billing.tests.purchase_support import (
    PREFIX, TEAM_CATALOGUE, setup_central, use_billing_urls,
)
from django_core_micha.billing.tests.team_support import Projects, join, paid_team, person

pytestmark = pytest.mark.django_db

# 6 tokens at the test price card; the pool of a new team holds 1000.
CALL = {"model": "m-std", "max_input_tokens": 1000, "max_output_tokens": 1000}
USAGE = {"input_tokens": 1000, "output_tokens": 1000}
CHARGED = {"pool": "team_pool", "tokens": "own_tokens", "free": "own_account"}
UNAVAILABLE = "project_owner_unavailable"


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    use_billing_urls(settings)
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


@pytest.fixture
def team(central):
    return paid_team(central, person("payer"))


@pytest.fixture
def people(team, projects):
    """Payer, seat holder, former seat, a project member without a seat and a stranger, each with 100 own tokens."""
    seat, former, unseated, stranger = (person(name) for name in ("seat", "former", "unseated", "stranger"))
    join(team, seat)
    join(team, former)
    leave(former)
    found = {"payer": team.payer, "seat": seat, "former": former, "unseated": unseated, "stranger": stranger}
    for user in found.values():
        grant_tokens(user, 100, reference=f"own-{user.pk}", purpose="test")
    projects.owned.update({"p-payer": team.payer.pk, "p-seat": seat.pk})
    return found


def admit(user, reference, project="p-payer"):
    return reserve(user, reference=reference, purpose="chat", team=project, **CALL)


def payment(row):
    return row.mode, row.pool_team_id, row.pool_fallback


def sources(user, refs):
    client = Client()
    client.force_login(user)
    return client.get(f"{PREFIX}team/sources/?projects={refs}")


@pytest.mark.parametrize("who,project,source", [
    ("payer", "p-payer", "team_pool"), ("seat", "p-payer", "team_pool"), ("seat", "p-seat", "own_tokens"),
    ("payer", "p-seat", "own_tokens"), ("seat", "p-unknown", "own_tokens"), ("unseated", "p-payer", "own_tokens"),
    ("former", "p-payer", "own_tokens"), ("stranger", "p-payer", "own_tokens"),
])
def test_the_pool_pays_exactly_in_the_payers_own_projects(team, people, who, project, source):
    user = people[who]
    named = sources(user, project).json()["sources"][project]
    assert named == source_balance(user, project)
    assert named == {"source": source, "balance": 1000 if source == "team_pool" else 100}

    row = admit(user, "call", project)
    assert (CHARGED[row.mode], row.pool_fallback) == (source, False)
    settle("call", **USAGE)
    assert token_balance(team) == (994 if source == "team_pool" else 1000)
    assert token_balance(user) == (100 if source == "team_pool" else 94)


@pytest.mark.parametrize("why", ["privileged", "free_app"])
def test_people_who_pay_nothing_are_not_asked_about(team, people, projects, settings, why):
    user = people["seat"]
    if why == "privileged":
        set_group(user, "privileged")
    else:
        settings.DCM_AI_PAID = False
    projects.failure = RuntimeError("down")
    nothing = {"source": "own_account", "balance": None}
    assert source_balance(user, "p-payer") == nothing
    assert sources(user, "p-payer").json() == {"sources": {"p-payer": nothing}}
    assert admit(user, "call").mode == "free"
    assert projects.asked == [] and token_balance(team) == 1000


def test_a_pool_too_small_still_falls_back_to_own_tokens(team, people):
    debit_tokens(team, 1000, purpose="use", reference="drain")
    assert source_balance(people["seat"], "p-payer") == {"source": "own_tokens", "balance": 100}
    assert payment(admit(people["seat"], "call")) == ("tokens", None, True)


def test_a_stored_binding_has_no_effect_and_is_kept(team, people, settings, projects):
    settings.DCM_BILLING_PROJECTS = None
    bind(team, team.payer, "p-seat")
    settings.DCM_BILLING_PROJECTS = projects
    assert source_balance(people["seat"], "p-seat")["source"] == "own_tokens"
    assert payment(admit(people["seat"], "call", "p-seat")) == ("tokens", None, False)
    for user in (team.payer, people["seat"]):
        client = Client()
        client.force_login(user)
        assert client.get(f"{PREFIX}team/").json()["team"]["projects"] == []
    assert list(team.projects.values_list("project_ref", flat=True)) == ["p-seat"]


def test_a_former_owner_gets_nothing_from_the_pool_for_that_project(team, people, projects):
    assert payment(admit(people["seat"], "before")) == ("pool", team.pk, False)
    projects.owned["p-payer"] = people["stranger"].pk
    assert source_balance(people["payer"], "p-payer")["source"] == "own_tokens"
    assert payment(admit(people["seat"], "after")) == ("tokens", None, False)


def test_a_new_owner_between_the_two_reads_of_the_guard_pays_nothing_from_the_pool(team, people, projects,
                                                                                 monkeypatch):
    # Asked for the abandoned holds, then under the user lock, then under the team lock.
    answers = iter([team.payer_id, team.payer_id, people["stranger"].pk])
    monkeypatch.setattr(projects, "owners", lambda refs: {refs[0]: next(answers)})
    assert payment(admit(people["seat"], "call")) == ("tokens", None, False)
    assert next(answers, None) is None


def test_a_team_dissolved_between_the_two_reads_of_the_guard_pays_nothing(team, people, projects, monkeypatch):
    asked = []

    def owners(refs):
        asked.append(refs)
        if len(asked) == 2:  # under the user lock, before the team lock
            BillingTeam.objects.filter(pk=team.pk).update(dissolved_at=timezone.now())
        return {"p-payer": team.payer_id}

    monkeypatch.setattr(projects, "owners", owners)
    assert payment(admit(people["seat"], "call")) == ("tokens", None, False)


def _raising(_refs):
    raise RuntimeError("down")


@pytest.mark.parametrize("answer", [
    _raising, lambda _refs: None, lambda _refs: [("p-payer", 1)], lambda _refs: {"p-payer": "1"},
    lambda _refs: {"p-payer": None}, lambda _refs: {"another-project": 1},
], ids=["raises", "nothing", "list", "text-owner", "no-owner", "unasked-project"])
@pytest.mark.parametrize("who", ["payer", "seat"])
def test_an_unusable_answer_refuses_the_call_without_a_charge(team, people, projects, monkeypatch, who, answer):
    user = people[who]
    monkeypatch.setattr(projects, "owners", answer)
    with pytest.raises(AIUsageDenied) as denied:
        admit(user, "call")
    assert denied.value.code == UNAVAILABLE
    assert not AIGuardReservation.objects.exists()
    assert (token_balance(team), token_balance(user)) == (1000, 100)
    with pytest.raises(ProjectsUnavailable):
        source_balance(user, "p-payer")
    response = sources(user, "p-payer")
    assert (response.status_code, response.json()) == (503, {"detail": UNAVAILABLE})


def test_a_failure_under_the_team_lock_refuses_the_call_too(team, people, projects, monkeypatch):
    asked = []

    def owners(refs):
        asked.append(refs)
        if len(asked) == 3:
            raise RuntimeError("down")
        return {"p-payer": team.payer_id}

    monkeypatch.setattr(projects, "owners", owners)
    with pytest.raises(AIUsageDenied) as denied:
        admit(people["seat"], "call")
    assert denied.value.code == UNAVAILABLE and len(asked) == 3
    assert not AIGuardReservation.objects.exists()


def test_a_database_error_in_the_apps_answer_refuses_and_keeps_the_transaction_usable(team, people, projects,
                                                                                      monkeypatch):
    def owners(_refs):
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM dcm_no_such_table")

    monkeypatch.setattr(projects, "owners", owners)
    with transaction.atomic():
        with pytest.raises(AIUsageDenied) as denied:
            admit(people["seat"], "call")
        assert denied.value.code == UNAVAILABLE
        with pytest.raises(ProjectsUnavailable):
            source_balance(people["seat"], "p-payer")
        assert token_balance(team) == 1000  # a broken transaction would refuse this query
    assert not AIGuardReservation.objects.exists()


@pytest.mark.parametrize("who", ["unseated", "former", "stranger"])
def test_without_a_seat_own_tokens_pay_whatever_the_app_answers(people, projects, who):
    projects.failure = RuntimeError("down")
    assert source_balance(people[who], "p-payer") == {"source": "own_tokens", "balance": 100}
    assert payment(admit(people[who], "call")) == ("tokens", None, False)
    assert projects.asked == []


def test_a_list_of_a_hundred_projects_is_one_question_to_the_app(team, people, projects):
    refs = [f"p{n}" for n in range(100)]
    projects.owned.update({ref: team.payer_id for ref in refs[:50]})
    named = sources(people["seat"], ",".join(refs)).json()["sources"]
    assert projects.asked == [refs]
    assert [named[ref]["source"] for ref in refs] == ["team_pool"] * 50 + ["own_tokens"] * 50


@pytest.mark.parametrize("value", [
    "no.such.module.projects", "django_core_micha.billing.tests.team_support.missing", object(),
    SimpleNamespace(owners=lambda _refs: {}), SimpleNamespace(people=lambda _payer: []),
    "django_core_micha.billing.tests.team_support.Projects", Projects,
], ids=["no-module", "no-attribute", "no-answers", "only-owners", "only-people", "class-path", "class"])
def test_a_setting_that_cannot_be_loaded_is_refused_at_the_start(settings, value):
    settings.DCM_BILLING_PROJECTS = value
    assert "dcm_billing.E007" in [error.id for error in run_checks()]


@pytest.mark.parametrize("value", [
    None, Projects(), "django_core_micha.billing.tests.team_support.PROJECTS",
], ids=["unset", "object", "dotted-path"])
def test_an_unset_or_usable_setting_passes_the_start(settings, value):
    settings.DCM_BILLING_PROJECTS = value
    assert "dcm_billing.E007" not in [error.id for error in run_checks()]
