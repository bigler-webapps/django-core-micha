from datetime import datetime, timezone as dt_timezone
from unittest.mock import ANY

import pytest
from django.utils import timezone

from django_core_micha.ai_policy import ai_guard
from django_core_micha.ai_policy.ai_guard import AIUsageDenied, price_card, release, reserve, settle, usage_state
from django_core_micha.ai_policy.models import AIGuardReservation, UserBillingGroup
from django_core_micha.billing.models import AICostRecord, TokenEntry
from django_core_micha.billing.services import grant_tokens, token_balance
from django_core_micha.billing.team_service import bind
from django_core_micha.billing.tests.purchase_support import TEAM_CATALOGUE, setup_central
from django_core_micha.billing.tests.team_support import join, paid_team, person
from django_core_micha.ai_policy.tests.ai_config_support import PRICE, SELLING, caps, store_config

pytestmark = pytest.mark.django_db

# 1000 input + 1000 output tokens cost 2000 + 10000 = 12000 USD micros and 1 + 5 = 6 tokens at PRICE.
CALL = {"max_input_tokens": 1000, "max_output_tokens": 1000}
USAGE = {"input_tokens": 1000, "output_tokens": 1000}


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user("member")


@pytest.fixture
def paid(settings):
    settings.DCM_AI_PAID = True


def denied(user, reference="r", **kwargs):
    kwargs = {"model": "m-std", **CALL, **kwargs}
    with pytest.raises(AIUsageDenied) as error:
        reserve(user, reference=reference, purpose="chat", **kwargs)
    return error.value.code


def admit(user, reference, **kwargs):
    return reserve(user, reference=reference, purpose="chat", **{"model": "m-std", **CALL, **kwargs})


def test_each_denial_code_is_raised_in_its_situation(user, settings):
    store_config(served=False)
    assert denied(user) == "not_served"
    store_config(models=[{"id": "m-std", "family": "openai", "tier": "standard", "efforts": ["low"], "default_effort": "low"},
                         {"id": "m-nop", "family": "openai", "tier": "schnell", "efforts": ["low"], "default_effort": "low"}])
    assert denied(user, model="other") == "model_not_released"
    assert denied(user, model="m-nop") == "unpriced_route"
    assert denied(user, max_input_tokens=None) == "unpriced_route"  # an unbounded cost is not priced
    store_config(groups=caps(user=0))
    assert denied(user) == "monthly_cap_reached"
    store_config()
    settings.DCM_AI_PAID = True
    grant_tokens(user, 5, reference="g1", purpose="test")
    assert denied(user) == "insufficient_tokens"  # needs 6
    grant_tokens(user, 1, reference="g2", purpose="test")
    admit(user, "ok-1")
    assert denied(user, reference="ok-2") == "insufficient_tokens"  # the open reservation holds the 6 tokens


# The shape the central configuration serves: a speech route is priced under ``prices``, never released under ``models``.
AUDIO = {"usd_per_audio_second": 0.001, "tokens_per_audio_second": 2}
SPEECH_PRICES = {"m-std": PRICE, "stt": AUDIO}
NO_TOKEN_BOUNDS = {"max_input_tokens": None, "max_output_tokens": None}


@pytest.mark.parametrize("payer,held", [("free", ("free", 60000, 0)), ("tokens", ("tokens", 0, 120)),
                                        ("pool", ("pool", 0, 120))])
def test_a_speech_route_served_under_prices_only_is_reserved_settled_and_released(
        payer, held, monkeypatch, settings, tmp_path):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    speaker, project = person("speaker"), None
    if payer == "pool":
        team = paid_team(central, person("payer"))
        bind(team, team.payer, "project-1")
        join(team, speaker)
        project = "project-1"
    settings.DCM_AI_PAID = payer != "free"
    store_config(catalogue=TEAM_CATALOGUE, prices=SPEECH_PRICES)
    if payer == "tokens":
        grant_tokens(speaker, 500, reference="g", purpose="test")

    def speech(reference):
        return reserve(speaker, reference=reference, purpose="transcription", model="stt", max_audio_seconds=60,
                       team=project)

    row = speech("spoken")
    assert (row.mode, row.reserved_micros, row.reserved_tokens) == held
    settled = settle("spoken", audio_seconds="42.5")
    assert (settled.status, settled.settled_micros, settled.tokens_debited) == (
        "settled", 42500 if payer == "free" else 0, 0 if payer == "free" else 85)
    assert settle("spoken", audio_seconds="42.5").pk == settled.pk
    record = AICostRecord.objects.get(reference="spoken")
    assert (record.unit, str(record.audio_seconds), record.cost_usd_micros) == ("audio_second", "42.500", 42500)

    speech("unused")
    assert release("unused", reason="nothing reached the provider").status == "released"
    assert usage_state(speaker)["used_usd"] == (0.0425 if payer == "free" else 0.0)
    assert not AICostRecord.objects.filter(reference="unused").exists()


def test_unpriced_speech_routes_and_unreleased_language_models_stay_refused(user):
    store_config(prices={**SPEECH_PRICES, "m-unreleased": PRICE})
    assert denied(user, model="stt-unpriced", max_audio_seconds=60, **NO_TOKEN_BOUNDS) == "unpriced_route"
    assert denied(user, model="m-unreleased") == "model_not_released"
    assert denied(user, model="m-unreleased", max_audio_seconds=60) == "model_not_released"
    assert denied(user, model="m-unreleased", max_audio_seconds=60, **NO_TOKEN_BOUNDS) == "model_not_released"
    assert denied(user, model="m-unknown") == "model_not_released"
    assert denied(user, model="stt") == "unpriced_route"  # an audio price does not bound a token call
    # Without a price, any token bound next to the audio seconds asks for a language model.
    for bounds in ({"max_output_tokens": None}, {"max_input_tokens": None}):
        assert denied(user, model="stt-unpriced", max_audio_seconds=60, **bounds) == "model_not_released"
    store_config(served=False, prices=SPEECH_PRICES)
    assert denied(user, model="stt", max_audio_seconds=60, **NO_TOKEN_BOUNDS) == "not_served"
    assert not AIGuardReservation.objects.exists()


def test_a_measured_float_with_more_than_nine_decimals_is_recorded(user):
    store_config(prices=SPEECH_PRICES)
    admit(user, "float", model="stt", max_audio_seconds=60, **NO_TOKEN_BOUNDS)
    assert settle("float", audio_seconds=42.1234567891234).settled_micros == 42123
    record = AICostRecord.objects.get(reference="float")
    assert (str(record.audio_seconds), record.cost_usd_micros) == ("42.123", 42123)


def test_the_cost_record_follows_a_local_duration_tariff_and_adds_nothing(user, settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"stt": {"unit": "audio_second", "price_per_audio_second": "0.003"}}
    store_config(prices=SPEECH_PRICES)
    admit(user, "local", model="stt", max_audio_seconds=60, **NO_TOKEN_BOUNDS)
    assert settle("local", audio_seconds="42.5").settled_micros == 42500  # the cap still counts the pinned card
    assert AICostRecord.objects.get(reference="local").cost_usd_micros == 127500


def test_cap_admits_up_to_the_limit_counting_open_reservations_and_release_frees(user):
    store_config(groups=caps(user=0.036))  # exactly three calls of 12000 micros
    for ref in ("a", "b", "c"):
        admit(user, ref)
    assert denied(user, reference="d") == "monthly_cap_reached"
    assert usage_state(user)["remaining_usd"] == 0.0
    assert release("b", reason="nothing reached the provider").status == "released"
    admit(user, "d")
    settle("a", input_tokens=100, output_tokens=100)  # 1200 micros replace the 12000 held
    state = usage_state(user)
    assert state == {"group": "user", "cap_usd": 0.036, "used_usd": 0.0252, "remaining_usd": 0.0108,
                     "pays_with_tokens": False, "resets_on": ANY}
    admit(user, "e", max_input_tokens=1000, max_output_tokens=0)  # 2000 micros fit the remainder
    assert denied(user, reference="f", max_input_tokens=1000, max_output_tokens=1000) == "monthly_cap_reached"


@pytest.mark.usefixtures("paid")
def test_user_paying_tokens_in_a_paid_app_is_not_limited_by_the_cap(user):
    store_config(catalogue=SELLING, groups=caps(user=0.001))
    grant_tokens(user, 1000, reference="g", purpose="test")
    for ref in ("a", "b", "c"):
        assert admit(user, ref).mode == "tokens"
        settle(ref, **USAGE)
    assert token_balance(user) == 1000 - 3 * 6
    state = usage_state(user)
    assert state["pays_with_tokens"] is True and state["used_usd"] == 0.0


@pytest.mark.usefixtures("paid")
def test_privileged_and_operator_debit_no_tokens_even_in_a_paid_app(user, django_user_model):
    store_config(catalogue=SELLING)
    UserBillingGroup.objects.create(user=user, group="privileged")
    boss = django_user_model.objects.create_superuser("boss", password="x")
    for who, group in ((user, "privileged"), (boss, "operator")):
        row = admit(who, f"free-{group}")
        assert (row.mode, row.group) == ("free", group)
        settle(row.reference, **USAGE)
        assert usage_state(who)["pays_with_tokens"] is False
    assert not TokenEntry.objects.filter(kind="debit").exists()


def test_user_is_free_up_to_the_cap_in_a_free_app(user):
    store_config(catalogue=SELLING)  # the catalogue does not make the app paid
    row = admit(user, "free-user")
    assert row.mode == "free"
    settle("free-user", **USAGE)
    assert not TokenEntry.objects.filter(kind="debit").exists()
    assert usage_state(user)["used_usd"] == 0.012


def test_settle_is_idempotent_and_replay_after_a_price_refresh_charges_nothing_more(user, settings):
    settings.DCM_AI_PAID = True
    store_config(catalogue=SELLING)
    grant_tokens(user, 100, reference="g", purpose="test")
    admit(user, "paid")
    store_config(catalogue=SELLING, prices={"m-std": {**PRICE, "tokens_per_million_input": 9_000_000,
                                                      "tokens_per_million_output": 9_000_000,
                                                      "usd_per_million_input": 90, "usd_per_million_output": 90}})
    first = settle("paid", **USAGE)  # the price card pinned at reserve time applies
    assert (first.tokens_debited, token_balance(user)) == (6, 94)
    store_config(catalogue=SELLING, prices={"m-std": {**PRICE, "tokens_per_million_input": 1}})
    again = settle("paid", **USAGE)
    changed = settle("paid", input_tokens=5000, output_tokens=5000, usage_estimated=True)
    assert again.pk == changed.pk == first.pk and changed.tokens_debited == 6
    assert token_balance(user) == 94
    assert TokenEntry.objects.filter(kind="debit", reference="ai-guard:paid").count() == 1
    assert AICostRecord.objects.filter(reference="paid", purpose="chat").count() == 1

    settings.DCM_AI_PAID = False
    store_config(catalogue=[])
    admit(user, "free-call")
    store_config(catalogue=[], prices={"m-std": {**PRICE, "usd_per_million_input": 50}})
    settle("free-call", **USAGE)
    settle("free-call", **USAGE)
    assert AIGuardReservation.objects.get(reference="free-call").settled_micros == 12000
    assert usage_state(user)["used_usd"] == 0.012


def test_release_frees_the_reservation_and_a_settled_call_cannot_be_released(user):
    store_config()
    admit(user, "one")
    assert usage_state(user)["used_usd"] == 0.012
    assert release("one", reason="blocked before dispatch").status == "released"
    assert release("one", reason="again").status == "released"
    assert usage_state(user)["used_usd"] == 0.0
    with pytest.raises(ValueError, match="reservation_released"):
        settle("one", **USAGE)
    admit(user, "two")
    settle("two", **USAGE)
    with pytest.raises(ValueError, match="reservation_settled"):
        release("two", reason="late")


def test_reserving_a_reference_twice_holds_once_and_reuse_with_other_parameters_fails(user):
    store_config()
    first = admit(user, "same")
    assert admit(user, "same").pk == first.pk
    assert usage_state(user)["used_usd"] == 0.012
    with pytest.raises(ValueError, match="ai_guard_reference_reused"):
        admit(user, "same", max_output_tokens=5)


@pytest.mark.parametrize("team", [object(), 7, b"project-1", ["project-1"]])
def test_team_must_be_a_project_reference(user, team):
    store_config(catalogue=SELLING)
    with pytest.raises(ValueError, match="^team_must_be_a_project_reference$"):
        admit(user, "refused", team=team)
    assert not AIGuardReservation.objects.exists()


@pytest.mark.usefixtures("paid")
def test_no_team_and_a_project_reference_outside_a_team_pay_with_own_tokens(user):
    store_config(catalogue=SELLING)
    grant_tokens(user, 100, reference="g", purpose="test")
    for reference, team in (("no-team", None), ("in-project", "project-1")):
        row = admit(user, reference, team=team)
        assert (row.mode, row.pool_team_id, row.pool_fallback) == ("tokens", None, False)
        assert settle(reference, **USAGE).tokens_debited == 6
    assert token_balance(user) == 100 - 2 * 6


@pytest.mark.usefixtures("paid")
def test_price_card_and_usage_state(user):
    store_config(catalogue=SELLING)
    assert price_card("m-std") == PRICE
    assert price_card("other") is None
    assert usage_state(user) == {"group": "user", "cap_usd": 10.0, "used_usd": 0.0, "remaining_usd": 10.0,
                                 "pays_with_tokens": True, "resets_on": ANY}
    assert ai_guard.CODES == ("not_served", "model_not_released", "monthly_cap_reached", "insufficient_tokens",
                              "unpriced_route")


@pytest.mark.parametrize("now,resets_on", [
    (datetime(2026, 12, 15, 12, tzinfo=dt_timezone.utc), "2027-01-01"),
    (datetime(2026, 3, 31, 23, 30, tzinfo=dt_timezone.utc), "2026-05-01"),  # already 1 April in the server's zone
])
def test_usage_state_resets_on_the_first_day_of_the_next_local_month(user, settings, monkeypatch, now, resets_on):
    settings.TIME_ZONE = "Europe/Zurich"
    monkeypatch.setattr(timezone, "now", lambda: now)
    assert usage_state(user)["resets_on"] == resets_on  # without a configuration
    store_config()
    assert usage_state(user)["resets_on"] == resets_on


def test_privileged_and_operator_use_their_own_caps(user, django_user_model):
    store_config(groups=caps(user=0.012, privileged=0.024, operator=0.036))  # one, two, three calls of 12000 micros
    UserBillingGroup.objects.create(user=user, group="privileged")
    plain = django_user_model.objects.create_user("plain")
    boss = django_user_model.objects.create_superuser("boss", password="x")
    for who, group, cap_usd, calls in ((plain, "user", 0.012, 1), (user, "privileged", 0.024, 2),
                                       (boss, "operator", 0.036, 3)):
        assert usage_state(who)["group"] == group and usage_state(who)["cap_usd"] == cap_usd
        for n in range(calls):
            assert admit(who, f"{group}-{n}").group == group
        assert denied(who, reference=f"{group}-over") == "monthly_cap_reached"


def test_actual_cost_above_the_reservation_is_counted_in_full_in_the_cap_ledger(user):
    store_config(groups=caps(user=0.012))
    admit(user, "big")
    settle("big", input_tokens=5000, output_tokens=5000)  # 60000 micros against 12000 held
    assert AIGuardReservation.objects.get(reference="big").settled_micros == 60000
    assert usage_state(user)["used_usd"] == 0.06
    assert usage_state(user)["remaining_usd"] == 0.0
    assert denied(user, reference="next") == "monthly_cap_reached"


@pytest.mark.usefixtures("paid")
def test_own_token_settle_above_the_balance_records_the_overrun(user):
    store_config(catalogue=SELLING)
    grant_tokens(user, 7, reference="g", purpose="test")
    admit(user, "short")  # holds 6 of the 7 tokens
    row = settle("short", input_tokens=5000, output_tokens=5000)  # 5 + 25 = 30 tokens due
    assert (row.tokens_due, row.tokens_debited, row.overrun_tokens) == (30, 7, 23)
    assert token_balance(user) == 0
    grant_tokens(user, 10, reference="g2", purpose="test")
    admit(user, "fits")
    assert settle("fits", **USAGE).overrun_tokens == 0


@pytest.mark.usefixtures("paid")
def test_settle_replay_after_a_price_card_change_keeps_the_pinned_amounts_and_one_cost_record(user, django_user_model):
    store_config(catalogue=SELLING)
    boss = django_user_model.objects.create_superuser("boss", password="x")
    grant_tokens(user, 100, reference="g", purpose="test")
    admit(user, "paid")
    admit(boss, "free")
    first_paid = settle("paid", **USAGE)
    first_free = settle("free", **USAGE)
    store_config(catalogue=SELLING, prices={"m-std": {**PRICE, "usd_per_million_input": 50,
                                                      "tokens_per_million_input": 900_000}})
    again_paid = settle("paid", **USAGE)
    again_free = settle("free", **USAGE)
    assert (again_paid.tokens_due, again_paid.tokens_debited) == (first_paid.tokens_due, first_paid.tokens_debited) == (6, 6)
    assert again_free.settled_micros == first_free.settled_micros == 12000
    assert AICostRecord.objects.filter(reference="paid").count() == 1
    assert AICostRecord.objects.filter(reference="free").count() == 1
    AICostRecord.objects.filter(reference="paid").delete()
    settle("paid", **USAGE)  # a replay makes sure the metering record exists, without charging again
    assert AICostRecord.objects.filter(reference="paid").count() == 1
    assert token_balance(user) == 94
