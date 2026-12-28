"""The HTML alternative of the account mails, in the look of the notification mails."""
import logging

from . import email_texts


logger = logging.getLogger(__name__)


def render_account_mail_html(kind, *, url, user=None, language=None, **values) -> str | None:
    """HTML for ``registration``, ``invite``, ``reset``, ``recovery``, ``deleted`` (no link) or
    ``deletion_code`` or ``reauthentication_code`` (no link, take ``code``).

    Returns None if it cannot be drawn: the plain-text mail with its link still goes out.
    """
    try:
        from django_core_micha.notifications.email_layout import render_email
        from django_core_micha.notifications.mail_parts import MailParts

        if language is None:
            language = (
                email_texts.get_preferred_language(user) if user is not None
                else email_texts.get_pending_registration_language()
            )
        language = language if language in email_texts.SUPPORTED_LANGUAGES else "en"
        context = {**email_texts.account_context(url, user), **values}
        text = {
            key: value.format(**context)
            for key, value in email_texts.ACCOUNT_TEXTS[kind][language].items()
        }
        parts = MailParts(
            heading=text["heading"], action_label=text["button"], note=text["note"],
            preview=text["preview"],
            reason=email_texts.FOOTER_OF_KIND.get(kind, email_texts.ACCOUNT_FOOTER)[language].format(**context),
            link_as_text=True,
        )
        return render_email(text["subject"], text["intro"], url, language, parts=parts)[1]
    except Exception:
        logger.warning("Account mail is sent as plain text only", exc_info=True)
        return None
