"""The mails that tell a person their account changed, in the look of the other account mails."""
import logging
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from . import email_texts
from .security_notice_texts import ADDRESS_NOTICES, ADVICE, NOTICE_TEXTS, ROW_LABELS


logger = logging.getLogger(__name__)


def _provider_name(context) -> str:
    provider = context.get("provider")
    return " ".join(str(getattr(provider, "name", None) or provider or "").split())


def _rows(template_prefix, context, language, moment):
    """Label and value of what changed, then when."""
    labels = ROW_LABELS[language]
    rows = []
    if template_prefix == "account/email/email_changed":
        rows = [(labels["old"], context.get("from_email", "")), (labels["new"], context.get("to_email", ""))]
    elif template_prefix == "account/email/email_deleted":
        rows = [(labels["removed"], context.get("deleted_email", ""))]
    return [(label, str(value)) for label, value in rows if value] + [(labels["when"], moment)]


def _moment(context, language) -> str:
    from django_core_micha.notifications.mail_parts import write_moment

    stamp = context.get("timestamp") or timezone.now()
    return write_moment(timezone.localtime(stamp, ZoneInfo(settings.TIME_ZONE)), language)


def _html(subject, title, intro, rows, advice, footer, language):
    """None if it cannot be drawn: the plain-text mail still goes out."""
    try:
        from django_core_micha.notifications.email_layout import render_email
        from django_core_micha.notifications.mail_parts import MailParts

        parts = MailParts(heading=title, note=advice, reason=footer)
        return render_email(subject, intro, "", language, presentation=(intro, rows, None), parts=parts)[1]
    except Exception:
        logger.warning("Security mail is sent as plain text only", exc_info=True)
        return None


def build_security_mail(template_prefix, email, context, from_email) -> EmailMultiAlternatives | None:
    """The mail for one of the notices of the library, or None for a notice that is not known."""
    texts = NOTICE_TEXTS.get(template_prefix)
    if texts is None:
        return None
    user = context.get("user")
    language = (
        email_texts.get_preferred_language(user) if user is not None
        else email_texts.get_pending_registration_language()
    )
    values = {"project_name": email_texts.get_project_name(), "provider": _provider_name(context)}
    title, intro = (text.format(**values) for text in texts[language])
    advice = ADVICE["address" if template_prefix in ADDRESS_NOTICES else "password"][language].format(**values)
    footer = email_texts.ACCOUNT_FOOTER[language].format(**values)
    rows = _rows(template_prefix, context, language, _moment(context, language))

    subject = " ".join(f"{title} – {values['project_name']}".split())
    facts = "\n".join(f"{label}: {value}" for label, value in rows)
    body = f"{intro}\n\n{facts}\n\n{advice}\n\n{footer}\n"
    message = EmailMultiAlternatives(subject, body, from_email, [email])
    html = _html(subject, title, intro, rows, advice, footer, language)
    if html:
        message.attach_alternative(html, "text/html")
    return message
