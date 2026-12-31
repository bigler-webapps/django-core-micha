"""The content of the daily mail and of the reminder push."""
from ..dispatch import _recipient_language, _render_content
from ..email_layout import _safe_url
from ..mail_parts import MailParts, format_due_date, labels, list_subject
from ..message_mail import footer_parts, greeting_for, item_from
from ..prefs import get_important_level, get_mail_footer


def _params(content) -> dict:
    params = content.get("params")
    return params if isinstance(params, dict) else {}


def _reminder_item(reminder, language):
    notification = reminder.notification
    return item_from(
        notification.content, language, _params(notification.content),
        fallback_name=notification.notification_type,
    )


def _message_level(delivery):
    return delivery.level or delivery.recipient.notification.category


def _message_items(user, delivery, language) -> list:
    notification = delivery.recipient.notification
    content = notification.content
    email = content.get("email")
    supplied = email.get("items") if isinstance(email, dict) else None
    if isinstance(supplied, list) and any(isinstance(item, dict) for item in supplied):
        return [item_from(item, language, _params(content)) for item in supplied if isinstance(item, dict)]
    title, body, link = _render_content(content, user, app_profile_fallback=True)
    return [item_from(
        {"name": title, "title": content.get("title"), "context": content.get("context") or body,
         "due": content.get("due"), "due_kind": content.get("due_kind"),
         "amount": content.get("amount"), "link": link},
        language, {}, fallback_name=notification.notification_type,
    )]


def _compose_daily_mail(user, reminders, messages) -> dict:
    """Arguments for ``_send_email``: reminders of the important level come first."""
    language = _recipient_language(user, app_profile_fallback=True)
    important = get_important_level()
    entries = [
        (reminder.level, _reminder_item(reminder, language))
        for reminder in sorted(reminders, key=lambda r: r.level != important)
    ]
    for delivery in sorted(messages, key=lambda row: _message_level(row) != important):
        entries += [(_message_level(delivery), item) for item in _message_items(user, delivery, language)]
    items = [item for _, item in entries]
    footer_level = next((level for level, _ in entries if get_mail_footer(level)), None)
    reason, settings_url = footer_parts(footer_level, language, {})
    return {
        "title": list_subject([item.name for item in items], language, reminders=not messages),
        "body": "\n".join(f"- {item.name}" for item in items),
        "url": None,
        "intro": "",
        "parts": MailParts(
            heading=labels(language)["heading"], greeting=greeting_for(user, language),
            items=items, reason=reason, settings_url=settings_url,
        ),
    }


def _push_message(user, members) -> dict:
    language = _recipient_language(user, app_profile_fallback=True)
    items = [_reminder_item(reminder, language) for reminder in members]
    first = items[0]
    # ``due_kind`` words the mail only; a push always says when something is due.
    due = format_due_date(members[0].notification.content.get("due"), language)
    return {
        "title": list_subject([item.name for item in items], language, reminders=True),
        "body": ", ".join(value for value in (first.context, due, first.amount) if value),
        # A relative link stays relative; only its safety is checked.
        "url": first.url if _safe_url(first.url) else "/",
    }
