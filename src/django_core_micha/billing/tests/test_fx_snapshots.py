from datetime import datetime, timedelta, timezone

import pytest

from django_core_micha.billing.fx import FxError, accept_fx_snapshot, chf_pico, pin_fx_snapshot


NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def payload(**changes):
    data = {"provider": "bco", "base": "USD", "quote_date": "2026-12-12",
            "published_at": "2026-12-13T12:00:00Z", "effective_at": "2026-12-13T12:00:00Z",
            "rates": {"CHF": "0.90", "EUR": "0.75"}, "revision": 1}
    data.update(changes)
    return data


@pytest.mark.django_db
def test_replay_and_restore_revision_contract():
    first, created = accept_fx_snapshot(payload(), now=NOW)
    assert created
    replay, created = accept_fx_snapshot(payload(), now=NOW + timedelta(days=1))
    assert not created and replay.pk == first.pk and replay.published_at == first.published_at
    with pytest.raises(FxError, match="^fx_conflicting_revision$"):
        accept_fx_snapshot(payload(rates={"CHF": "0.8"}), now=NOW)
    second, _ = accept_fx_snapshot(payload(revision=3), now=NOW)
    with pytest.raises(FxError, match="^fx_revision_regressed$"):
        accept_fx_snapshot(payload(revision=2), now=NOW)
    assert second.revision == 3
    with pytest.raises(ValueError, match="immutable_record"):
        second.save()
    with pytest.raises(ValueError, match="immutable_record"):
        second.delete()


@pytest.mark.django_db
@pytest.mark.parametrize("changes", [
    {"base": "EUR"}, {"rates": {}}, {"rates": {"CHF": "0"}},
    {"rates": {"CHF": "NaN"}}, {"rates": {"CHF": 0.9}},
    {"published_at": "2026-12-13T12:00:01Z"}, {"revision": 0},
])
def test_invalid_snapshots_do_not_write(changes):
    from django_core_micha.billing.models import FxRateSnapshot
    with pytest.raises(FxError, match="^fx_snapshot_invalid$"):
        accept_fx_snapshot(payload(**changes), now=NOW)
    assert not FxRateSnapshot.objects.exists()


@pytest.mark.django_db
def test_selection_age_currency_and_conversion():
    with pytest.raises(FxError, match="^fx_quote_missing$"):
        pin_fx_snapshot("USD", now=NOW)
    first, _ = accept_fx_snapshot(payload(), now=NOW)
    assert pin_fx_snapshot("EUR", now=NOW + timedelta(hours=72)) == first
    with pytest.raises(FxError, match="^fx_quote_stale$"):
        pin_fx_snapshot("USD", now=NOW + timedelta(hours=72, seconds=1))
    assert pin_fx_snapshot("CHF", now=NOW + timedelta(days=100)) is None
    with pytest.raises(FxError, match="^fx_currency_unsupported$"):
        pin_fx_snapshot("GBP", now=NOW)
    assert chf_pico("2", "EUR", first.rates) == 2400000000000
    assert chf_pico("2", "USD", first.rates) == 1800000000000
    later, _ = accept_fx_snapshot(payload(revision=2, effective_at="2026-12-13T13:00:00Z", rates={"CHF": "0.91"}), now=NOW)
    assert pin_fx_snapshot("USD", now=NOW) == first
    assert pin_fx_snapshot("USD", now=NOW + timedelta(hours=1)) == later
    with pytest.raises(FxError, match="^fx_currency_unsupported$"):
        pin_fx_snapshot("EUR", now=NOW + timedelta(hours=1))


@pytest.mark.django_db
def test_quote_date_cannot_follow_publication_date():
    with pytest.raises(FxError, match='^fx_snapshot_invalid$'):
        accept_fx_snapshot(payload(quote_date='2026-12-14'), now=NOW)
    with pytest.raises(FxError, match='^fx_quote_missing$'):
        pin_fx_snapshot('USD', now=NOW)
    earlier, _ = accept_fx_snapshot(payload(), now=NOW)
    equal, _ = accept_fx_snapshot(payload(quote_date='2026-12-13'), now=NOW)
    assert earlier.quote_date < equal.quote_date
    assert pin_fx_snapshot('USD', now=NOW) == equal
