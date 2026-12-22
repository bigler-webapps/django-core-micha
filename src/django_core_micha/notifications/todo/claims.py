"""Claims on delivery rows, so that two runs never send the same thing."""
import uuid

from django.db import IntegrityError, transaction

from ..daily_queue import OPEN_STATES
from ..models import NotificationDelivery


def _get_digest_delivery_with_retry(*, recipient, threshold, channel="email"):
    """Acquire a unique claim; only queued, failed or explicitly released rows can be taken.

    Claimed and sending rows never expire automatically: a live worker must not
    overlap a retry. Use recover_digest_claim only after the worker is known dead.
    """
    token = uuid.uuid4()
    try:
        with transaction.atomic():
            delivery, created = NotificationDelivery.objects.get_or_create(
                recipient=recipient, channel=channel, digest_threshold=threshold,
                defaults={"status": "claimed", "claim_token": token},
            )
    except IntegrityError:
        delivery = NotificationDelivery.objects.get(recipient=recipient, channel=channel, digest_threshold=threshold)
        created = False
    if created:
        return delivery, True
    acquired = NotificationDelivery.objects.filter(pk=delivery.pk, status__in=OPEN_STATES, claim_token__isnull=True).update(status="claimed", claim_token=token)
    if acquired:
        delivery.status, delivery.claim_token = "claimed", token
    return delivery, bool(acquired)


def recover_digest_claim(delivery_id, claim_token):
    """Recover a confirmed-dead worker: pre-attempt retries; in-flight is uncertain.

    Legacy pending rows have unknown transport history and require reconciliation.
    Never call this merely because a worker is slow.
    """
    rows = NotificationDelivery.objects.filter(pk=delivery_id, digest_threshold__isnull=False, claim_token=claim_token)
    if rows.filter(status="claimed").update(status="not_attempted", claim_token=None):
        return "not_attempted"
    if rows.filter(status="sending").update(status="uncertain", claim_token=None):
        return "uncertain"
    return None


def _transition_claim(delivery, previous, status, *, sent_at=None):
    fields = {"status": status}
    if status not in ("claimed", "sending"):
        fields["claim_token"] = None
    if sent_at is not None:
        fields["sent_at"] = sent_at
    return NotificationDelivery.objects.filter(pk=delivery.pk, claim_token=delivery.claim_token, status=previous).update(**fields)


def _record_on_other_members(members, deliveries, status, sent_at) -> None:
    """Note a group's thresholds on every listed member, not only on the claim holder.

    The claim holder may stop being derived, which removes its rows. A send that is to be
    retried records nothing here.
    """
    if status not in ("sent", "uncertain"):
        return
    fields = {"status": status, "sent_at": sent_at}
    for delivery in deliveries:
        for member in members:
            if member.recipient.pk == delivery.recipient_id:
                continue
            key = {
                "recipient": member.recipient, "channel": delivery.channel,
                "digest_threshold": delivery.digest_threshold,
            }
            _, created = NotificationDelivery.objects.get_or_create(**key, defaults=fields)
            if not created:
                NotificationDelivery.objects.filter(
                    **key, status__in=OPEN_STATES, claim_token__isnull=True,
                ).update(**fields)


def _release_claims(deliveries, *states) -> None:
    """Give back what is still held in one of ``states``; nothing was sent for it."""
    for delivery in deliveries:
        for state in states:
            _transition_claim(delivery, state, "not_attempted")
