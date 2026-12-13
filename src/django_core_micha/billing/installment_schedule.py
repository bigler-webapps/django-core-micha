from calendar import monthrange
from datetime import timezone


def boundary(start, months):
    """Return a UTC calendar boundary derived from the original term start."""
    if start.tzinfo is None:
        raise ValueError("term_start_must_be_aware")
    start = start.astimezone(timezone.utc)
    month = start.month - 1 + months
    year, month = start.year + month // 12, month % 12 + 1
    return start.replace(year=year, month=month, day=min(start.day, monthrange(year, month)[1]))


def windows(start, end):
    if end != boundary(start, 12):
        raise ValueError("invalid_annual_term")
    return [(boundary(start, index), boundary(start, index + 1)) for index in range(12)]
