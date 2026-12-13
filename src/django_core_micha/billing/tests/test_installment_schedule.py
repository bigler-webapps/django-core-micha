from datetime import datetime, timezone
import pytest
from django_core_micha.billing.installment_schedule import boundary, windows


def dt(year, month, day):
    return datetime(year, month, day, 13, 45, tzinfo=timezone.utc)


def test_january_end_all_twelve_windows():
    start = dt(2024, 1, 31)
    rows = windows(start, dt(2025, 1, 31))
    assert len(rows) == 12
    assert [due.day for due, _ in rows] == [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    assert all(expiry == boundary(start, i + 1) for i, (_, expiry) in enumerate(rows))
    assert rows[-1][1] == dt(2025, 1, 31)


def test_leap_day_is_clamped_from_original_start():
    start = dt(2024, 2, 29)
    assert boundary(start, 1) == dt(2024, 3, 29)
    assert boundary(start, 12) == dt(2025, 2, 28)
    assert windows(start, dt(2025, 2, 28))[-1][1] == dt(2025, 2, 28)
    with pytest.raises(ValueError):
        windows(start, dt(2025, 3, 1))
