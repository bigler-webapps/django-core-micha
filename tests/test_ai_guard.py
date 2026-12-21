import pytest

from django_core_micha.ai_policy import ai_guard
from django_core_micha.ai_policy.ai_guard import AIUsageDenied, price_card, release, reserve, settle, usage_state
from django_core_micha.ai_policy.models import AIGuardReservation, UserBillingGroup
from django_core_micha.billing.models import AICostRecord, TokenEntry
from django_core_micha.billing.services import InsufficientTokens, grant_tokens, token_balance
from tests.ai_config_support import PRICE, SELLING, caps, store_config

pytestmark = pytest.mark.django_db

# 1000 input + 1000 output tokens cost 2000 + 10000 = 12000 USD micros and 1 + 5 = 6 tokens at PRICE.
CALL = {"max_input_tokens": 1000, "max_output_tokens": 1000}
USAGE = {"input_tokens": 1000, "output_tokens": 1000}


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user("member")


def denied(user, reference="r", **kwargs):
    kwargs = {"model": "m-std", **CALL, **kwargs}
    with pytest.raises(AIUsageDenied) as error:
        reserve(user, reference=reference, purpose="chat", **kwargs)
    return error.value.code


def admit(user, reference, **kwargs):
    return reserve(user, reference=reference, purpose="chat", **{"model": "m-std", **CALL, **kwargs})


def test_each_denial_code_is_raised_in_its_situation(user):
    store_config(served=False)
    assert denied(user) == "not_served"
    store_config(models=[{"id": "m-std", "family": "openai", "tier": "standard", "efforts": ["low"], "default_effort": "low"},
                         {"id": "m-nop", "family": "openai", "tier": "schnell", "efforts": ["low"], "default_effort": "low"}])
    assert denied(user, model="other") == "model_not_released"
    assert denied(user, model="m-nop") == "unpriced_route"
    assert denied(user, max_input_tokens=None) == "unpriced_route"  # an unbounded cost is not priced
    store_config(groups=caps(user=0))
    assert denied(user) == "monthly_cap_reached"
    store_config(catalogue=SELLING)
    grant_tokens(user, 5, reference="g1", purpose="test")
    assert denied(user) == "insufficient_tokens"  # needs 6
    grant_tokens(user, 1, reference="g2", purpose="test")
    admit(user, "ok-1")
    assert denied(user, reference="ok-2") == "insufficient_tokens"  # the open reservation holds the 6 tokens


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
                     "pays_with_tokens": False}
    admit(user, "e", max_input_tokens=1000, max_output_tokens=0)  # 2000 micros fit the remainder
    assert denied(user, reference="f", max_input_tokens=1000, max_output_tokens=1000) == "monthly_cap_reached"


def test_user_paying_tokens_in_a_selling_app_is_not_limited_by_the_cap(user):
    store_config(catalogue=SELLING, groups=caps(user=0.001))
    grant_tokens(user, 1000, reference="g", purpose="test")
    for ref in ("a", "b", "c"):
        assert admit(user, ref).mode == "tokens"
        settle(ref, **USAGE)
    assert token_balance(user) == 1000 - 3 * 6
    state = usage_state(user)
    assert state["pays_with_tokens"] is True and state["used_usd"] == 0.0


def test_privileged_and_operator_debit_no_tokens_even_in_a_selling_app(user, django_user_model):
    store_config(catalogue=SELLING)
    UserBillingGroup.objects.create(user=user, group="privileged")
    boss = django_user_model.objects.create_superuser("boss", password="x")
    for who, group in ((user, "privileged"), (boss, "operator")):
        row = admit(who, f"free-{group}")
        assert (row.mode, row.group) == ("free", group)
        settle(row.reference, **USAGE)
        assert usage_state(who)["pays_with_tokens"] is False
    assert not TokenEntry.objects.filter(kind="debit").exists()


def test_user_is_free_up_to_the_cap_in_an_app_that_does_not_sell(user):
    store_config(catalogue=[])
    row = admit(user, "free-user")
    assert row.mode == "free"
    settle("free-user", **USAGE)
    assert not TokenEntry.objects.filter(kind="debit").exists()
    assert usage_state(user)["used_usd"] == 0.012


def test_settle_is_idempotent_and_replay_after_a_price_refresh_charges_nothing_more(user):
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


def test_team_routes_the_token_payment_to_reserve_team_cost(user, monkeypatch):
    store_config(catalogue=SELLING)
    seen = {}

    class Held:
        pk = 77

    def fake_reserve(actor, context, **request):
        seen.update(actor=actor, context=context, **request)
        return Held()

    monkeypatch.setattr("django_core_micha.billing.team_billing.reserve_team_cost", fake_reserve)
    context = object()
    row = admit(user, "team-1", team=context)
    assert seen["actor"] == user and seen["context"] is context
    assert (seen["reference"], seen["model"], seen["max_input_tokens"], seen["max_output_tokens"]) == ("team-1", "m-std", 1000, 1000)
    assert (row.mode, row.team_reservation_id) == ("team", 77)
    assert usage_state(user)["used_usd"] == 0.0

    def exhausted(actor, context, **request):
        raise InsufficientTokens("insufficient_tokens")

    monkeypatch.setattr("django_core_micha.billing.team_billing.reserve_team_cost", exhausted)
    assert denied(user, reference="team-2", team=context) == "insufficient_tokens"
    assert not AIGuardReservation.objects.filter(reference="team-2").exists()


def test_price_card_and_usage_state(user):
    store_config(catalogue=SELLING)
    assert price_card("m-std") == PRICE
    assert price_card("other") is None
    assert usage_state(user) == {"group": "user", "cap_usd": 10.0, "used_usd": 0.0, "remaining_usd": 10.0,
                                 "pays_with_tokens": True}
    assert ai_guard.CODES == ("not_served", "model_not_released", "monthly_cap_reached", "insufficient_tokens",
                              "unpriced_route")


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


class _Held:
    pk = 77


def _fake_team_billing(monkeypatch):
    from types import SimpleNamespace

    from django_core_micha.billing import metering, metering_settlement, team_billing
    from django_core_micha.billing.models import AIReservation

    calls = {}
    monkeypatch.setattr(team_billing, "reserve_team_cost", lambda actor, context, **request: _Held())
    monkeypatch.setattr(team_billing, "original_payer", lambda reservation: "package")
    monkeypatch.setattr(AIReservation, "objects", SimpleNamespace(get=lambda pk: SimpleNamespace(pk=pk)))

    def fake_settle(package, reference, **usage):
        calls["settle"] = (package, reference, usage)
        return SimpleNamespace(tokens_debited=6)

    def fake_release(package, reference, *, reason):
        calls["release"] = (package, reference, reason)

    monkeypatch.setattr(metering_settlement, "settle_ai_reservation", fake_settle)
    monkeypatch.setattr(metering, "release_ai_reservation", fake_release)
    return calls


def test_settle_and_release_on_the_team_branch(user, monkeypatch):
    store_config(catalogue=SELLING)
    calls = _fake_team_billing(monkeypatch)
    context = object()
    admit(user, "team-settle", team=context)
    row = settle("team-settle", **USAGE)
    assert (row.mode, row.status, row.tokens_debited, row.overrun_tokens) == ("team", "settled", 6, 0)
    package, reference, usage = calls["settle"]
    assert (package, reference) == ("package", "team-settle")
    assert (usage["input_tokens"], usage["output_tokens"]) == (1000, 1000)

    admit(user, "team-release", team=context)
    released = release("team-release", reason="blocked before dispatch")
    assert released.status == "released"
    assert calls["release"] == ("package", "team-release", "blocked before dispatch")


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


def test_cap_month_is_the_assistants_calendar_month():
    from django.utils import timezone

    from django_core_micha.ai_policy.cap_ledger import month_start
    from django_core_micha.assistant.limit import period_window

    now = timezone.now()
    assert timezone.localtime(period_window("month", now)[0]).date() == month_start(now)
