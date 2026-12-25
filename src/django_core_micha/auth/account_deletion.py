"""A person deletes the own account (DCM-AUTH-19).

Switched on per app (``ACCOUNT_DELETION_ENABLED``, off by default) with the app's own
part (``ACCOUNT_DELETION_POLICY``, a dotted path to a subclass of
``AccountDeletionPolicy``): what has to be settled first, what is deleted and what stays,
and the work the app does in the same step. ``docs/design/account-deletion.md`` is the
contract.

This module holds the rules and the deleting step; the confirmation is in
``account_deletion_confirmation.py``, the block after a new address is in
``account_deletion_history.py``, the code by mail (needed for every deletion) in
``account_deletion_mail_code.py`` and the routes are in ``account_deletion_views.py``.
"""
from __future__ import annotations

import logging
import traceback
from contextlib import nullcontext
from dataclasses import dataclass, field

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.checks import Error
from django.db import transaction
from django.utils.module_loading import import_string

from django_core_micha.auth import account_deletion_history as history

logger = logging.getLogger(__name__)

# Set on a session that was opened through the help of the support (``perform_recovery_login``).
SUPPORT_SESSION_KEY = "dcm_support_session"

SETTING_ENABLED = "ACCOUNT_DELETION_ENABLED"
SETTING_POLICY = "ACCOUNT_DELETION_POLICY"
SETTING_SUBSCRIPTION_PATH = "ACCOUNT_DELETION_SUBSCRIPTION_PATH"
AUDIT_EVENT_TYPE = "users.user.self_deleted"
START_PAGE = "/"  # where billing's open matters lead in a free app that names no subscription page


@dataclass(frozen=True)
class OpenMatter:
    """One thing that has to be settled before the account can be deleted."""

    code: str  # stable, language independent, e.g. "open_invoices"
    title: str
    summary: str  # one sentence
    path: str  # address in the app, starting with "/", where it is settled
    action_label: str  # label of the button that leads there

    def as_dict(self) -> dict:
        return {
            "code": self.code, "title": self.title, "summary": self.summary,
            "path": self.path, "action_label": self.action_label,
        }


@dataclass(frozen=True)
class Description:
    """What the deletion removes and what stays, in the person's language. Nothing that
    stays carries the name."""

    deleted: tuple[str, ...] = field(default_factory=tuple)
    kept: tuple[str, ...] = field(default_factory=tuple)


class AccountDeletionPolicy:
    """The app's part. Subclass it; every method gets the person's language (``de``,
    ``en`` or ``fr``) where text is asked for."""

    def open_matters(self, *, user, language: str) -> list[OpenMatter]:
        """What the person has to settle first; an empty list when nothing is open.
        Asked when the person looks and again at the moment of deleting; if it raises,
        nothing is deleted."""
        raise NotImplementedError

    def describe(self, *, user, language: str) -> Description:
        """What is deleted and what stays without the name."""
        raise NotImplementedError

    def is_impersonating(self, *, request) -> bool:
        """True while somebody looks at the app as another person. An app without such a
        feature answers False."""
        raise NotImplementedError

    def delete_own_data(self, *, user) -> None:
        """The app's own work in the same step (rows of its own, files). Runs inside the
        deletion's transaction before the account goes; register files to be removed with
        ``transaction.on_commit``. If it raises, nothing is deleted."""
        return None


REQUIRED_METHODS = ("open_matters", "describe", "is_impersonating")


class AccountDeletionError(Exception):
    status = 409
    code = "Auth.ACCOUNT_DELETION_BLOCKED"


class OpenMattersError(AccountDeletionError):
    code = "Auth.ACCOUNT_DELETION_OPEN_MATTERS"

    def __init__(self, matters):
        super().__init__("open matters")
        self.matters = matters


class NewAddressError(AccountDeletionError):
    """An address was added to the account too recently."""

    code = "Auth.ACCOUNT_DELETION_NEW_ADDRESS"

    def __init__(self, available_from):
        super().__init__("new address")
        self.available_from = available_from


class CheckFailedError(AccountDeletionError):
    status = 503
    code = "Auth.ACCOUNT_DELETION_CHECK_FAILED"


class BlockedError(AccountDeletionError):
    """Something linked to the account stopped the step; everything stays."""


class AlreadyDeletedError(AccountDeletionError):
    code = "Auth.ACCOUNT_ALREADY_DELETED"


def _frames(exc: BaseException) -> str:
    """Where it failed: file, line and function of every frame. Never the exception's
    message or the source lines: they can carry an address."""
    return " <- ".join(
        f"{frame.filename}:{frame.lineno} in {frame.name}"
        for frame in reversed(traceback.extract_tb(exc.__traceback__))
    )


def is_enabled() -> bool:
    return getattr(settings, SETTING_ENABLED, False) is True


def _policy_class():
    path = getattr(settings, SETTING_POLICY, None)
    if not path or not isinstance(path, str):
        raise ImportError("not set")
    policy_class = import_string(path)
    if not (isinstance(policy_class, type) and issubclass(policy_class, AccountDeletionPolicy)):
        raise TypeError("not an AccountDeletionPolicy")
    return policy_class


def get_policy() -> AccountDeletionPolicy:
    return _policy_class()()


def configuration_check(app_configs, **kwargs):
    """System check: switching it on needs the app's part and the audit log; an app with paid AI and billing
    also needs the address of its subscription page."""
    value = getattr(settings, SETTING_ENABLED, False)
    if not isinstance(value, bool):
        return [Error(f"{SETTING_ENABLED} must be True or False.", id="dcm_auth.E003")]
    if not value:
        return []
    errors = []
    if not apps.is_installed("django_core_micha.auditlog"):
        errors.append(Error(
            f"{SETTING_ENABLED} needs django_core_micha.auditlog: its records say when an address "
            "was added to an account, and the deletion is recorded there.",
            id="dcm_auth.E004",
        ))
    if _billing_installed():
        from django_core_micha.ai_policy.paid_declaration import ai_paid

        path = getattr(settings, SETTING_SUBSCRIPTION_PATH, None)
        if path is None:
            if ai_paid():
                errors.append(Error(
                    f"{SETTING_ENABLED} in an app with paid AI needs {SETTING_SUBSCRIPTION_PATH}: the address "
                    "of the page of the subscription, where a person settles what stops the deletion.",
                    id="dcm_auth.E005",
                ))
        elif not _is_app_path(path):
            errors.append(Error(
                f"{SETTING_SUBSCRIPTION_PATH} must be an address in the app, starting with a single \"/\".",
                id="dcm_auth.E005",
            ))
    try:
        policy_class = _policy_class()
    except (ImportError, TypeError, AttributeError):
        errors.append(Error(
            f"{SETTING_ENABLED} needs {SETTING_POLICY}: the dotted path to the app's subclass of "
            "django_core_micha.auth.account_deletion.AccountDeletionPolicy.",
            id="dcm_auth.E001",
        ))
    else:
        missing = [
            name for name in REQUIRED_METHODS
            if getattr(policy_class, name) is getattr(AccountDeletionPolicy, name)
        ]
        if missing:
            errors.append(Error(
                f"{SETTING_POLICY} must implement {', '.join(missing)}.", id="dcm_auth.E001",
            ))
    return errors


def session_refusal(request, policy: AccountDeletionPolicy) -> str | None:
    """Why this session may not delete the account, or None.

    Not while somebody looks at the app as another person, nor in a session that was
    opened through the help of the support (or is waiting for its recovery)."""
    from django_core_micha.auth.security import get_security_level

    session = getattr(request, "session", None)
    if (session is not None and session.get(SUPPORT_SESSION_KEY)) or get_security_level(request) == "recovery":
        return "support_session"
    try:
        impersonating = policy.is_impersonating(request=request)
    except Exception as exc:
        logger.error(
            "Account deletion: the app could not say whether the person is looked at as another: %s (%s)",
            type(exc).__name__, _frames(exc),
        )
        return "impersonating"
    return "impersonating" if impersonating else None


def offered(request) -> bool:
    """Whether the signed-in person is offered the deletion in this session."""
    if not is_enabled():
        return False
    try:
        policy = get_policy()
    except Exception:
        return False
    return session_refusal(request, policy) is None


def _is_app_path(value) -> bool:
    """An address in the app: starts with a single "/". A browser drops tabs and line breaks from an
    address: "/\\t/host" leads to another site."""
    return (
        isinstance(value, str) and value.startswith("/") and not value.startswith("//") and "\\" not in value
        and not any(char.isspace() or not char.isprintable() for char in value)
    )


def _clean_matter(value) -> OpenMatter:
    if not isinstance(value, OpenMatter):
        raise TypeError("not an OpenMatter")
    for text in (value.code, value.title, value.summary, value.path, value.action_label):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty text")
    if not _is_app_path(value.path):
        raise ValueError("not an address in the app")
    return value


def _billing_installed() -> bool:
    return apps.is_installed("django_core_micha.billing")


def open_matters(policy: AccountDeletionPolicy, user, language: str) -> list[OpenMatter]:
    """The app's open matters, then those of billing (a subscription that is not cancelled, a payment
    that is not finished), from the stored state only: no call to the payment service. The answer of an
    app that fails or answers wrongly is a failed check (nothing is deleted), never "nothing open"."""
    try:
        matters = [_clean_matter(matter) for matter in policy.open_matters(user=user, language=language)]
        if _billing_installed():
            from django_core_micha.billing import account_deletion as billing

            path = getattr(settings, SETTING_SUBSCRIPTION_PATH, None) or START_PAGE
            matters.extend(_clean_matter(matter) for matter in billing.open_matters(user, language, path))
        return matters
    except Exception as exc:
        logger.error("Account deletion: the app's check failed: %s (%s)", type(exc).__name__, _frames(exc))
        raise CheckFailedError("check failed") from exc


def refresh_billing_state(user) -> None:
    """Ask the payment service for the current state of a person who ever started a purchase in this
    app. If it cannot answer, nothing is deleted (``CheckFailedError``). Never inside the deleting
    transaction: no call to the service while the account row is locked."""
    if not _billing_installed():
        return
    from django_core_micha.billing import account_deletion as billing

    try:
        billing.refresh_state(user)
    except Exception as exc:
        logger.error("Account deletion: the payment state could not be read: %s (%s)", type(exc).__name__, _frames(exc))
        raise CheckFailedError("payment state not current") from exc


def describe(policy: AccountDeletionPolicy, user, language: str) -> Description:
    try:
        description = policy.describe(user=user, language=language)
        if not isinstance(description, Description):
            raise TypeError("not a Description")
        for text in (*description.deleted, *description.kept):
            if not isinstance(text, str):
                raise TypeError("not text")
        if _billing_installed():
            from django_core_micha.billing import account_deletion as billing

            deleted, kept = billing.describe(user, language)
            description = Description(deleted=(*description.deleted, *deleted), kept=(*description.kept, *kept))
        return description
    except Exception as exc:
        logger.error("Account deletion: the app's description failed: %s (%s)", type(exc).__name__, _frames(exc))
        raise CheckFailedError("description failed") from exc


def _stored_sessions():
    """``(session_key, data)`` of every stored, unexpired session; empty where sessions
    are not in the database (the person's other sessions then end with the account, see
    ``delete_account``)."""
    if not apps.is_installed("django.contrib.sessions"):
        return
    from django.contrib.sessions.models import Session
    from django.utils import timezone

    for stored in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        try:
            yield stored.session_key, stored.get_decoded()
        except Exception:
            continue


def _session_keys_of(user_pk) -> list[str]:
    return [
        key for key, data in _stored_sessions()
        if str(data.get("_auth_user_id")) == str(user_pk)
    ]


def _end_sessions(keys: list[str]) -> None:
    from importlib import import_module

    store = import_module(settings.SESSION_ENGINE).SessionStore
    for key in keys:
        try:
            store(session_key=key).delete()
        except Exception as exc:
            logger.warning("Account deletion: a session could not be removed: %s", type(exc).__name__)


def _after_commit(user_pk, email: str, language: str) -> None:
    """What follows the committed deletion; nothing here raises. Every stored session is
    read, so this runs after the commit, when no row is locked any more."""
    try:
        _end_sessions(_session_keys_of(user_pk))
    except Exception as exc:
        logger.warning("Account deletion: the person's sessions could not be read: %s", type(exc).__name__)
    if not email:
        return
    try:
        from django_core_micha.invitations.emails import send_account_deleted_email

        send_account_deleted_email(email=email, language=language)
    except Exception as exc:
        # Nothing about the deletion depends on the mail; the log never names the address.
        logger.warning("Account deletion: the confirmation mail was not sent: %s (%s)", type(exc).__name__, _frames(exc))


def _file_removal_first():
    """The messaging's removal of stored files is registered for the commit before any
    callback of the app, so nothing the app registers can keep it from running."""
    if not apps.is_installed("django_core_micha.messaging"):
        return nullcontext()
    from django_core_micha.messaging.attachments import removal_queued_first

    return removal_queued_first()


def delete_account(user, *, state_fresh: bool = False) -> None:
    """Delete the account and everything of the person in the core, or nothing.

    First, outside the transaction, the payment state of a person who ever started a purchase is asked
    fresh (``refresh_billing_state``; ``state_fresh`` says the caller did so a moment ago).

    One transaction: the row is locked (two devices at once: the second finds the account
    gone), the open matters (the stored state of billing, no call to the payment service) and the
    block after a new address are asked again, the app does its work, billing ends the seats of the
    person's team and removes the invitations to the address, the audit record is written and the account is deleted. What the
    library or an app links to the account with its own rules on deleting (a protected
    link, a failing check) stops the step: everything stays. Afterwards a mail goes to
    the address and the person's other sessions end.

    The confirmation is not spent here: the caller ends the session once this returns.
    """
    from django_core_micha.auditlog.audit_context import suppress_model_audit
    from django_core_micha.auditlog.models import AuditEvent
    from django_core_micha.emails.email_texts import get_preferred_language

    policy = get_policy()
    if not state_fresh:
        refresh_billing_state(user)
    language = get_preferred_language(user)
    email = user.email or ""
    user_model = get_user_model()  # ``request.user`` is a lazy wrapper: its type is not the model
    committed = []

    def after_commit(user_pk):
        committed.append(True)
        _after_commit(user_pk, email, language)

    try:
        # No automatic model audit in here: its records of the rows that go with the
        # account would keep the person's values and name an account that is going as actor.
        with suppress_model_audit(), transaction.atomic(), _file_removal_first():
            locked = user_model._default_manager.select_for_update().filter(pk=user.pk).first()
            if locked is None:
                raise AlreadyDeletedError("gone")
            # Registered before anything of the app runs: a callback of the app that fails
            # after the commit cannot keep this one from running.
            user_pk = locked.pk
            transaction.on_commit(lambda: after_commit(user_pk))
            matters = open_matters(policy, locked, language)
            if matters:
                raise OpenMattersError(matters)
            available_from = history.address_blocked_until(locked)
            if available_from is not None:
                raise NewAddressError(available_from)
            if _billing_installed():
                from django_core_micha.billing import account_deletion as billing

                # A resume asked of the payment service may have reached it after the state was read.
                if billing.resume_in_flight(locked):
                    raise CheckFailedError("resume in flight")
            policy.delete_own_data(user=locked)
            if _billing_installed():
                from django_core_micha.billing import account_deletion as billing

                billing.leave_billing(locked)
            # Who and when only: the owner deleted the account. No name, no address.
            AuditEvent.objects.create(actor=None, event_type=AUDIT_EVENT_TYPE, metadata={})
            locked.delete()
    except AccountDeletionError:
        raise
    except Exception as exc:
        if committed:  # the account is gone: what failed is a step after the commit
            logger.error("Account deleted; a step after the deletion failed: %s (%s)", type(exc).__name__, _frames(exc))
            return
        logger.error("Account deletion stopped, nothing was deleted: %s (%s)", type(exc).__name__, _frames(exc))
        raise BlockedError("blocked") from exc
