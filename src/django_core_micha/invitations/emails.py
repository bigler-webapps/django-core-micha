from django.apps import apps
from django.conf import settings
from django.core.mail import EmailMessage, EmailMultiAlternatives
import logging

from django_core_micha.emails import email_texts
from django_core_micha.emails.account_mail_html import render_account_mail_html

logger = logging.getLogger(__name__)


def _account_message(*, html, **kwargs) -> EmailMessage:
    """Plain text with the link, plus the HTML alternative if it could be drawn."""
    if not html:
        return EmailMessage(**kwargs)
    message = EmailMultiAlternatives(**kwargs)
    message.attach_alternative(html, "text/html")
    return message

def send_pending_registration_email(*, email: str, url: str, language: str | None = None) -> None:
    """S13: deliver the confirm-link for a pending-registration token.

    Unlike ``send_invite_or_reset_email`` this does not require a DB ``User``
    instance — the user does not exist yet at this point in the flow.
    """
    language = email_texts.get_pending_registration_language(language)
    subject, body = email_texts.render_pending_registration_email(email, url, language)

    if getattr(settings, "ENV_TYPE", "") == "local":
        logger.info("[LOCAL] Pending-Registration-Mail an %s: %s", email, url)
        return

    from_email = getattr(settings, "INVITATIONS_FROM_EMAIL", None)
    reply_to = getattr(settings, "INVITATIONS_REPLY_TO", None)

    headers = {}
    if reply_to:
        headers["Reply-To"] = reply_to

    message = _account_message(
        html=render_account_mail_html("registration", url=url, language=language),
        subject=subject,
        body=body,
        from_email=from_email,
        to=[email],
        headers=headers,
    )
    message.send(fail_silently=False)


def send_account_deleted_email(*, email: str, language: str | None = None) -> None:
    """DCM-AUTH-19: confirm to the address that the account is deleted.

    Written after the account is gone, so it takes the address and the language and
    nothing else: no name, no link. A failure raises; the caller decides (the deletion
    stands either way) and must not log the address.
    """
    language = email_texts.get_pending_registration_language(language)
    subject, body = email_texts.render_deleted_email(language)

    if getattr(settings, "ENV_TYPE", "") == "local":
        logger.info("[LOCAL] Account-deleted mail not sent")
        return

    from_email = getattr(settings, "INVITATIONS_FROM_EMAIL", None)
    reply_to = getattr(settings, "INVITATIONS_REPLY_TO", None)
    headers = {"Reply-To": reply_to} if reply_to else {}
    message = _account_message(
        html=render_account_mail_html("deleted", url="", language=language),
        subject=subject,
        body=body,
        from_email=from_email,
        to=[email],
        headers=headers,
    )
    message.send(fail_silently=False)


def send_account_deletion_code_email(*, email: str, code: str, language: str | None = None) -> None:
    """DCM-AUTH-19: the one-time code for deleting the account. No name, no link. A
    failure raises; the caller answers that nothing was sent and must not log the address.
    """
    language = email_texts.get_pending_registration_language(language)
    subject, body = email_texts.render_deletion_code_email(code, language)

    if getattr(settings, "ENV_TYPE", "") == "local":
        logger.info("[LOCAL] Account-deletion code: %s", code)
        return

    from_email = getattr(settings, "INVITATIONS_FROM_EMAIL", None)
    reply_to = getattr(settings, "INVITATIONS_REPLY_TO", None)
    headers = {"Reply-To": reply_to} if reply_to else {}
    message = _account_message(
        html=render_account_mail_html("deletion_code", url="", language=language, code=code),
        subject=subject,
        body=body,
        from_email=from_email,
        to=[email],
        headers=headers,
    )
    message.send(fail_silently=False)


def send_reauthentication_code_email(*, email: str, code: str, language: str | None = None) -> None:
    """The one-time code that confirms a change of the account. No name, no
    link. A failure raises; the caller must not log the address.
    """
    language = email_texts.get_pending_registration_language(language)
    subject, body = email_texts.render_reauthentication_code_email(code, language)

    if getattr(settings, "ENV_TYPE", "") == "local":
        logger.info("[LOCAL] Confirmation code: %s", code)
        return

    from_email = getattr(settings, "INVITATIONS_FROM_EMAIL", None)
    reply_to = getattr(settings, "INVITATIONS_REPLY_TO", None)
    headers = {"Reply-To": reply_to} if reply_to else {}
    message = _account_message(
        html=render_account_mail_html("reauthentication_code", url="", language=language, code=code),
        subject=subject,
        body=body,
        from_email=from_email,
        to=[email],
        headers=headers,
    )
    message.send(fail_silently=False)


def send_invite_or_reset_email(*, user, url, is_new_user: bool) -> None:
    """
    Generic helper: nimmt User + Link, holt sich Texte aus dem emails Modul
    und schickt die Mail raus.
    """
    if is_new_user:
        subject, body = email_texts.render_invite_email(user, url)
    else:
        subject, body = email_texts.render_reset_email(user, url)

    if getattr(settings, "ENV_TYPE", "") == "local":
        if not is_new_user:
            capture_enabled = (
                getattr(settings, "TEST_MANAGEMENT_ENABLED", False) is True
                and apps.is_installed("django_core_micha.test_management")
            )
            try:
                from django_core_micha.test_management.mail_capture import capture_password_reset
                captured = capture_password_reset(user, url, body=body)
            except Exception:
                logger.warning("test_management_mail_capture_failed")
                captured = False
            if captured:
                logger.info("[LOCAL] Password reset message captured")
                return
            if capture_enabled:
                # In an isolated run, never fall back to logging the private reset URL.
                return
        logger.info(
            "[LOCAL] Invite/Reset-Mail an %s: %s",
            user.email,
            url,
        )
        return

    from_email = getattr(settings, "INVITATIONS_FROM_EMAIL", None)
    reply_to = getattr(settings, "INVITATIONS_REPLY_TO", None)

    headers = {}
    if reply_to:
        headers["Reply-To"] = reply_to

    email = _account_message(
        html=render_account_mail_html("invite" if is_new_user else "reset", url=url, user=user),
        subject=subject,
        body=body,
        from_email=from_email,  # None DEFAULT_FROM_EMAIL
        to=[user.email],
        headers=headers,
    )
    email.send(fail_silently=False)
