"""The AI cost report to BCO: who pays, when it is sent and what a failure leaves behind."""

import io
import urllib.error
from types import SimpleNamespace

import pytest
from django.core.management import call_command

from django_core_micha.ai_policy import usage_report
from django_core_micha.ai_policy.groups import set_group
from django_core_micha.ai_policy.models import AIConfigState, AIGuardReservation
from django_core_micha.ai_policy.tests.ai_config_support import store_config
from django_core_micha.billing.services import grant_tokens
from django_core_micha.billing.team_service import bind
from django_core_micha.billing.tests.purchase_support import TEAM_CATALOGUE, setup_central
from django_core_micha.billing.tests.team_support import join, paid_team, person
from tests.test_ai_policy_only_install import assert_passes_without_billing
from tests.test_usage_report_without_billing import (
    AUDIO, AUDIO_USED, PRICES, Opener, body, call, change, configure_bco, months, report,
)

COMMAND = "django_core_micha.ai_policy.management.commands.sync_ai_policy"


@pytest.mark.django_db
def test_deleting_payer_and_member_together_removes_pool_call(monkeypatch, settings, tmp_path, django_user_model):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    store_config(catalogue=TEAM_CATALOGUE, prices=PRICES)
    team = paid_team(central, person("payer"))
    bind(team, team.payer, "project-1")
    member = person("member")
    join(team, member)
    call(member, "joint-delete", team="project-1")
    assert AIGuardReservation.objects.filter(user=member, mode="pool", status="settled", pool_team_id=team.pk).exists()

    django_user_model.objects.filter(pk__in=[team.payer_id, member.pk]).delete()

    assert not AIGuardReservation.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("bulk", [False, True])
def test_member_deletion_preserves_both_pool_months(monkeypatch, settings, tmp_path, django_user_model, bulk):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    store_config(catalogue=TEAM_CATALOGUE, prices=PRICES)
    team = paid_team(central, person("payer"))
    bind(team, team.payer, "project-1")
    members = [person("first"), person("second")] if bulk else [person("first")]
    for member in members:
        join(team, member)
        for month in months():
            reference = f"pool-{member.pk}-{month}"
            call(member, reference, team="project-1")
            change(reference, month=month)
    configure_bco(settings)
    before = [request.data for request in report().requests]
    assert len(before) == 2
    grant_tokens(members[0], 10, reference="grant-own", purpose="test")
    call(members[0], "own")
    assert [request.data for request in report().requests] != before
    if bulk:
        django_user_model.objects.filter(pk__in=[member.pk for member in members]).delete()
    else:
        members[0].delete()
    assert [request.data for request in report().requests] == before
    team.payer.delete()
    assert report().requests == []


@pytest.mark.django_db
def test_each_call_counts_for_the_account_that_pays_it(monkeypatch, settings, tmp_path):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    store_config(catalogue=TEAM_CATALOGUE, prices=PRICES)
    team = paid_team(central, person("payer"))
    bind(team, team.payer, "project-1")
    member, buyer, staff = person("member"), person("buyer"), person("staff")
    join(team, member)
    set_group(staff, "privileged")
    grant_tokens(buyer, 66, reference="own", purpose="test")
    grant_tokens(team.payer, 6, reference="payer", purpose="test")

    call(staff, "free-text")
    call(staff, "free-audio", AUDIO, AUDIO_USED)
    call(buyer, "paid-audio", {**AUDIO, "max_audio_seconds": 30}, AUDIO_USED)  # 60 tokens
    call(buyer, "above-balance", used={"input_tokens": 5000, "output_tokens": 5000})  # 30 tokens due, 6 debited
    call(team.payer, "own-text")
    call(member, "pool-text", team="project-1")
    call(member, "pool-audio", AUDIO, AUDIO_USED, team="project-1")
    call(member, "pool-gone", team="project-1")
    change("pool-gone", pool_team_id=team.pk + 1000)
    configure_bco(settings)

    assert [request.data for request in report().requests] == [body(
        months()[1], (staff, "0.042000", "0.042000"), (buyer, "0.090000", "0.000000"),
        (team.payer, "0.054000", "0.000000"))]


def test_the_report_is_the_same_without_the_billing_app():
    assert_passes_without_billing("tests/test_usage_report_without_billing.py")


@pytest.fixture
def two_months(settings, django_user_model):
    store_config()
    user = django_user_model.objects.create_user("member")
    call(user, "now")
    call(user, "before")
    change("before", month=months()[0])
    configure_bco(settings)
    return user


def refused(status, content):
    return urllib.error.HTTPError("https://bco.test/", status, "synthetic", {}, io.BytesIO(content))


@pytest.mark.django_db
@pytest.mark.parametrize("failure,logged", [
    (refused(400, b'{"code": "invalid_report"}'), "status=400, code=invalid_report"),
    (refused(404, b"<html>Not found</html>"), "status=404, code=http_error"),
    (urllib.error.URLError(TimeoutError()), "status=None, code=timeout"),
    (TimeoutError(), "status=None, code=timeout"),
    (ConnectionResetError(), "status=None, code=ConnectionResetError"),
])
def test_a_failed_month_is_logged_and_disturbs_nothing(two_months, caplog, failure, logged):
    state = AIConfigState.objects.values().get()

    assert len(report(Opener(failure)).requests) == 2  # the other month is still tried

    assert f"AI usage report for {months()[0]:%Y-%m} failed ({logged})" in caplog.messages
    assert not any(secret in caplog.text for secret in ("bco.test", "cred", "0.012000"))
    assert AIConfigState.objects.values().get() == state
    assert len(report().requests) == 2


@pytest.mark.django_db
def test_an_unpriceable_row_fails_only_its_month(two_months, caplog):
    change("before", price={})
    assert [request.data for request in report().requests] == [body(months()[1], (two_months, "0.012000", "0.012000"))]
    assert "code=KeyError" in caplog.text


@pytest.mark.django_db
def test_more_accounts_than_one_report_holds_go_out_in_several(two_months, django_user_model, monkeypatch):
    monkeypatch.setattr(usage_report, "MAX_ACCOUNTS", 1)
    other = django_user_model.objects.create_user("other")
    call(other, "other")
    row = ("0.012000", "0.012000")
    assert {request.data for request in report().requests} == {
        body(months()[0], (two_months, *row)), body(months()[1], (two_months, *row)), body(months()[1], (other, *row))}


@pytest.mark.django_db
def test_nothing_is_sent_without_calls(settings):
    configure_bco(settings)
    assert report().requests == []


@pytest.mark.django_db
def test_an_app_without_bco_does_not_even_try(two_months, settings, caplog):
    settings.DCM_AI_POLICY_BASE_URL = ""  # e.g. a local state file only
    assert report().requests == []
    assert "AI usage report" not in caplog.text


class Stop(BaseException):
    """Ends the endless ``--watch`` loop."""


def watch(monkeypatch, settings, *, seconds, read_fails=False):
    """Run ``--watch`` on a fake clock and return the ``(event, second)`` of every read and report."""
    configure_bco(settings)
    now, events = [0], []

    def read():
        events.append(("read", now[0]))
        if read_fails:
            raise RuntimeError("policy_transport_error")

    def sleep(duration):
        now[0] += duration
        if now[0] > seconds:
            raise Stop

    monkeypatch.setattr(f"{COMMAND}.sync_app_config", read)
    monkeypatch.setattr(f"{COMMAND}.report_usage", lambda: events.append(("report", now[0])))
    monkeypatch.setattr(f"{COMMAND}.close_old_connections", lambda: None)
    monkeypatch.setattr(f"{COMMAND}.time", SimpleNamespace(monotonic=lambda: now[0], sleep=sleep))
    with pytest.raises(Stop):
        call_command("sync_ai_policy", watch=True)
    return events


@pytest.mark.parametrize("read_fails", [False, True])
def test_the_watch_process_fetches_every_minute_and_reports_at_its_start_and_then_hourly(
        monkeypatch, settings, read_fails):
    events = watch(monkeypatch, settings, seconds=7200, read_fails=read_fails)
    assert events[:2] == [("read", 0), ("report", 0)]
    assert [second for event, second in events if event == "read"] == list(range(0, 7201, 60))
    assert [second for event, second in events if event == "report"] == [0, 3300, 6600]


def test_a_single_run_does_not_report(monkeypatch, settings):
    configure_bco(settings)
    monkeypatch.setattr(f"{COMMAND}.sync_app_config", lambda: None)
    monkeypatch.setattr(f"{COMMAND}.close_old_connections", lambda: None)
    monkeypatch.setattr(f"{COMMAND}.report_usage", lambda: pytest.fail("reported"))
    call_command("sync_ai_policy")
