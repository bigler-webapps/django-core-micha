# django_core_micha/invitations/mixins.py
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from django.db import connections
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from allauth.account.models import EmailAddress

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from django_core_micha.auth.permissions import (
    can_act_on_user,
    has_invite_admin_rights,
    IsInviteAdminOrSuperuser,
)
from django_core_micha.auth.policy import get_policy_state
from django_core_micha.auth.throttles import CoreScopedRateThrottle, _BodyKeyedScopedRateThrottle
from django_core_micha.emails.email_texts import get_pending_registration_language
from .serializers import InviteUserSerializer
from .emails import send_invite_or_reset_email
from .tokens import invite_token_generator

User = get_user_model()
logger = logging.getLogger(__name__)
_reset_mail_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dcm-reset-mail")


def _deliver_reset(user, url):
    try:
        send_invite_or_reset_email(user=user, url=url, is_new_user=False)
    except Exception:
        logger.exception("Password reset delivery failed")
    finally:
        connections.close_all()


def set_account_language(user, language: str) -> bool:
    """Store the language in the profile; False if there is no profile that has one."""
    profile = getattr(user, "profile", None)
    if profile is None or not hasattr(profile, "language"):
        return False
    profile.language = language
    profile.save(update_fields=["language"])
    return True


@contextmanager
def new_account_language(user, language: str | None):
    """Give a new account its language, around the steps that may create its profile.

    Apps create the profile when the user is saved, or only in one of these steps.
    A profile that exists beforehand is set first, so the steps see the language.
    ``language`` is None for an account that is in use: it keeps its own.
    """
    if language is None:
        yield
        return
    stored = set_account_language(user, language)
    yield
    if not stored and not set_account_language(user, language):
        # user.profile can still hold the earlier "no profile" answer.
        set_account_language(type(user)._default_manager.get(pk=user.pk), language)


class InviteActionsMixin:
    """
    Bietet:
      - POST /invite/         (Admin-Invite)
      - POST /reset-request/  (Passwort vergessen)
      - GET  /<pk>/invite-link/ (Admin-Link)
    """

    invite_serializer_class = InviteUserSerializer
    

    def _get_invite_serializer(self, *args, **kwargs):
        return self.invite_serializer_class(*args, **kwargs)
    
    def get_throttles(self):
        # Set throttle_scope based on action & user before throttling is evaluated.
        if getattr(self, "action", None) == "reset_request":
            self.throttle_scope = "password_reset"
        elif getattr(self, "action", None) == "invite":
            self.throttle_scope = "invite_admin"
        else:
            self.throttle_scope = None

        throttles = super().get_throttles()
        if getattr(self, "action", None) == "reset_request":
            if "password_reset" in CoreScopedRateThrottle.THROTTLE_RATES and not any(
                isinstance(item, ScopedRateThrottle)
                and not isinstance(item, _BodyKeyedScopedRateThrottle)
                for item in throttles
            ):
                throttles.append(CoreScopedRateThrottle())
        return throttles

    def _mark_invited_profile(self, user, *, created: bool) -> None:
        profile = getattr(user, "profile", None)
        if not profile:
            return

        if created and hasattr(profile, "is_new"):
            profile.is_new = True

        if hasattr(profile, "is_invited"):
            profile.is_invited = True

        profile.save()

    def _build_frontend_url(self, request, user, *, is_new_user: bool) -> str:
        if is_new_user:
            token = invite_token_generator.make_token(user)
        else:
            token = default_token_generator.make_token(user)
        uid = urlsafe_base64_encode(force_bytes(user.pk))

        base = request.build_absolute_uri("/").rstrip("/")
        if is_new_user:
            path = f"/invite/{uid}/{token}/"
        else:
            path = f"/reset/{uid}/{token}/"

        return f"{base}{path}"

    # ------------------------------------------------------------------ #
    # 1) Kombinierter Invite-Endpoint                                   #
    # ------------------------------------------------------------------ #
    @action(
        detail=False,
        methods=["post"],
        url_path="invite",
        permission_classes=[IsAuthenticated],
    )
    def invite(self, request):
        """
        Admin-only invite.

        Self-signup is handled exclusively by the policy-aware register_request
        endpoint so signup modes are enforced in one place.
        """
        serializer = self._get_invite_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        policy_state = get_policy_state()
        user = request.user

        if not has_invite_admin_rights(user, request=request):
            return Response(
                {"code": "Auth.INVITE_PERMISSION_DENIED"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not policy_state.allow_admin_invite:
            return Response(
                {"code": "Auth.ADMIN_INVITE_DISABLED"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ab hier: User erstellen / holen + Mail senden
        email = email.lower()
        user_obj, created = User.objects.get_or_create(
            email__iexact=email,
            defaults={"username": email, "email": email},
        )

        # allauth EmailAddress sicherstellen (fehlt sonst beim Login)
        EmailAddress.objects.get_or_create(
            user=user_obj,
            email__iexact=email,
            defaults={"email": email, "verified": False, "primary": True},
        )

        # A new account gets the app's language, not the inviting page's.
        language = get_pending_registration_language() if created else None
        with new_account_language(user_obj, language):
            self._mark_invited_profile(user_obj, created=created)
        url = self._build_frontend_url(request, user_obj, is_new_user=True)

        send_invite_or_reset_email(
            user=user_obj,
            url=url,
            is_new_user=True,
        )

        return Response(
        {
            "code": "Auth.INVITE_SENT",
            "email": email,
        },
        status=status.HTTP_201_CREATED,
    )

    # ------------------------------------------------------------------ #
    # 2) Passwort-vergessen-Flow                                        #
    # ------------------------------------------------------------------ #
    @action(
        detail=False,
        methods=["post"],
        url_path="reset-request",
        permission_classes=[AllowAny],
        authentication_classes=[],
    )
    def reset_request(self, request):
        email = request.data.get("email")
        if not email:
            return Response(
                {"code": "Auth.EMAIL_REQUIRED"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = User.objects.filter(email__iexact=email).first()
        if user is not None:
            url = self._build_frontend_url(request, user, is_new_user=False)
            _reset_mail_executor.submit(_deliver_reset, user, url)

        return Response(
            {"code": "Auth.RESET_REQUEST_ACCEPTED"},
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------------------ #
    # 3) Invite-Link für Admins                                         #
    # ------------------------------------------------------------------ #
    @action(
        detail=True,
        methods=["get"],
        url_path="invite-link",
        permission_classes=[IsAuthenticated, IsInviteAdminOrSuperuser],
    )
    def invite_link(self, request, pk=None):
        """
        Nur für Invite-Admins / Superuser.
        """
        user = self.get_object()
        if not can_act_on_user(request.user, user):
            return Response(
                {"code": "Auth.RANK_INSUFFICIENT"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if user.last_login:
            return Response(
                {"code": "Auth.USE_PASSWORD_RESET"},
                status=status.HTTP_409_CONFLICT,
            )
        url = self._build_frontend_url(request, user, is_new_user=True)
        return Response({"invite_link": url}, status=status.HTTP_200_OK)
