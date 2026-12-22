"""Domain-agnostic WebSocket, browser-push, and email notification delivery."""
import json
import logging
import smtplib
from dataclasses import replace
from enum import Enum

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from rest_framework.renderers import JSONRenderer

from .models import NotificationPreference, PushSubscription

try:
    from pywebpush import WebPushException, webpush
except ImportError:  # pragma: no cover - dependency is optional at import time
    webpush = None  # type: ignore[assignment]
    WebPushException = Exception  # type: ignore[misc, assignment]


logger = logging.getLogger(__name__)


class EmailOutcome(str, Enum):
    ACCEPTED = "accepted"
    FAILED = "failed"
    NOT_ATTEMPTED = "not_attempted"
    UNCERTAIN = "uncertain"


# NOTIF-13 envelope discriminator: identifies this domain's WS payloads so a
# Layer-1 realtime primitive (ucm's subscribe(envelope, handler)) can route a
# second stream (e.g. messaging) without misreading it as a notification.
# Additive only — existing fields (`type`, etc.) are unchanged, so a client
# that predates this contract keeps working exactly as before.
NOTIFICATION_ENVELOPE = "notification"


def notification_envelope(payload):
    """Wrap a notification WS payload with the shared `envelope` discriminator.

    Producers should build their payload dict as before and pass it through
    this helper instead of hand-rolling the envelope field, so the contract
    stays in one place.
    """
    return {**payload, "envelope": NOTIFICATION_ENVELOPE}


def push_to_users(users, payload):
    """Send a payload to every recipient's isolated notification WS group."""
    recipients = list(users or [])
    if not recipients:
        return
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        channel_layer = get_channel_layer()
    except Exception as exc:
        logger.warning("Notification channel layer unavailable: %s", exc)
        return
    if channel_layer is None:
        return

    # The Redis channel layer uses msgpack, which cannot encode Django-native
    # values such as datetime, Decimal, UUID, or lazy translation objects.
    # Use the same encoder as REST so the WebSocket and HTTP contracts match.
    try:
        payload = json.loads(JSONRenderer().render(payload))
    except Exception as exc:
        logger.error(
            "WebSocket notification payload encoding failed (frame_type=%r, payload_keys=%s): %s",
            payload.get("type") or payload.get("kind"),
            list(payload.keys()),
            exc,
            exc_info=True,
        )
        return

    for user in recipients:
        try:
            async_to_sync(channel_layer.group_send)(
                f"notifications_user_{user.id}",
                {"type": "message", "payload": payload},
            )
        except Exception as exc:
            logger.error(
                "WebSocket notification failed for user %s (frame_type=%r, payload_keys=%s): %s",
                user.id,
                payload.get("type") or payload.get("kind"),
                list(payload.keys()),
                exc,
                exc_info=True,
            )


def deliver_push_email(*, title, body, url, users):
    """Deliver opted-in browser push and email without coupling to a domain."""
    recipients = list(users or [])
    if not recipients:
        return
    try:
        _send_email(title=title, body=body, url=url, users=recipients)
    except Exception as exc:  # Defensive isolation around future implementation changes.
        logger.warning("Email notification fan-out failed: %s", exc)
    try:
        _send_push(title=title, body=body, url=url, users=recipients)
    except Exception as exc:  # Defensive isolation around future implementation changes.
        logger.warning("Browser-push notification fan-out failed: %s", exc)


def _full_url(url):
    if not url or url.startswith(("http://", "https://")):
        return url
    return f"{getattr(settings, 'PUBLIC_ORIGIN', '').rstrip('/')}{url}"


def _send_email(
    *, title, body, url, users, bypass_preference_check=False, presentation=None, parts=None, intro=None,
):
    """Email recipients who explicitly opted in; isolate each recipient.

    ``bypass_preference_check`` is for callers (the notification router) that have
    already resolved channel eligibility themselves — it skips the redundant
    opt-in re-check here, which would otherwise silently drop a recipient the
    router deliberately forced past their opt-out for a critical notification.

    ``parts`` adds the optional parts of the layout. ``intro`` replaces ``body`` as the
    leading text of the mail ("" shows none).
    """
    recipients = list(users or [])
    outcomes = {user.id: EmailOutcome.NOT_ATTEMPTED for user in recipients}
    if bypass_preference_check:
        opted_in_ids = {user.id for user in recipients}
    else:
        try:
            opted_in_ids = set(
                NotificationPreference.objects.filter(
                    user_id__in=[user.id for user in recipients], email_opt_in=True
                ).values_list("user_id", flat=True)
            )
        except Exception as exc:
            logger.warning("Could not resolve email notification preferences: %s", exc)
            return outcomes

    from .email_layout import _safe_url, render_email
    from .dispatch import _recipient_language
    from .mail_parts import list_subject

    # Historical plain-text format for a valid destination; an unusable one is omitted.
    full_url = _full_url(url)
    legacy_text = f"{body}\n\n{full_url}".strip() if full_url and _safe_url(url) else body

    for user in recipients:
        if user.id not in opted_in_ids or not getattr(user, "email", ""):
            continue
        try:
            language = _recipient_language(user, app_profile_fallback=True)
            subject, mail_parts = title, parts
            if parts is not None and parts.items and not parts.heading:
                # An immediate message with a list: the app's title heads the mail.
                subject = list_subject([item.name for item in parts.items], language)
                mail_parts = replace(parts, heading=title)
            text_body, html_body = render_email(
                subject, body if intro is None else intro, url, language, presentation, legacy_text, mail_parts,
            )
            message = EmailMultiAlternatives(
                subject=subject,
                body=text_body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[user.email],
            )
            message.attach_alternative(html_body, "text/html")
            count = message.send(fail_silently=False)
            outcomes[user.id] = EmailOutcome.ACCEPTED if count else EmailOutcome.FAILED
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
            outcomes[user.id] = EmailOutcome.FAILED
            logger.warning("Email notification rejected for user %s: %s", user.id, exc)
        except Exception as exc:
            outcomes[user.id] = EmailOutcome.UNCERTAIN
            logger.warning("Email notification outcome uncertain for user %s: %s", user.id, exc)
    return outcomes


_PUSH_PLAINTEXT_BUDGET = 3800


def _push_payload(*, title, body, url, extras=None):
    """Return a bounded UTF-8 browser-push payload without exposing fallback details."""

    payload = {"title": title, "body": body, "url": url}
    extras = dict(extras or {})

    def serialized(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    def size(value):
        return len(serialized(value).encode("utf-8"))

    for key in ("icon", "badge", "tag", "renotify", "actions", "done_token"):
        if key in extras:
            payload[key] = extras[key]
    # Optional presentation must never prevent the legacy notification from arriving.
    for key in ("actions", "done_token", "renotify", "badge", "icon", "tag"):
        if size(payload) <= _PUSH_PLAINTEXT_BUDGET:
            break
        payload.pop(key, None)
    if not any(action.get("action") == "done" for action in payload.get("actions", [])):
        payload.pop("done_token", None)
    elif not payload.get("done_token"):
        payload.pop("done_token", None)
        payload["actions"] = [action for action in payload["actions"] if action.get("action") != "done"]
    if size(payload) > _PUSH_PLAINTEXT_BUDGET:
        payload["body"] = ""
        if size(payload) > _PUSH_PLAINTEXT_BUDGET:
            raise ValueError("Push title and URL exceed the plaintext budget")
        low, high = 0, len(body)
        while low < high:
            middle = (low + high + 1) // 2
            payload["body"] = body[:middle]
            if size(payload) <= _PUSH_PLAINTEXT_BUDGET:
                low = middle
            else:
                high = middle - 1
        payload["body"] = body[:low]
    return serialized(payload)


def _send_push(*, title, body, url, users, bypass_preference_check=False, extras=None):
    """Send browser push to opted-in subscriptions; remove expired ones.

    ``bypass_preference_check`` is for callers (the notification router) that have
    already resolved channel eligibility themselves — see ``_send_email``.

    Returns one ``EmailOutcome`` per user id: accepted if any device took the message.
    """
    recipients = list(users or [])
    outcomes = {user.id: EmailOutcome.NOT_ATTEMPTED for user in recipients}
    vapid_private = getattr(settings, "VAPID_PRIVATE_KEY", "")
    vapid_email = getattr(settings, "VAPID_CLAIM_EMAIL", "")
    if not vapid_private:
        return outcomes
    if webpush is None:
        logger.warning("pywebpush is not installed; browser-push delivery skipped")
        return outcomes

    try:
        if bypass_preference_check:
            subscriptions = PushSubscription.objects.filter(
                user_id__in=[user.id for user in recipients]
            )
        else:
            opted_in_ids = set(
                NotificationPreference.objects.filter(
                    user_id__in=[user.id for user in recipients], push_opt_in=True
                ).values_list("user_id", flat=True)
            )
            subscriptions = PushSubscription.objects.filter(user_id__in=opted_in_ids)
    except Exception as exc:
        logger.warning("Could not resolve browser-push subscriptions: %s", exc)
        return outcomes

    try:
        payload = _push_payload(title=title, body=body, url=url, extras=extras)
    except ValueError:
        # An unsendably large title/URL must not abort the caller's remaining recipients and channels.
        logger.warning("Browser-push notification skipped: title and URL exceed the payload budget")
        return outcomes

    def record(user_id, outcome):
        # One accepting device is enough; an unclear attempt outranks a clear failure.
        rank = [EmailOutcome.NOT_ATTEMPTED, EmailOutcome.FAILED, EmailOutcome.UNCERTAIN, EmailOutcome.ACCEPTED]
        if rank.index(outcome) > rank.index(outcomes.get(user_id, EmailOutcome.NOT_ATTEMPTED)):
            outcomes[user_id] = outcome

    for subscription in subscriptions:
        try:
            webpush(
                subscription_info={
                    "endpoint": subscription.endpoint,
                    "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
                },
                data=payload,
                vapid_private_key=vapid_private,
                vapid_claims={"sub": f"mailto:{vapid_email}"},
            )
            record(subscription.user_id, EmailOutcome.ACCEPTED)
        except WebPushException as exc:
            response = getattr(exc, "response", None)
            if response is not None and getattr(response, "status_code", None) == 410:
                try:
                    PushSubscription.objects.filter(pk=subscription.pk).delete()
                except Exception as delete_exc:
                    logger.warning("Could not delete expired push subscription: %s", delete_exc)
            else:
                record(subscription.user_id, EmailOutcome.FAILED)
                logger.warning("Browser-push notification failed for user %s: %s", subscription.user_id, exc)
        except Exception as exc:
            record(subscription.user_id, EmailOutcome.UNCERTAIN)
            logger.warning("Browser-push notification failed for user %s: %s", subscription.user_id, exc)
    return outcomes
