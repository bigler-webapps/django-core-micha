"""The daily run: at most one mail per person, and push for important reminders."""
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.utils import timezone

from ..daily_queue import DAILY, OPEN_STATES
from ..delivery import EmailOutcome, _send_email, _send_push
from ..models import Notification, NotificationDelivery, NotificationRecipient, PushSubscription
from ..prefs import get_important_level, is_channel_enabled
from .claims import (  # noqa: F401  (the claim functions stay importable from here)
    _get_digest_delivery_with_retry, _record_on_other_members, _release_claims, _transition_claim,
    recover_digest_claim,
)
from .digest_mail import _compose_daily_mail, _message_level, _push_message
from .registry import get_todo_config, iter_candidate_users_fns, iter_registered_todo_types
from .service import derive_todos_for_user


logger = logging.getLogger(__name__)
THRESHOLD_T1, THRESHOLD_T2, THRESHOLD_T3 = "t1", "t2", "t3"
PRE_DUE_LEAD_DAYS = 1
MESSAGE_MAX_AGE = timedelta(days=3)
_STATUS = {
    EmailOutcome.ACCEPTED: "sent", EmailOutcome.FAILED: "failed",
    EmailOutcome.NOT_ATTEMPTED: "not_attempted", EmailOutcome.UNCERTAIN: "uncertain",
}


@dataclass(frozen=True)
class DigestRunSummary:
    users_scanned: int
    digests_sent: int
    threshold_records_created: int


@dataclass
class _Reminder:
    recipient: NotificationRecipient
    config: object
    level: str
    active: bool

    @property
    def notification(self):
        return self.recipient.notification


def _seed_due(notification):
    """Read the already fresh materialized due display value as an aware datetime."""

    value = getattr(notification, "_todo_due_at", None)
    return value


def _crosses_pre_due_threshold(due_at, now) -> bool:
    return due_at is not None and now >= due_at - timedelta(days=PRE_DUE_LEAD_DAYS)


def _new_thresholds(notifications_for_group, already_sent: set[str], now) -> tuple[str, ...]:
    thresholds = []
    if notifications_for_group and THRESHOLD_T1 not in already_sent:
        thresholds.append(THRESHOLD_T1)
    if THRESHOLD_T2 not in already_sent and any(
        _crosses_pre_due_threshold(_seed_due(notification), now) for notification in notifications_for_group
    ):
        thresholds.append(THRESHOLD_T2)
    if THRESHOLD_T3 not in already_sent and any(
        notification.content.get("severity") == "overdue" for notification in notifications_for_group
    ):
        thresholds.append(THRESHOLD_T3)
    return tuple(thresholds)


def _user_key(user):
    return (user._meta.label_lower, user.pk)


def _candidate_users(now):
    users = {}
    for candidate_users_fn in iter_candidate_users_fns():
        for user in candidate_users_fn(now):
            users[_user_key(user)] = user
    return list(users.values())


def _waiting_rows():
    return NotificationDelivery.objects.filter(
        channel="email", digest_threshold=DAILY, status__in=OPEN_STATES, claim_token__isnull=True,
    )


def _reconcile_todo_overlays(user, emitted_recipients) -> None:
    """Remove this user's stale todo overlays without affecting another recipient."""

    emitted_notification_ids = {recipient.notification_id for recipient in emitted_recipients}
    stale_recipients = NotificationRecipient.objects.filter(
        user=user,
        notification__category="todo",
    ).exclude(notification_id__in=emitted_notification_ids)
    retained_types = [
        type_key for type_key in iter_registered_todo_types()
        if get_todo_config(type_key).retain_stale_overlays
    ]
    stale_recipients = stale_recipients.exclude(notification__notification_type__in=retained_types)
    stale_notification_ids = list(stale_recipients.values_list("notification_id", flat=True))
    stale_recipients.delete()
    if stale_notification_ids:
        Notification.objects.filter(pk__in=stale_notification_ids, category="todo").annotate(
            recipient_count=Count("recipients")
        ).filter(recipient_count=0).delete()


def _is_dismissed(user, config, recipient) -> bool:
    return bool(config.is_dismissed and config.is_dismissed(user, recipient))


def _reminder_groups(user, emitted_recipients) -> list[list[_Reminder]]:
    """Reminders that count together; dismissed ones stay for the sent history."""
    groups = {}
    for recipient in sorted(emitted_recipients, key=lambda row: row.pk):
        notification = recipient.notification
        config = get_todo_config(notification.notification_type)
        reminder = _Reminder(
            recipient=recipient,
            config=config,
            level=getattr(notification, "_todo_level", None) or notification.category,
            active=recipient.dismissed_at is None and recipient.done_at is None
            and not _is_dismissed(user, config, recipient),
        )
        if config.group_key:
            key = ("app", config.group_key(user, notification))
        else:
            key = ("own", notification.content_type_id, notification.object_id, notification.notification_type)
        groups.setdefault(key, []).append(reminder)
    return list(groups.values())


def _allowed(user, reminder, channel) -> bool:
    if channel == "push" and reminder.level != get_important_level():
        return False
    if channel == "email" and not getattr(user, "email", ""):
        return False
    return is_channel_enabled(user, reminder.level, channel)


def _sent_before(user, group, channel) -> set[str]:
    sent = set(
        NotificationDelivery.objects.filter(
            recipient_id__in=[reminder.recipient.pk for reminder in group],
            channel=channel, digest_threshold__in=[THRESHOLD_T1, THRESHOLD_T2, THRESHOLD_T3],
        ).exclude(status__in=["failed", "not_attempted"]).values_list("digest_threshold", flat=True)
    )
    hooks = {id(r.config.sent_thresholds): r.config.sent_thresholds for r in group if r.config.sent_thresholds}
    for hook in hooks.values():
        sent |= set(hook(user, [reminder.notification for reminder in group], channel))
    return sent


def _claim_reminders(user, groups, channel, now, claims) -> list[tuple[list, list]]:
    """Claim what is newly due for one channel; returns (members, deliveries) per group.

    Each claim is added to ``claims`` as soon as it is taken, so the caller can release it.
    """
    claimed = []
    for group in groups:
        members = [r for r in group if r.active and _allowed(user, r, channel)]
        if not members:
            continue
        try:
            already_sent = _sent_before(user, group, channel)
        except Exception:
            # A failing app hook skips its group; earlier claims must still be used.
            logger.exception("Todo sent history could not be read for user %s", user.pk)
            continue
        thresholds = _new_thresholds([r.notification for r in members], already_sent, now)
        if all(r.config.send_once for r in members):
            thresholds = () if already_sent else thresholds[:1]
        deliveries = []
        for threshold in thresholds:
            extra = {} if channel == "email" else {"channel": channel}
            delivery, acquired = _get_digest_delivery_with_retry(
                recipient=members[0].recipient, threshold=threshold, **extra,
            )
            if acquired:
                deliveries.append(delivery)
                claims.append(delivery)
        if deliveries:
            claimed.append((members, deliveries))
    return claimed


def _still_eligible(user, members, channel, now) -> list[_Reminder]:
    """The last check directly before sending; choices and state are read again."""
    open_ids = set(
        NotificationRecipient.objects.filter(
            pk__in=[reminder.recipient.pk for reminder in members],
            dismissed_at__isnull=True, done_at__isnull=True, notification__resolved_at__isnull=True,
        ).values_list("pk", flat=True)
    )
    return [
        r for r in members
        if r.recipient.pk in open_ids
        and _allowed(user, r, channel)
        and not _is_dismissed(user, r.config, r.recipient)
        and (r.config.may_send is None or r.config.may_send(user, r.recipient, channel, now))
    ]


def _message_is_open(delivery, now) -> bool:
    """Not yet seen, not closed, and not so old that it would be backlog."""
    if delivery.created_at < now - MESSAGE_MAX_AGE:
        return False
    return NotificationRecipient.objects.filter(
        Q(notification__expires_at__isnull=True) | Q(notification__expires_at__gt=now),
        pk=delivery.recipient_id, seen_at__isnull=True, dismissed_at__isnull=True,
        done_at__isnull=True, notification__resolved_at__isnull=True,
    ).exists()


def _claim_messages(user, now, claims) -> None:
    """Expire what is no longer open; add each claim to ``claims`` as soon as it is taken."""
    has_address = bool(getattr(user, "email", ""))
    rows = _waiting_rows().filter(recipient__user=user).select_related("recipient__notification")
    for row in rows.order_by("created_at", "pk"):
        if not _message_is_open(row, now):
            _waiting_rows().filter(pk=row.pk).update(status="expired")
        elif has_address and is_channel_enabled(user, _message_level(row), "email"):
            delivery, acquired = _get_digest_delivery_with_retry(recipient=row.recipient, threshold=DAILY)
            if acquired:
                claims.append(delivery)


def _send_daily_mail(user, groups, now) -> tuple[int, int]:
    """Send one mail with both parts; returns (mails sent, threshold records claimed)."""
    claims, active, reminders, messages, listed = [], [], [], [], []
    try:
        reminder_claims = _claim_reminders(user, groups, "email", now, claims)
        records = len(claims)
        _claim_messages(user, now, claims)
        message_claims = claims[records:]
        if not claims:
            return 0, records
        for members, deliveries in reminder_claims:
            eligible = _still_eligible(user, members, "email", now)
            started = [d for d in deliveries if eligible and _transition_claim(d, "claimed", "sending")]
            if started:
                active += started
                reminders += eligible
                listed.append((eligible, started))
        for delivery in message_claims:
            if (_message_is_open(delivery, now) and is_channel_enabled(user, _message_level(delivery), "email")
                    and _transition_claim(delivery, "claimed", "sending")):
                active.append(delivery)
                messages.append(delivery)
        mail = _compose_daily_mail(user, reminders, messages) if active else None
    except Exception:
        _release_claims(claims, "claimed", "sending")
        raise
    _release_claims(claims, "claimed")
    if mail is None:
        return 0, records
    try:
        outcome = _send_email(**mail, users=[user], bypass_preference_check=True).get(
            user.id, EmailOutcome.NOT_ATTEMPTED
        )
    except Exception:
        logger.exception("Todo digest email outcome uncertain for user %s", user.pk)
        outcome = EmailOutcome.UNCERTAIN
    status = _STATUS[outcome]
    sent_at = now if status == "sent" else None
    for delivery in active:
        _transition_claim(delivery, "sending", status, sent_at=sent_at)
    for members, deliveries in listed:
        _record_on_other_members(members, deliveries, status, sent_at)
    return int(status == "sent"), records


def _send_reminder_push(user, groups, now) -> int:
    """Push newly due reminders of the important level; returns threshold records claimed."""
    if not get_important_level() or not PushSubscription.objects.filter(user=user).exists():
        return 0
    claims = []
    try:
        for members, deliveries in _claim_reminders(user, groups, "push", now, claims):
            try:
                eligible = _still_eligible(user, members, "push", now)
                message = _push_message(user, eligible) if eligible else None
            except Exception:
                logger.exception("Todo push could not be built for user %s", user.pk)
                message = None
            if message is None:
                _release_claims(deliveries, "claimed")
                continue
            active = []
            try:
                for delivery in deliveries:
                    if _transition_claim(delivery, "claimed", "sending"):
                        active.append(delivery)
            except Exception:
                _release_claims(active, "sending")
                raise
            if not active:
                continue
            try:
                outcomes = _send_push(**message, users=[user], bypass_preference_check=True)
                outcome = (outcomes or {}).get(user.id, EmailOutcome.NOT_ATTEMPTED)
            except Exception:
                logger.exception("Todo push outcome uncertain for user %s", user.pk)
                outcome = EmailOutcome.UNCERTAIN
            status = _STATUS[outcome]
            sent_at = now if status == "sent" else None
            for delivery in active:
                _transition_claim(delivery, "sending", status, sent_at=sent_at)
            _record_on_other_members(eligible, active, status, sent_at)
    finally:
        # Only rows not yet handed to the transport; a row in "sending" may have gone out.
        _release_claims(claims, "claimed")
    return len(claims)


def send_todo_digests(now: datetime | None = None) -> DigestRunSummary:
    """Send each person at most one mail with what is newly due and waiting.

    Delivery rows are claimed *before* sending (racing against a concurrent run via
    the existing partial-unique-constraint retry), and only for channels the person's
    choices allow — a threshold is never marked "sent" for a recipient who never
    received anything, so a later opt-in still catches up correctly. Each channel
    records its thresholds on its own.
    """

    resolved_now = now or timezone.now()
    digests_sent = threshold_records_created = 0
    users = {_user_key(user): user for user in _candidate_users(resolved_now)}
    reminder_users = set(users)
    for user in get_user_model().objects.filter(pk__in=_waiting_rows().values("recipient__user_id")):
        users.setdefault(_user_key(user), user)
    for key, user in users.items():
        try:
            groups = []
            if key in reminder_users:
                emitted_recipients = derive_todos_for_user(user, resolved_now)
                _reconcile_todo_overlays(user, emitted_recipients)
                groups = _reminder_groups(user, emitted_recipients)
        except Exception:
            logger.exception("Todo digest scan failed for user %s", user.pk)
            continue
        try:
            sent, records = _send_daily_mail(user, groups, resolved_now)
            digests_sent += sent
            threshold_records_created += records
        except Exception:
            logger.exception("Todo digest mail failed for user %s", user.pk)
        try:
            threshold_records_created += _send_reminder_push(user, groups, resolved_now)
        except Exception:
            logger.exception("Todo digest push failed for user %s", user.pk)
    return DigestRunSummary(len(users), digests_sent, threshold_records_created)
