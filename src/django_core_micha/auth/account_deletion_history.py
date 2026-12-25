"""The block after a new address, as far as it matters for deleting an account
(DCM-AUTH-19).

On an open, signed-in device somebody can replace the address the account's mails go to
(and with it the address the one-time code of the deletion goes to). For seven days after
an address was added the account cannot be deleted.

The address is read from the audit event that ``auth/signals.py`` writes, so switching the
deletion on needs ``django_core_micha.auditlog`` (and the records are kept for at least
seven days).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from django.utils import timezone

ADDRESS_ADDED_EVENT = "users.user.email.added"

NEW_ADDRESS_BLOCK = timedelta(days=7)


def address_blocked_until(user) -> datetime | None:
    """From when the account can be deleted, while an address was added to it during the
    last seven days; else None. The address an account was opened with is not "added"."""
    from django_core_micha.auditlog.models import AuditEvent

    added = (
        AuditEvent.objects.filter(actor_id=user.pk, event_type=ADDRESS_ADDED_EVENT)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if added is None:
        return None
    until = added + NEW_ADDRESS_BLOCK
    return until if until > timezone.now() else None
