"""Hand messages to the daily mail, and keep them apart from immediate e-mail."""
from django.db import IntegrityError, transaction

from .models import NotificationDelivery


DAILY = "daily"
# States in which nothing has reached, or is about to reach, the person.
OPEN_STATES = ("queued", "failed", "not_attempted")


def queue_for_daily_mail(recipient, level) -> None:
    """Record that ``recipient`` gets this message with the daily mail, once."""
    at_once = NotificationDelivery.objects.filter(
        recipient=recipient, channel="email", digest_threshold__isnull=True,
    ).exclude(status__in=["failed", "not_attempted"])
    if at_once.exists():
        return
    try:
        with transaction.atomic():
            delivery, created = NotificationDelivery.objects.get_or_create(
                recipient=recipient, channel="email", digest_threshold=DAILY,
                defaults={"status": "queued", "level": level},
            )
    except IntegrityError:
        return
    if not created and delivery.level != level:
        NotificationDelivery.objects.filter(
            pk=delivery.pk, status__in=OPEN_STATES, claim_token__isnull=True,
        ).update(level=level)


def has_daily_rows(notification) -> bool:
    """Whether the daily mail holds this message for anybody."""
    return NotificationDelivery.objects.filter(
        recipient__notification=notification, channel="email", digest_threshold=DAILY,
    ).exists()


def withdraw_from_daily_mail(recipient) -> bool:
    """Prepare an immediate e-mail; False when the daily mail already took the message."""
    queued = NotificationDelivery.objects.filter(recipient=recipient, channel="email", digest_threshold=DAILY)
    if not queued.exists():
        return True
    queued.filter(status__in=[*OPEN_STATES, "expired"], claim_token__isnull=True).delete()
    return not queued.exists()
