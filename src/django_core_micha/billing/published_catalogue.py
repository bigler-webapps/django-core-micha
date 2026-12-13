"""Accept externally supplied, revisioned catalogue snapshots."""
import hashlib
import json

from django.db import connection, transaction

from .models import PublishedCatalogue


class CatalogueError(ValueError):
    """A stable published-catalogue validation code."""


def accept_catalogue_snapshot(*, app, scope, revision, content):
    """Record a delivered snapshot; never generate a revision locally.

    Callers must validate the offer contents before invoking this function.
    """
    if (not isinstance(app, str) or not app or len(app) > 80
            or scope not in ("offers", "packages")
            or type(revision) is not int or not 1 <= revision <= 2147483647
            or not isinstance(content, dict)):
        raise CatalogueError("catalogue_invalid")
    try:
        encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
        normalized = json.loads(encoded)
    except (TypeError, ValueError, OverflowError) as exc:
        raise CatalogueError("catalogue_invalid") from exc
    identity = hashlib.sha256(encoded.encode()).hexdigest()
    with transaction.atomic():
        if connection.vendor == "postgresql":
            digest = hashlib.sha256(f"{app}\0{scope}".encode()).digest()
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [int.from_bytes(digest[:8], "big", signed=True)])
        rows = PublishedCatalogue.objects.filter(app=app, scope=scope)
        latest = rows.order_by("-revision").first()
        if latest and revision < latest.revision:
            raise CatalogueError("catalogue_revision_regressed")
        if latest and revision == latest.revision:
            if latest.content_id != identity:
                raise CatalogueError("catalogue_conflicting_revision")
            return latest, False
        return PublishedCatalogue.objects.create(app=app, scope=scope, revision=revision,
            content=normalized, content_id=identity), True
