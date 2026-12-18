"""Duration-priced (audio second) workloads billed to a team package."""
from dataclasses import replace

import pytest

from django_core_micha.billing.metering import (MeteringError, _fingerprint, release_ai_reservation,
    reserve_ai_duration)
from django_core_micha.billing.metering_settlement import (reverse_ai_settlement, settle_ai_duration,
    settle_ai_reservation)
from django_core_micha.billing.models import AIReservation, TeamBinding, TeamSeat
from django_core_micha.billing.team_billing import (confirm_binding, original_payer, reserve_team_cost,
    reserve_team_duration, team_preview)
from django_core_micha.billing.tests.test_payment_delivery_team import catalogue, recurring_team_sale, team_sale  # noqa: F401
from django_core_micha.billing.tests.test_team_billing import COST, TEAM, purchases  # noqa: F401

pytestmark = pytest.mark.django_db
SPEECH = {"unit": "audio_second", "price_per_audio_second": "0.001", "currency": "CHF"}
DURATION = dict(reference="speech", purpose="transcription", model="speech", max_audio_seconds="10")


@pytest.fixture
def team(purchases, settings):  # noqa: F811
    owner, _, create = purchases
    settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"] = dict(SPEECH)
    ctx, package, _ = create()
    return owner, ctx, package


def bind(owner, ctx, limit=5):
    return confirm_binding(owner, ctx, ceilings={str(owner.pk): limit})


def test_team_duration_reserve_row_and_trusted_settlement(team):
    owner, ctx, package = team
    binding = bind(owner, ctx)
    hold = reserve_team_duration(owner, ctx, **DURATION)
    assert original_payer(hold) == package
    assert hold.reserved_pico == 10**10
    assert hold.pinned_rates == {"unit": "audio_second", "audio_second": "0.001"}
    assert hold.binding == binding and hold.team_member_id == str(owner.pk)
    assert hold.team_operation == _fingerprint(["sample", str(TEAM), "speech"])
    assert hold.team_term == package.term_revision
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.04"
    below = settle_ai_duration(original_payer(hold), "speech", audio_seconds="3.5")
    assert below.charged_pico == 3_500_000_000 and below.overrun_pico == 0
    assert below.carry_after_pico == 3_500_000_000
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.0465"
    above_hold = reserve_team_duration(owner, ctx, **dict(DURATION, reference="over"))
    above = settle_ai_duration(original_payer(above_hold), "over", audio_seconds="12")
    assert above.charged_pico == 10**10 and above.overrun_pico == 2 * 10**9
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.0365"
    reverse_ai_settlement(original_payer(hold), "speech", reason="cancel")
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.04"


def test_team_duration_release_frees_member_allowance(team):
    owner, ctx, _ = team
    bind(owner, ctx)
    hold = reserve_team_duration(owner, ctx, **DURATION)
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.04"
    released = release_ai_reservation(original_payer(hold), "speech", reason="failed")
    assert released.status == "released"
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.05"


def test_team_duration_retry_keeps_pinned_tariff(team, settings):
    owner, ctx, _ = team
    bind(owner, ctx)
    hold = reserve_team_duration(owner, ctx, **DURATION)
    settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]["price_per_audio_second"] = "0.002"
    assert reserve_team_duration(owner, ctx, **DURATION).pk == hold.pk
    settings.AI_MODEL_PRICES_USD_PER_MILLION.pop("speech")
    assert reserve_team_duration(owner, ctx, **dict(DURATION, max_audio_seconds=10)).pk == hold.pk
    result = settle_ai_duration(original_payer(hold), "speech", audio_seconds="2")
    assert result.charged_pico == result.actual_pico == 2_000_000_000
    assert AIReservation.objects.count() == 1


def test_member_ceiling_counts_duration_and_token_spend_together(team):
    owner, ctx, package = team
    bind(owner, ctx, limit=2)
    token = reserve_team_cost(owner, ctx, **dict(COST, reference="token"))
    settle_ai_reservation(original_payer(token), "token", input_tokens=2, output_tokens=0)
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.01"
    hold = reserve_team_duration(owner, ctx, **dict(DURATION, reference="d1"))
    preview = team_preview(owner, ctx)
    assert preview["member_remaining_chf"] == "0" and preview["reason"] == "member_limit"
    with pytest.raises(MeteringError, match="^member_limit$"):
        reserve_team_duration(owner, ctx, **dict(DURATION, reference="d2", max_audio_seconds="1"))
    settle_ai_duration(original_payer(hold), "d1", audio_seconds="4")
    assert team_preview(owner, ctx)["member_remaining_chf"] == "0.006"
    with pytest.raises(MeteringError, match="^member_limit$"):
        reserve_team_duration(owner, ctx, **dict(DURATION, reference="d3", max_audio_seconds="7"))
    assert reserve_team_duration(owner, ctx, **dict(DURATION, reference="d4", max_audio_seconds="6")).pk
    assert AIReservation.objects.filter(account__team_package=package).count() == 3


def test_actor_without_seat_is_refused(team, django_user_model):
    owner, ctx, _ = team
    bind(owner, ctx)
    other = django_user_model.objects.create_user(username="outsider")
    foreign = replace(ctx, member_id=other.pk, authority=False)
    with pytest.raises(MeteringError, match="^team_seat_required$"):
        reserve_team_duration(other, foreign, **DURATION)
    with pytest.raises(MeteringError, match="^team_membership_required$"):
        reserve_team_duration(owner, replace(ctx, active_member=False), **DURATION)
    assert not AIReservation.objects.exists()


def test_token_entry_still_accepts_explicit_token_unit(team):
    owner, ctx, _ = team
    bind(owner, ctx)
    row = reserve_team_cost(owner, ctx, **dict(COST, unit="token"))
    assert row.pinned_rates.get("unit", "token") == "token" and row.team_member_id == str(owner.pk)


def test_optional_arguments_reach_the_reservation(team):
    owner, ctx, _ = team
    bind(owner, ctx)
    row = reserve_team_duration(owner, ctx, **dict(DURATION, reference="opts", source_id="job-7",
                                                    precedence="trial_first"))
    assert row.source_id == "job-7" and row.precedence == "trial_first"


def test_pending_seat_is_not_a_seat(team, django_user_model):
    owner, ctx, package = team
    bind(owner, ctx)
    invitee = django_user_model.objects.create_user(username="invitee")
    TeamSeat.objects.create(package=package, user=invitee, active=False, state="pending")
    with pytest.raises(MeteringError, match="^team_seat_required$"):
        reserve_team_duration(invitee, replace(ctx, member_id=invitee.pk, authority=False), **DURATION)
    assert not AIReservation.objects.exists()


@pytest.mark.parametrize("extra", [{"unit": "audio_second"}, {"max_audio_seconds": "10"}])
def test_token_entry_refuses_duration_request_before_access(team, django_user_model, extra):
    owner, ctx, _ = team
    bind(owner, ctx)
    other = django_user_model.objects.create_user(username="outsider")
    # An actor without a seat would fail the access check; the entry refusal comes first.
    with pytest.raises(MeteringError, match="^team_duration_entry_required$"):
        reserve_team_cost(other, replace(ctx, member_id=other.pk, authority=False), **dict(COST, **extra))
    with pytest.raises(MeteringError, match="^team_duration_entry_required$"):
        reserve_team_cost(owner, ctx, **dict(COST, **extra))
    assert not AIReservation.objects.exists()


def test_direct_duration_reserve_on_team_package_is_refused(team):
    owner, ctx, package = team
    bind(owner, ctx)
    with pytest.raises(MeteringError, match="^team_context_required$"):
        reserve_ai_duration(package, **DURATION)
    assert not AIReservation.objects.exists()


@pytest.mark.parametrize("duration_first", [True, False])
def test_same_reference_across_entry_points_does_not_collide(team, duration_first):
    owner, ctx, _ = team
    bind(owner, ctx)
    token = lambda: reserve_team_cost(owner, ctx, **dict(COST, reference="shared"))  # noqa: E731
    duration = lambda: reserve_team_duration(owner, ctx, **dict(DURATION, reference="shared"))  # noqa: E731
    first, second = (duration, token) if duration_first else (token, duration)
    row = first()
    with pytest.raises(MeteringError, match="^ai_reservation_reference_reused$"):
        second()
    row.refresh_from_db()
    assert AIReservation.objects.get() == row and row.team_member_id == str(owner.pk)
    assert first().pk == row.pk


def test_other_member_on_same_operation_key_conflicts(team, django_user_model):
    owner, ctx, package = team
    bind(owner, ctx)
    other = django_user_model.objects.create_user(username="member")
    TeamSeat.objects.create(package=package, user=other)
    theirs = replace(ctx, member_id=other.pk, authority=False)
    hold = reserve_team_duration(owner, ctx, **DURATION)
    with pytest.raises(MeteringError, match="^team_operation_conflict$"):
        reserve_team_duration(other, theirs, **DURATION)
    with pytest.raises(MeteringError, match="^team_operation_conflict$"):
        reserve_team_cost(other, theirs, **dict(COST, reference="speech"))
    assert AIReservation.objects.get() == hold and TeamBinding.objects.count() == 1
    assert reserve_team_duration(other, theirs, **dict(DURATION, reference="mine")).team_member_id == str(other.pk)
