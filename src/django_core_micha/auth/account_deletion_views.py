"""Routes of the person's own account deletion (DCM-AUTH-19), mixed into ``BaseUserViewSet``.

- ``GET  .../users/current/account-deletion/``: what is open, what is deleted and what
  stays, how this account is confirmed and whether a new address blocks deleting.
- ``POST .../users/current/account-deletion/prepare/``: for an account without a
  password, the person asks to confirm by signing in again.
- ``POST .../users/current/account-deletion/code/``: send the code by mail.
- ``POST .../users/current/account-deletion/``: delete, with ``{"password": ...}`` for an
  account that has one, and always ``{"code": ...}`` (every deletion needs the code).

The rules are in ``account_deletion.py``, the confirmation in
``account_deletion_confirmation.py``, the code in ``account_deletion_mail_code.py``.
"""
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.response import Response

from django_core_micha.auth import account_deletion as deletion
from django_core_micha.auth import account_deletion_confirmation as confirmation
from django_core_micha.auth import account_deletion_history as history
from django_core_micha.auth import account_deletion_mail_code as mail_code
from django_core_micha.auth.account_password import has_password
from django_core_micha.emails.email_texts import get_preferred_language


def _refused(code: str, http_status: int, **extra) -> Response:
    return Response({"code": code, **extra}, status=http_status)


class AccountDeletionActionsMixin:
    def _deletion_policy(self, request):
        """The app's part, or an answer: 404 while the function is off, 403 in a session
        that may not delete (looking as another person, help of the support)."""
        if not deletion.is_enabled():
            return None, _refused("Auth.ACCOUNT_DELETION_NOT_OFFERED", status.HTTP_404_NOT_FOUND)
        try:
            policy = deletion.get_policy()
        except Exception:  # switched on without a usable part: the system check says so at the start
            return None, _refused("Auth.ACCOUNT_DELETION_NOT_OFFERED", status.HTTP_404_NOT_FOUND)
        reason = deletion.session_refusal(request, policy)
        if reason is not None:
            return None, _refused("Auth.ACCOUNT_DELETION_NOT_ALLOWED", status.HTTP_403_FORBIDDEN, reason=reason)
        return policy, None

    # Session authentication only: the browser's cookie is what a foreign page could abuse,
    # so the CSRF check of ``SessionAuthentication`` is always in force here.
    @action(
        detail=False, methods=["get", "post"], url_path="current/account-deletion",
        authentication_classes=[SessionAuthentication],
    )
    def account_deletion(self, request):
        policy, answer = self._deletion_policy(request)
        if answer is not None:
            return answer
        user = request.user
        language = get_preferred_language(user)
        try:
            available_from = history.address_blocked_until(user)
            if request.method == "GET":
                matters = deletion.open_matters(policy, user, language)
                description = deletion.describe(policy, user, language)
                return Response({
                    "offered": True,
                    "can_delete": not matters and available_from is None,
                    "available_from": available_from.isoformat() if available_from else None,
                    "open_matters": [matter.as_dict() for matter in matters],
                    "deleted": list(description.deleted),
                    "kept": list(description.kept),
                    "confirmation": confirmation.confirmation_options(user),
                })
            if available_from is not None:
                raise deletion.NewAddressError(available_from)
            # Before the matters are read: a stored state that is old must not decide either way.
            deletion.refresh_billing_state(user)
            matters = deletion.open_matters(policy, user, language)
            if matters:
                raise deletion.OpenMattersError(matters)
            data = request.data if hasattr(request.data, "get") else {}
            confirmation.verify(request, user, data.get("password"))
            mail_code.check(request, user, data.get("code"))
            deletion.delete_account(user, state_fresh=True)
        except deletion.OpenMattersError as exc:
            return _refused(
                exc.code, exc.status, open_matters=[matter.as_dict() for matter in exc.matters]
            )
        except deletion.NewAddressError as exc:
            return _refused(exc.code, exc.status, available_from=exc.available_from.isoformat())
        except deletion.AccountDeletionError as exc:
            return _refused(exc.code, exc.status)
        except confirmation.ConfirmationRefused as exc:
            return _refused(exc.code, exc.status)
        # The account is gone; so is the session that was signed in to it, and with it
        # the confirmation and the code: only a deletion spends them.
        request.session.flush()
        return Response({"code": "Auth.ACCOUNT_DELETED"}, status=status.HTTP_200_OK)

    @action(
        detail=False, methods=["post"], url_path="current/account-deletion/prepare",
        authentication_classes=[SessionAuthentication],
    )
    def account_deletion_prepare(self, request):
        policy, answer = self._deletion_policy(request)
        if answer is not None:
            return answer
        if has_password(request.user):
            return _refused("Auth.ACCOUNT_DELETION_CONFIRM_WITH_PASSWORD", status.HTTP_409_CONFLICT)
        options = confirmation.confirmation_options(request.user)
        if not options["providers"] and not options["passkey"]:
            return _refused("Auth.ACCOUNT_DELETION_NO_CONFIRMATION_METHOD", status.HTTP_409_CONFLICT)
        confirmation.start_window(request)
        return Response({"expires_in": confirmation.WINDOW_SECONDS, **options})

    @action(
        detail=False, methods=["post"], url_path="current/account-deletion/code",
        authentication_classes=[SessionAuthentication],
    )
    def account_deletion_code(self, request):
        _policy, answer = self._deletion_policy(request)
        if answer is not None:
            return answer
        try:
            mail_code.send(request, request.user, get_preferred_language(request.user))
        except confirmation.ConfirmationRefused as exc:
            return _refused(exc.code, exc.status)
        return Response({"code": "Auth.ACCOUNT_DELETION_CODE_SENT", "expires_in": mail_code.CODE_SECONDS})
