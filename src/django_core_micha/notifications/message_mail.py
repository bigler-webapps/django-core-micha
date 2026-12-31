"""Turn what an app put into a message into the parts of its e-mail.

``content["email"]`` is optional and may carry ``greeting`` (bool), ``items`` (list of
``name``, ``context``, ``due``, ``due_kind``, ``amount``, ``link``), ``quote`` and
``quote_label_key``, ``action_label_key``, ``reason_key``, ``settings_url``, ``preview_key``
and ``bad_news``.
"""
from .mail_parts import MailItem, MailParts, format_due_date, labels
from .prefs import get_mail_footer
from .text_registry import resolve_notification_text


def resolve_text(key, language, params) -> str:
    """A registered text for ``key``, else the key itself; never fails a mail."""
    if not isinstance(key, str) or not key:
        return ""
    template = resolve_notification_text(key, language) or key
    try:
        return template.format(**params)
    except Exception:
        return key


def _string(value) -> str:
    return value if isinstance(value, str) else ""


def greeting_for(user, language) -> str:
    first_name = str(getattr(user, "first_name", "") or "").strip()
    return " ".join(value for value in (labels(language)["hello"], first_name) if value)


def _translation(key, language, params) -> str:
    """The formatted registered text for ``key``; empty if there is none or it cannot be filled."""
    if not isinstance(key, str) or not key:
        return ""
    template = resolve_notification_text(key, language)
    try:
        return template.format(**params) if template else ""
    except Exception:
        return ""


def item_from(data, language, params, fallback_name="") -> MailItem:
    """Build a list item from a mapping such as a reminder's content.

    The name is the first of: the registered text of ``title_key``, ``name``, ``title``,
    ``fallback_name``. An unregistered ``title_key`` may be a frontend key, so it is used as
    a template only if all of these are empty.
    """
    title_key = data.get("title_key")
    name = (
        _translation(title_key, language, params)
        or _string(data.get("name"))
        or _string(data.get("title"))
        or fallback_name
        or resolve_text(title_key, language, params)
    )
    return MailItem(
        name=name,
        context=_string(data.get("context")),
        due=format_due_date(data.get("due"), language, data.get("due_kind")),
        amount=_string(data.get("amount")),
        url=_string(data.get("link")),
    )


def footer_parts(level, language, params, *, reason_key=None, settings_url="") -> tuple[str, str]:
    """Reason and settings page for an e-mail decided by ``level``; empty if none is known."""
    footer = get_mail_footer(level)
    reason_key = reason_key or (footer.reason_key if footer else None)
    settings_url = settings_url or (footer.settings_url if footer else "")
    reason = resolve_text(reason_key, language, params) if reason_key else ""
    if not reason and settings_url:
        reason = labels(language)["reason"]
    return reason, settings_url


def message_parts(content, *, user, language, params, level) -> MailParts | None:
    """The parts of one immediate message, or None for a mail without any."""
    email = content.get("email")
    email = email if isinstance(email, dict) else {}
    reason, settings_url = footer_parts(
        level, language, params,
        reason_key=email.get("reason_key"), settings_url=_string(email.get("settings_url")),
    )
    if not email and not reason:
        return None
    items = email.get("items")
    return MailParts(
        greeting=greeting_for(user, language) if email.get("greeting") else "",
        items=[item_from(item, language, params) for item in items if isinstance(item, dict)]
        if isinstance(items, list) else [],
        quote=_string(email.get("quote")),
        quote_label=resolve_text(email.get("quote_label_key"), language, params),
        action_label=resolve_text(email.get("action_label_key"), language, params),
        preview=resolve_text(email.get("preview_key"), language, params),
        bad_news=bool(email.get("bad_news")),
        reason=reason,
        settings_url=settings_url,
    )
