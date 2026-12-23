"""Holds a crashed worker left open are closed without a charge; chat turns settle their own."""
from datetime import timedelta

import pytest
from django.utils import timezone

from django_core_micha.ai_policy.ai_guard import AIUsageDenied, reserve, settle, usage_state
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.ai_policy.tests.ai_config_support import PRICE, caps, store_config
from django_core_micha.billing.models import AICostRecord, TokenEntry
from django_core_micha.billing.services import debit_tokens, grant_tokens, token_balance
from django_core_micha.billing.team_service import bind
from django_core_micha.billing.tests.purchase_support import TEAM_CATALOGUE, setup_central
from django_core_micha.billing.tests.team_support import join, paid_team, person

pytestmark = pytest.mark.django_db

PRICES = {"m-std": PRICE, "stt": {"usd_per_audio_second": 0.001, "tokens_per_audio_second": 2}}
# (request, usage, tokens held, USD held, age that keeps the hold, age that closes it)
CALLS = {
    "text": ({"model": "m-std", "max_input_tokens": 1000, "max_output_tokens": 1000},
             {"input_tokens": 1000, "output_tokens": 1000}, 6, 0.012, timedelta(minutes=59), timedelta(minutes=61)),
    "speech": ({"model": "stt", "max_audio_seconds": 60}, {"audio_seconds": "60"}, 120, 0.06,
               timedelta(hours=23), timedelta(hours=25)),
}


def age(reference, delta):
    AIGuardReservation.objects.filter(reference=reference).update(created_at=timezone.now() - delta)


def admit(user, reference, request, team=None):
    return reserve(user, reference=reference, purpose="job", team=team, **request)


def denied(user, reference, request, team=None):
    with pytest.raises(AIUsageDenied) as error:
        admit(user, reference, request, team)
    return error.value.code


@pytest.mark.parametrize("payer", ["free", "tokens", "pool"])
@pytest.mark.parametrize("call", CALLS)
def test_an_abandoned_hold_is_closed_without_a_charge(monkeypatch, settings, tmp_path, call, payer):
    request, usage, tokens, usd, young, old = CALLS[call]
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    holder, following, project = person("holder"), None, None
    if payer == "pool":  # another person of the team needs what the crashed call holds
        following, project = person("payer"), "project-1"
        team = paid_team(central, following)
        join(team, holder)
        bind(team, following, project)
        debit_tokens(team, 1000 - tokens, purpose="use", reference="drain")
    following = following or holder
    settings.DCM_AI_PAID = payer != "free"
    store_config(catalogue=TEAM_CATALOGUE, prices=PRICES, groups=caps(user=usd))
    if payer == "tokens":
        grant_tokens(holder, tokens, reference="g", purpose="test")
    owner = team if payer == "pool" else holder
    refusal = "monthly_cap_reached" if payer == "free" else "insufficient_tokens"
    admit(holder, "held", request, project)

    age("held", young)
    assert denied(following, "early", request, project) == refusal
    assert AIGuardReservation.objects.get(reference="held").status == "reserved"

    age("held", old)
    balance, debits = token_balance(owner), TokenEntry.objects.filter(kind="debit").count()
    assert admit(following, "next", request, project).status == "reserved"
    closed = AIGuardReservation.objects.get(reference="held")
    assert (closed.status, closed.release_reason, closed.tokens_debited, closed.settled_micros) == (
        "released", "abandoned_hold", 0, 0)

    used = usage_state(following)["used_usd"]
    assert used == (usd if payer == "free" else 0.0)  # only the new hold counts
    for _ in range(2):  # the call finishes after all
        assert settle("held", **usage).status == "released"
        costs = AICostRecord.objects.filter(operation_reference="held").values_list("cost_usd_micros", flat=True)
        assert list(costs) == [round(usd * 1_000_000)]  # its cost is recorded once
    assert (token_balance(owner), TokenEntry.objects.filter(kind="debit").count()) == (balance, debits)
    assert usage_state(following)["used_usd"] == used


def test_a_retry_of_an_abandoned_reference_is_admitted_anew_and_the_free_cap_reads_free(django_user_model):
    request = CALLS["text"][0]
    user = django_user_model.objects.create_user("member")
    store_config(groups=caps(user=0.012))
    admit(user, "job-1", request)
    age("job-1", timedelta(hours=2))
    assert usage_state(user)["used_usd"] == 0.0
    assert admit(user, "job-1", request).status == "reserved"
    assert usage_state(user)["used_usd"] == 0.012


def test_a_denied_call_keeps_the_stale_hold_closed_and_the_abandoned_row(django_user_model):
    request = CALLS["text"][0]
    user = django_user_model.objects.create_user("member")
    store_config(groups=caps(user=0.012))
    admit(user, "job-1", request)
    age("job-1", timedelta(hours=2))
    assert denied(user, "too-big", {**request, "max_output_tokens": 2000}) == "monthly_cap_reached"
    closed = AIGuardReservation.objects.get()
    assert (closed.status, closed.release_reason) == ("released", "abandoned_hold")

    store_config(groups=caps(user=0.001))
    assert denied(user, "job-1", request) == "monthly_cap_reached"
    kept = AIGuardReservation.objects.get()
    assert (kept.pk, kept.status, kept.release_reason) == (closed.pk, "released", "abandoned_hold")


def test_the_hold_of_a_chat_turn_is_left_to_the_turn_settlement(django_user_model):
    request = CALLS["text"][0]
    user = django_user_model.objects.create_user("member")
    store_config(groups=caps(user=0.012))
    admit(user, "chat-turn:7:1", request)
    age("chat-turn:7:1", timedelta(days=2))
    assert denied(user, "other", request) == "monthly_cap_reached"
    assert usage_state(user)["used_usd"] == 0.012
    assert AIGuardReservation.objects.get().status == "reserved"
