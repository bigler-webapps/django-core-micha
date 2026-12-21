"""Fetch the app configuration from BCO and keep the last good copy.

A transport failure or an invalid body leaves the stored copy untouched and raises; an unchanged
state (``304`` or an identical body) is answered without a write.
"""

from django.db import transaction

from .app_config import (ConfigError, _expected, bco_configured, local_file, read_local_state,
                         validate_config)
from .transport import EnrollmentTransport


def sync_app_config(*, transport=None):
    """Return ``"updated"``, ``"unchanged"`` or ``"local"``; raise when the state could not be refreshed."""
    from .models import AIConfigState

    if not bco_configured():
        if not local_file():
            raise ConfigError("app_config_not_configured")
        read_local_state()
        return "local"
    existing = AIConfigState.objects.filter(pk=1).first()
    transport = transport or EnrollmentTransport()
    body, etag = transport.get_config(existing.etag if existing and existing.etag else None)
    if body is None:
        if existing is None:
            raise ConfigError("invalid_app_config")
        return "unchanged"
    checked = validate_config(body, **_expected())
    with transaction.atomic():
        row = AIConfigState.objects.select_for_update().filter(pk=1).first()
        if row is not None and row.body == checked and row.etag == etag:
            return "unchanged"
        AIConfigState.objects.update_or_create(pk=1, defaults={
            "app_id": checked["app_id"], "environment": checked["environment"], "etag": etag, "body": checked})
    return "updated"
