# src/django_core_micha/auth/views.py
import secrets
import time

from django.shortcuts import get_object_or_404, redirect
from django.contrib.auth import get_user_model
from django.conf import settings
from django.core import signing
from django.db.models import QuerySet
from django.db.models.query import ModelIterable
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET
from django.http import JsonResponse

from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError

from allauth.mfa.models import Authenticator
from allauth.account.models import EmailAddress

from django_core_micha.emails.email_texts import (
    get_pending_registration_language,
    get_request_language,
)
from django_core_micha.invitations.mixins import InviteActionsMixin, new_account_language
from django_core_micha.invitations.access_codes import validate_access_code_or_error
from django_core_micha.invitations.emails import (
    send_invite_or_reset_email,
    send_pending_registration_email,
)
from django_core_micha.auth.account_deletion import is_enabled as account_deletion_enabled
from django_core_micha.auth.account_deletion import offered as account_deletion_offered
from django_core_micha.auth.account_deletion_views import AccountDeletionActionsMixin
from django_core_micha.auth.account_password import has_password
from django_core_micha.auth.reauthentication import ReauthenticationActionsMixin, required_response
from django_core_micha.auth.roles import RolePolicy
from django_core_micha.auth.security import prefetch_second_factors
from django_core_micha.auth import services  # <--- Central Logic Import
from django_core_micha.auth.methods import get_auth_methods
from django_core_micha.auth.permissions import (
    can_act_on_user,
    can_manage_signup_qr,
    can_view_auth_policy,
    can_view_users_admin,
    can_write_auth_policy,
)
from django_core_micha.auth.policy import (
    SIGNUP_MODE_EMAIL_DOMAIN,
    SIGNUP_MODE_OPEN,
    SIGNUP_MODE_QR,
    consume_signup_context_token,
    create_pending_registration_token,
    create_signup_context_token,
    decode_pending_registration_token,
    decode_signup_context_token,
    get_or_create_auth_policy,
    get_policy_state,
    is_allowed_email_domain,
    mode_requires_access_code,
    mode_requires_email_domain,
    mode_requires_qr_token,
    serialize_policy,
)
from django_core_micha.auth.turnstile import verify_turnstile_token
from .recovery import RecoveryRequest
from .serializers import (
    AuthPolicySerializer,
    RecoveryRequestSerializer,
    RegistrationConfirmSerializer,
    RegistrationRequestSerializer,
    SignupQrCreateSerializer,
)
from .throttles import (
    CoreAnonRateThrottle,
    CoreScopedRateThrottle,
    PerAccessCodeScopedRateThrottle,
    PerEmailScopedRateThrottle,
)
from .permissions import IsSupportAgent

User = get_user_model()

# --- Standard Views ---

# S164: token must not be carried in the redirect fragment. The fragment
# survives in browser history and is readable by any JS on the login origin
# (analytics, error reporters, third-party scripts). Instead, stash the
# plaintext token in the server-side session under a short TTL and redirect
# without the token; the SPA then pulls it back via
# `recovery_session_token_view` and submits it in the recovery-login POST
# body (S50 keeps it out of access logs at the credentials-exchange step).
RECOVERY_SESSION_TOKEN_KEY = "mfa_recovery_token"
RECOVERY_SESSION_TOKEN_EXPIRES_KEY = "mfa_recovery_token_expires"
RECOVERY_SESSION_TOKEN_TTL_SECONDS = 120


def recovery_complete_view(request, token: str):
    """Entry point from the email link. Redirects to frontend."""
    target_base = f"{settings.PUBLIC_ORIGIN}/login"
    try:
        rr = RecoveryRequest.objects.select_related("user").get(token=token)
    except RecoveryRequest.DoesNotExist:
        return redirect(f"{target_base}#recovery=invalid")

    if not rr.is_active():
        return redirect(f"{target_base}#recovery=expired")

    # Hand off via session: store the plaintext token + a unix-epoch expiry
    # (timezone-independent — avoids aware/naive datetime mismatches across
    # consumer apps that may run with USE_TZ=False).
    # The redirect itself carries only a sentinel ("ok") so neither the URL
    # nor the fragment ever contains the token.
    request.session[RECOVERY_SESSION_TOKEN_KEY] = rr.token
    request.session[RECOVERY_SESSION_TOKEN_EXPIRES_KEY] = (
        int(time.time()) + RECOVERY_SESSION_TOKEN_TTL_SECONDS
    )
    return redirect(f"{target_base}#recovery=ok")


@never_cache
@require_GET
def recovery_session_token_view(request):
    """One-shot handoff endpoint: pops the recovery token from the user's
    session and returns it to the SPA. Subsequent calls return 404 because
    the session keys are popped on every access (including the failure
    path — stale entries are cleared so a partially-completed flow does
    not leave a usable token sitting around).

    Same-origin protection: when the browser sends `Sec-Fetch-Site`
    (modern browsers always do), we require exactly `same-origin`. Rejected
    values:
    - `cross-site`: attacker-page-initiated top-level nav. Blocks DoS via
      token consumption (attacker can't read the body, but popping it
      breaks the legitimate flow).
    - `same-site`: a different subdomain navigating to this endpoint —
      blocked because the SPA SHOULD always be same-origin with the API.
    - `none`: address-bar/bookmark navigation. Rejected because the SPA
      never reaches this endpoint that way; an in-flight handoff is always
      driven by the apiClient on the login page. Tightening here also
      prevents a confused-deputy bookmark from consuming a future user's
      token.

    Older clients that do not send the header pass through; the response
    body is unreadable cross-origin anyway via standard CORS + SameSite=Lax.
    """
    sec_fetch_site = request.META.get("HTTP_SEC_FETCH_SITE")
    if sec_fetch_site is not None and sec_fetch_site != "same-origin":
        return JsonResponse({"code": "Auth.RECOVERY_TOKEN_INVALID"}, status=404)

    token = request.session.pop(RECOVERY_SESSION_TOKEN_KEY, None)
    expires_at = request.session.pop(RECOVERY_SESSION_TOKEN_EXPIRES_KEY, None)
    if not token or not isinstance(expires_at, int):
        return JsonResponse({"code": "Auth.RECOVERY_TOKEN_INVALID"}, status=404)

    if expires_at <= int(time.time()):
        return JsonResponse({"code": "Auth.RECOVERY_TOKEN_INVALID"}, status=404)

    return JsonResponse({"token": token})


@ensure_csrf_cookie
def csrf_token_view(request):
    """
    Hilfs-View für SPAs. Erzwingt das Setzen des CSRF-Cookies,
    damit das Frontend den Token auslesen und im Header mitsenden kann.
    """
    return JsonResponse({"detail": "CSRF cookie set"})


def auth_methods_view(request):
    """
    Public endpoint for frontend capability toggles.
    Returns effective auth methods derived from project settings.
    """
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    return JsonResponse(get_auth_methods())

# --- API ViewSets ---

# S54: explizite Schreib-Allowlist für `auth_policy` PATCH (siehe
# BaseUserViewSet.auth_policy). Verteidigung gegen "any new serializer field
# becomes auto-writable" — jede neue Policy-Schreib-Erlaubnis muss hier
# explizit ergänzt werden. Synchronisiert mit `AuthPolicySerializer.Meta.fields`
# (nur Schreib-Operationen; Read-Side bleibt unbeschränkt via `serialize_policy`).
AUTH_POLICY_WRITABLE_FIELDS = frozenset({
    "allow_admin_invite",
    "allow_self_signup_access_code",
    "allow_self_signup_open",
    "allow_self_signup_email_domain",
    "allow_self_signup_qr",
    "allowed_email_domains",
    "required_auth_factor_count",
    "admin_required_auth_factor_count",
    "signup_qr_expiry_days",
    "access_code_single_use",
})


class BaseUserViewSet(
    ReauthenticationActionsMixin, AccountDeletionActionsMixin, InviteActionsMixin, viewsets.ModelViewSet
):
    queryset = User.objects.all()
    serializer_class = None 
    permission_classes = [IsAuthenticated]
    throttle_scope = None
    role_policy_class = RolePolicy
    current_patch_allowed_fields = frozenset(
        {
            "first_name",
            "last_name",
            "language",
            "accepted_privacy_statement",
            "accepted_convenience_cookies",
        }
    )

    def get_auth_policy(self):
        return get_or_create_auth_policy()

    def can_create_user(self, request) -> bool:
        """Consumer hook for the generic user create endpoint.

        By default, only users admins may create accounts. Consumers can
        override this method to widen or narrow that authority.
        """
        return can_view_users_admin(request.user, request=request)

    def create(self, request, *args, **kwargs):
        # Keep this check before reading or validating the payload so denied
        # callers receive the same refusal for every submitted body.
        if not self.can_create_user(request):
            raise PermissionDenied("Permission denied.")

        data = request.data if hasattr(request.data, "get") else {}  # a JSON list or scalar body is just an empty payload
        username = data.get("username", "")
        email = data.get("email", "")
        username = username.strip() if isinstance(username, str) else ""
        email = email.strip() if isinstance(email, str) else ""
        if not username and not email:
            message = "Provide a username or an e-mail address."
            raise ValidationError({"username": [message], "email": [message]})

        return super().create(request, *args, **kwargs)

    def _ensure_auth_policy_view(self, request):
        user = getattr(request, "user", None)
        if not can_view_auth_policy(user, request=request):
            raise PermissionDenied("Permission denied.")

    def _ensure_auth_policy_write(self, request):
        user = getattr(request, "user", None)
        if not can_write_auth_policy(user, request=request):
            raise PermissionDenied("Permission denied.")

    def _ensure_signup_qr_admin(self, request):
        user = getattr(request, "user", None)
        if not can_manage_signup_qr(user, request=request):
            raise PermissionDenied("Permission denied.")

    def get_queryset(self):
        queryset = self.queryset
        if hasattr(queryset, "all"):
            queryset = queryset.all()

        user = getattr(self.request, "user", None)
        if not user or not user.is_authenticated:
            return User.objects.none()
        if can_view_users_admin(user, request=self.request):
            return queryset
        return queryset.filter(pk=user.pk)

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if getattr(self, "action", None) == "list" and self._yields_user_instances(queryset):
            # Lists only, and after every get_queryset override: one query for
            # the second factors of all listed people. get_object also passes here.
            queryset = queryset.prefetch_related(prefetch_second_factors())
        return queryset

    @staticmethod
    def _yields_user_instances(queryset):
        """True for a plain queryset of user model instances (no list, values, union)."""
        return (
            isinstance(queryset, QuerySet)
            and issubclass(queryset.model, get_user_model())
            and issubclass(queryset._iterable_class, ModelIterable)
            and not queryset.query.combinator
        )

    def _upsert_user_for_registration(self, email: str):
        email = email.lower()
        user_obj, created = User.objects.get_or_create(
            email__iexact=email,
            defaults={"username": email, "email": email},
        )
        EmailAddress.objects.get_or_create(
            user=user_obj,
            email__iexact=email,
            defaults={"email": email, "verified": False, "primary": True},
        )
        language = get_pending_registration_language() if created else None
        with new_account_language(user_obj, language):
            self._mark_invited_profile(user_obj, created=created)
        return user_obj, created

    def apply_registration_context(self, user, registration_context: dict | None):
        """
        Hook for project apps. Phase A keeps this as a no-op so consumers can
        add app-specific membership logic later without changing the core contract.
        """
        return None

    def get_registration_request_serializer(self, *, data):
        """Return the request serializer; consumers may subclass it to add
        optional, write-only application registration fields.
        """
        return RegistrationRequestSerializer(data=data)

    def prepare_registration_binding(
        self, *, email: str, mode: str, binding_ref: str, input_data: dict
    ) -> None:
        """Persist a pending application binding keyed by the opaque ref.

        Called only after the shared anti-abuse and signup-policy checks pass.
        The default implementation leaves registration behavior unchanged.
        """
        return None

    def apply_registration_binding(
        self, user, *, binding_ref: str
    ):
        """Consume a consumer binding inside register_confirm's transaction.

        Consumers must verify registration/email binding, expiry and replay
        under a database lock, and raise on failure so the transaction rolls
        back user creation and other registration effects.
        """
        return None

    def get_role_policy(self):
        return self.role_policy_class()

    def get_throttles(self):
        action = getattr(self, "action", None)
        if action == "mfa_support_help":
            self.throttle_scope = "mfa_support_help"
        else:
            self.throttle_scope = None

        throttles = super().get_throttles()

        # Per-target-email throttles complement the existing per-IP throttles
        # for email-sending actions (cf. S13). Distributed attacks bypass per-IP
        # limits via proxy rotation; per-email is the dominant defense axis.
        # Note: `reset_request` (handled by InviteActionsMixin) sends the
        # password-reset email; `recovery_login` lives on RecoveryRequestViewSet
        # and is patched separately there.
        per_email_scopes = {
            "register_request": "email_register_request",
            "reset_request": "email_password_reset",
            # S53: per-email cap on mfa_support_help — IP-only throttle
            # (5/hour) was evadable via proxy rotation, letting attackers
            # flood RecoveryRequest rows for a known email.
            "mfa_support_help": "email_mfa_support_help",
        }
        scope = per_email_scopes.get(action)
        if scope is not None:
            per_email = PerEmailScopedRateThrottle()
            per_email.scope = scope
            throttles = list(throttles) + [per_email]

        # S52: per-access-code throttle on register_request. The standalone
        # /access-codes/validate endpoint gets the same protection in
        # AccessCodeViewSet.get_throttles().
        if action == "register_request":
            per_code = PerAccessCodeScopedRateThrottle()
            per_code.scope = "access_code_probe"
            throttles = list(throttles) + [per_code]

        return throttles

    def _enforce_safe_profile_fields(self, request):
        incoming_keys = set(request.data.keys())
        disallowed = sorted(incoming_keys - self.current_patch_allowed_fields)
        if disallowed:
            raise ValidationError(
                {
                    "non_field_errors": [
                        "Only safe profile fields can be changed on this endpoint."
                    ],
                    "disallowed_fields": disallowed,
                }
            )

    @staticmethod
    def _own_data(serializer, user, request=None):
        """Data of the signed-in person's own account.

        ``has_password`` and ``account_deletion_offered`` are only here, never in the
        data of other people and never in what an app's serializer gives for a list or a
        detail. ``account_deletion_offered`` is false while the app has not switched the
        deletion on and in a session that may not delete (DCM-AUTH-19).
        """
        data = {**serializer.data, "has_password": has_password(user)}
        data["account_deletion_offered"] = request is not None and account_deletion_offered(request)
        return data

    @action(detail=False, methods=["get", "patch"], url_path="current")
    def current(self, request):
        user = request.user
        if request.method == "GET":
            serializer = self.get_serializer(user)
            return Response(self._own_data(serializer, user, request))

        self._enforce_safe_profile_fields(request)

        serializer = self.get_serializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(self._own_data(serializer, user, request))

    def update(self, request, *args, **kwargs):
        # S-DCM-AUTH-2: get_queryset() already scopes a non-admin to their own
        # row, so the generic update/partial_update route on this row is a
        # second, unguarded path to the same account `current()` protects.
        # Without this, a non-admin can PATCH e.g. `is_active` on themselves.
        # Mirror `current()`'s allowlist rather than refusing outright: at
        # least one consumer (jg-ferien) PATCHes a participant's own
        # first_name/last_name through this generic route, and those fields
        # are already in the allowlist.
        #
        # get_object() first, before the admin check: the restriction applies
        # only when the resolved row is explicitly the requester's own row.
        # This preserves the pre-existing 404 for ids outside the queryset,
        # while allowing consumers with wider querysets to keep their prior
        # behaviour for other exposed rows.
        # Without this ordering, the allowlist check fired unconditionally
        # and turned a 404 (foreign/nonexistent id) into a 400.
        instance = self.get_object()
        is_self_edit = instance.pk == request.user.pk
        if (
            not is_self_edit
            and can_view_users_admin(request.user, request=request)
            and not can_act_on_user(request.user, instance)
        ):
            raise PermissionDenied("Permission denied.")
        if is_self_edit and not can_view_users_admin(request.user, request=request):
            self._enforce_safe_profile_fields(request)
            # A non-admin PUT would otherwise require every serializer field
            # and fully replace the row. Force partial semantics so it
            # behaves like `current()`: only the (already allowlisted)
            # submitted fields change, nothing is reset to a default.
            kwargs["partial"] = True
        elif is_self_edit:
            # DCM-AUTH-24: an administrator (superuser included) cannot lock
            # themselves out. Decided here, on the value the serializer would
            # save (spellings like "false" or 0, and a form-encoded PUT that
            # leaves the field out, all arrive as False), and before any saving
            # step, so an app that replaces `perform_update` is covered too.
            check = self.get_serializer(
                instance, data=request.data, partial=kwargs.get("partial", False)
            )
            check.is_valid(raise_exception=True)
            if "is_active" in check.validated_data and not check.validated_data["is_active"]:
                raise PermissionDenied(
                    {
                        "code": "Auth.OWN_ACCOUNT_DEACTIVATION",
                        "detail": "Cannot deactivate your own account. Another administrator has to do it.",
                    }
                )
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        # S-DCM-AUTH-2: same generic-route exposure as `update()` above, but
        # for DELETE there is no safe subset — account deletion is a separate
        # explicit flow, not a side effect of this viewset (no consumer in
        # the estate relies on generic self-delete; survey in DCM-AUTH-2).
        # get_object() first for the same reason as in update(): preserve the
        # pre-existing 404 for a non-admin targeting an id that isn't theirs,
        # and apply the refusal only to the explicitly resolved self row.
        #
        # DCM-AUTH-19: nobody deletes the own account here, administrators neither (one
        # could delete oneself by accident in the list). Where the app has switched the
        # own deletion on, the answer names that route; else there is none to name.
        instance = self.get_object()
        is_self_edit = instance.pk == request.user.pk
        if is_self_edit:
            if account_deletion_enabled():
                code, way = "Auth.ACCOUNT_DELETION_USE_OWN_ROUTE", "Use POST users/current/account-deletion/."
            else:
                code, way = "Auth.ACCOUNT_DELETION_BY_OTHER_ADMIN", "Another administrator has to delete this account."
            raise PermissionDenied(
                {"code": code, "detail": f"Cannot delete your own account through this endpoint. {way}"}
            )
        if (
            can_view_users_admin(request.user, request=request)
            and not can_act_on_user(request.user, instance)
        ):
            raise PermissionDenied("Permission denied.")
        return super().destroy(request, *args, **kwargs)

    @action(
        detail=False,
        methods=["get", "patch"],
        url_path="auth-policy",
    )
    def auth_policy(self, request):
        if request.method == "GET":
            self._ensure_auth_policy_view(request)
        else:
            self._ensure_auth_policy_write(request)
        policy = self.get_auth_policy()
        if policy is None:
            return Response({"detail": "Auth policy not configured."}, status=404)

        if request.method == "GET":
            return Response(serialize_policy(policy))

        serializer = AuthPolicySerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        # S54: explizite Allowlist statt blanket `setattr`. Schützt davor,
        # dass künftige Serializer-Felder automatisch zu schreibbaren Policy-
        # Attributen werden — jede neue Policy-Schreib-Erlaubnis muss hier
        # explizit ergänzt werden.
        for field in AUTH_POLICY_WRITABLE_FIELDS:
            if field in serializer.validated_data:
                setattr(policy, field, serializer.validated_data[field])
        policy.save()
        return Response(serialize_policy(policy))

    @action(
        detail=False,
        methods=["post"],
        permission_classes=[AllowAny],
        url_path="register-request",
    )
    def register_request(self, request):
        """S13: validate signup inputs and dispatch a pending-registration email.

        Does NOT create a DB user, NOT consume access-codes, NOT consume QR tokens.
        The actual side effects happen in ``register_confirm`` after the user
        clicks the confirm-link from their email (= email-ownership proof).
        """
        serializer = self.get_registration_request_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        email = data["email"].lower()
        mode = data["mode"]

        if getattr(settings, "TURNSTILE_SECRET_KEY", "") and mode in (
            SIGNUP_MODE_OPEN,
            SIGNUP_MODE_EMAIL_DOMAIN,
        ):
            allowed_hostnames = tuple(
                host.lower()
                for host in settings.ALLOWED_HOSTS
                if host and "*" not in host and not host.startswith(".")
            )
            if not allowed_hostnames:
                raise ValidationError({"turnstile_token": _("Bot verification failed.")})
            ok, _reason = verify_turnstile_token(
                data.get("turnstile_token", ""),
                allowed_hostnames=allowed_hostnames,
            )
            if not ok:
                raise ValidationError({"turnstile_token": _("Bot verification failed.")})

        policy_state = get_policy_state(self.get_auth_policy())

        if mode not in policy_state.signup_modes:
            return Response(
                {"code": "Auth.SELF_SIGNUP_DISABLED"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate (but do not consume) access code.
        if mode_requires_access_code(mode):
            validate_access_code_or_error(data.get("access_code"), consume=False)

        if mode_requires_email_domain(mode) and not is_allowed_email_domain(
            email, policy_state.allowed_email_domains
        ):
            return Response(
                {"code": "Auth.EMAIL_DOMAIN_NOT_ALLOWED"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        qr_signup_token = data.get("registration_context_token") or None
        registration_context: dict = {}
        if qr_signup_token:
            try:
                payload = decode_signup_context_token(qr_signup_token)
            except signing.SignatureExpired:
                return Response(
                    {"code": "Auth.SIGNUP_QR_EXPIRED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            except signing.BadSignature:
                return Response(
                    {"code": "Auth.SIGNUP_QR_INVALID"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            registration_context = payload.get("registration_context") or {}
            if payload.get("mode") != SIGNUP_MODE_QR:
                return Response(
                    {"code": "Auth.SIGNUP_QR_INVALID"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        if mode_requires_qr_token(mode) and not qr_signup_token:
            return Response(
                {"code": "Auth.SIGNUP_QR_INVALID"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        standard_fields = {
            "email", "mode", "access_code", "registration_context_token",
            "turnstile_token",
        }
        extension_input = {
            key: value for key, value in data.items() if key not in standard_fields
        }
        registration_binding_ref = None
        if extension_input:
            registration_binding_ref = secrets.token_urlsafe(32)
            self.prepare_registration_binding(
                email=email,
                mode=mode,
                binding_ref=registration_binding_ref,
                input_data=extension_input,
            )

        # The link carries the page's language: it may be opened in another browser.
        language = get_request_language(request)

        # Sign the pending-registration token (no DB writes, no consumption).
        pending_token = create_pending_registration_token(
            email=email,
            mode=mode,
            registration_context=registration_context,
            access_code=data.get("access_code") or None,
            qr_signup_token=qr_signup_token,
            registration_binding_ref=registration_binding_ref,
            language=language,
        )

        base = request.build_absolute_uri("/").rstrip("/")
        confirm_url = f"{base}/signup/confirm/?token={pending_token}"
        # Without a language from the page, the mail is in the app's language.
        mail_options = {"language": language} if language else {}
        send_pending_registration_email(email=email, url=confirm_url, **mail_options)

        return Response(
            {
                "code": "Auth.INVITE_SENT",
                "email": email,
                "mode": mode,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=False,
        methods=["post"],
        permission_classes=[AllowAny],
        url_path="register-confirm",
    )
    def register_confirm(self, request):
        """S13: complete a pending registration.

        Verifies the pending-token, atomically consumes the access-code (R1) and
        QR-token (S30), creates the user, marks the email verified (R2),
        applies the registration_context, and signs the session in.

        The entire side-effect chain is wrapped in ``transaction.atomic`` so
        that a failure mid-flow (e.g. IntegrityError on User create) does not
        leave the access-code or QR-token consumed without a corresponding
        user row.
        """
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.db import IntegrityError, transaction

        serializer = RegistrationConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data["token"]
        password = serializer.validated_data["password"]

        try:
            payload = decode_pending_registration_token(token)
        except signing.SignatureExpired:
            return Response(
                {"code": "Auth.PENDING_TOKEN_EXPIRED"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except signing.BadSignature:
            return Response(
                {"code": "Auth.PENDING_TOKEN_INVALID"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = (payload.get("email") or "").strip().lower()
        mode = payload.get("mode")
        registration_context = payload.get("registration_context") or {}
        access_code = payload.get("access_code")
        qr_signup_token = payload.get("qr_signup_token")
        registration_binding_ref = payload.get("registration_binding_ref")
        # From the link, not from this request. A link without one (also every
        # link sent by an earlier version) gives the app's language.
        language = get_pending_registration_language(payload.get("language"))

        if not email or not mode:
            return Response(
                {"code": "Auth.PENDING_TOKEN_INVALID"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Password policy check via Django validators.
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            return Response(
                {"code": "Auth.PASSWORD_INVALID", "detail": list(exc.messages)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # R2 follow-up: re-validate the QR token's own signature/expiry at
        # confirm time. While the pending-token's signature already protects
        # against tampering, the QR token itself may have expired in the 24h
        # confirm window — defense-in-depth.
        if qr_signup_token:
            try:
                decode_signup_context_token(qr_signup_token)
            except signing.SignatureExpired:
                return Response(
                    {"code": "Auth.QR_TOKEN_EXHAUSTED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            except signing.BadSignature:
                return Response(
                    {"code": "Auth.SIGNUP_QR_INVALID"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # S42: do not leak account existence via a 409 response. Return the
        # same success-shape as a fresh confirm, without creating any row or
        # consuming the access-code / QR token.
        #
        # Why this is safe against probing (the real Q on review): the
        # pending-registration token is a stateless signed blob whose payload
        # embeds the issuer's own email (see `create_pending_registration_token`
        # in invitations/access_codes.py). The signature is verified before we
        # reach this branch, so the caller cannot swap in a different email to
        # probe — the only callers who hit this code path for `email` are those
        # who previously obtained a pending-token for that exact `email`, i.e.
        # they already know it. External enumeration against arbitrary emails
        # is therefore impossible; the prior 409 leaked the answer only to
        # someone who in principle already had it, but it also told them
        # "this user has not yet completed registration" — a different bit
        # we don't want to publish either.
        #
        # The token itself is NOT consumed server-side here (it is signed-and-
        # timed, no DB row). A legitimate user clicking an old confirm-link
        # twice within the token's TTL therefore gets a silent success on the
        # second click and is redirected to /login by the frontend.
        #
        # Residual: timing-side-channel between the user-exists branch (early
        # return) and the success branch (validate_password + atomic create_user)
        # is observable to the holder of a valid pending-token for the same
        # email. Acceptable: the holder already knows the email and can
        # observe second-click latency via the legitimate flow anyway.
        if User.objects.filter(email__iexact=email).exists():
            return Response(
                {"code": "Auth.REGISTRATION_CONFIRMED", "email": email},
                status=status.HTTP_201_CREATED,
            )

        policy_state = get_policy_state(self.get_auth_policy())

        # S300: the pending token may be up to 24h old. Re-check the signup
        # mode against the current policy, exactly as register_request does.
        if mode not in policy_state.signup_modes:
            return Response(
                {"code": "Auth.SELF_SIGNUP_DISABLED"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_creation_conflict = False
        try:
            with transaction.atomic():
                # S300: the access code must still be valid at confirm time,
                # whether or not it is single-use. Single-use codes are
                # consumed atomically (R1).
                if mode_requires_access_code(mode):
                    validate_access_code_or_error(
                        access_code,
                        consume=bool(policy_state.access_code_single_use),
                    )

                # S30: atomically consume the QR token (no-op when
                # SIGNUP_QR_TOKEN_MODEL not configured).
                if qr_signup_token:
                    consume_signup_context_token(qr_signup_token)

                try:
                    user_obj = User.objects.create_user(
                        username=email, email=email, password=password
                    )
                except IntegrityError:
                    user_creation_conflict = True
                    raise
                # R2: mark EmailAddress verified — the click on the confirm-link is
                # the email-ownership proof. Without this row, social-login
                # auto-connect would be blocked by InvitationOnlySocialAdapter.
                EmailAddress.objects.update_or_create(
                    user=user_obj,
                    email=email,
                    defaults={"verified": True, "primary": True},
                )

                with new_account_language(user_obj, language):
                    self._mark_invited_profile(user_obj, created=True)
                    self.apply_registration_context(user_obj, registration_context)
                    if registration_binding_ref:
                        self.apply_registration_binding(
                            user_obj,
                            binding_ref=registration_binding_ref,
                        )
        except signing.SignatureExpired:
            return Response(
                {"code": "Auth.QR_TOKEN_EXHAUSTED"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except IntegrityError:
            # A concurrent confirmation may create this user after the early
            # existence check. The enclosing transaction has rolled back all
            # code, QR and extension effects before returning the replay shape.
            if user_creation_conflict and User.objects.filter(email__iexact=email).exists():
                return Response(
                    {"code": "Auth.REGISTRATION_CONFIRMED", "email": email},
                    status=status.HTTP_201_CREATED,
                )
            raise

        # Intentionally NO auto-login here. Aligns with the existing
        # invite/password-reset pattern (PasswordInvitePage /login) and
        # preserves the MFA / login-event / audit-trail invariants. The
        # frontend redirects to /login after a successful confirm.
        return Response(
            {"code": "Auth.REGISTRATION_CONFIRMED", "email": email},
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="signup-qr",
    )
    def signup_qr(self, request):
        self._ensure_signup_qr_admin(request)
        policy_state = get_policy_state(self.get_auth_policy())
        if not policy_state.allow_self_signup_qr:
            return Response({"code": "Auth.SIGNUP_QR_DISABLED"}, status=400)

        serializer = SignupQrCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        token, expires_at = create_signup_context_token(
            registration_context=payload.get("registration_context"),
            label=payload.get("label", ""),
            expires_minutes=payload.get("expires_minutes"),
            policy=self.get_auth_policy(),
            max_redemptions=payload.get("max_redemptions") or 1,
            created_by=request.user if request.user.is_authenticated else None,
        )
        signup_url = f"{request.build_absolute_uri('/').rstrip('/')}/signup?rt={token}"
        return Response(
            {
                "signup_url": signup_url,
                "registration_context_token": token,
                "expires_at": expires_at,
                "max_redemptions": int(payload.get("max_redemptions") or 1),
                "preview_context": payload.get("registration_context") or {},
            }
        )

    @action(detail=True, methods=["patch"], url_path="update-role")
    def update_role(self, request, pk=None):
        user = self.get_object()
        new_role = request.data.get("role")
        policy = self.get_role_policy()

        if not policy.is_valid_code(new_role):
            return Response({"detail": "Invalid role."}, status=400)

        if not policy.can_change_role(request.user, user, new_role):
            return Response({"detail": "Permission denied."}, status=403)

        user.profile.role = new_role
        user.profile.save()
        return Response({"detail": "Role updated successfully."})

    MFA_SUPPORT_MESSAGE_MAX_LENGTH = 2000

    @action(
        detail=False,
        methods=["post"],
        permission_classes=[AllowAny],
        throttle_classes=[CoreScopedRateThrottle, CoreAnonRateThrottle],
        url_path="mfa/support-help",
    )
    def mfa_support_help(self, request):
        identifier = request.data.get("email") or request.data.get("identifier")
        raw_message = request.data.get("message", "") or ""

        if not identifier:
            return Response({"code": "Auth.MFA_IDENTIFIER_REQUIRED"}, status=400)

        if not isinstance(raw_message, str):
            return Response({"code": "Auth.MFA_MESSAGE_INVALID"}, status=400)

        if len(raw_message) > self.MFA_SUPPORT_MESSAGE_MAX_LENGTH:
            return Response(
                {"code": "Auth.MFA_MESSAGE_TOO_LONG"},
                status=400,
            )

        # Strip any HTML tags so the message is rendered as plain text in support UI / e-mail.
        # Defense-in-depth — the rendering layer must escape too, but this prevents
        # tag content from ever entering the DB.
        from django.utils.html import strip_tags
        message = strip_tags(raw_message)

        try:
            user = User.objects.get(email__iexact=identifier)
            RecoveryRequest.objects.create(user=user, message=message)
        except User.DoesNotExist:
            pass # Silent fail — preserves enumeration resistance.

        return Response({"code": "Auth.MFA_HELP_REQUESTED"}, status=200)


class PasskeyViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def list(self, request):
        qs = Authenticator.objects.filter(user=request.user, type=Authenticator.Type.WEBAUTHN)
        data = []
        for a in qs:
            wrapped = a.wrap()
            data.append({
                "id": a.pk,
                "name": getattr(wrapped, "name", None),
                "created_at": a.created_at,
                "last_used_at": a.last_used_at,
                "is_device_passkey": getattr(wrapped, "is_device_passkey", None),
            })
        return Response(data)

    def destroy(self, request, pk=None):
        from allauth.core.exceptions import ReauthenticationRequired
        from allauth.mfa.webauthn.internal.flows import remove_authenticator

        obj = get_object_or_404(Authenticator, pk=pk, user=request.user, type=Authenticator.Type.WEBAUTHN)
        # S278: allauth's flow enforces recent re-authentication (it raises
        # ReauthenticationRequired, which allauth's AccountMiddleware answers),
        # deletes the authenticator, cleans up dangling recovery codes, sends
        # `authenticator_removed` and the `mfa/email/webauthn_removed` mail.
        try:
            remove_authenticator(request, obj)
        except ReauthenticationRequired:
            # Outside allauth's headless views the exception would become an HTML
            # redirect to the login page. Answer in the headless shape the SPA
            # client reacts to (401 + the ways this account can confirm); nothing was removed.
            # allauth's ReauthenticationResponse is not used: it needs `request.allauth.headless`, set only by headless views.
            return required_response(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RecoveryRequestViewSet(viewsets.ReadOnlyModelViewSet):
    # ReadOnly + explicit @action routes is the intended surface: lifecycle
    # writes happen only through `approve`, `reject`, `recovery_login` (each
    # with its own permission_classes). Switching from ModelViewSet closes the
    # prior fallthrough where any authenticated user could POST/PATCH/DELETE
    # arbitrary recovery requests via the default CRUD routes.
    queryset = RecoveryRequest.objects.all().select_related("user", "resolved_by")
    serializer_class = RecoveryRequestSerializer
    throttle_scope = None

    def get_throttles(self):
        if getattr(self, "action", None) == "recovery_login":
            self.throttle_scope = "recovery_login"
        else:
            self.throttle_scope = None

        throttles = super().get_throttles()

        if getattr(self, "action", None) == "recovery_login":
            per_email = PerEmailScopedRateThrottle()
            per_email.scope = "email_recovery_login"
            throttles = list(throttles) + [per_email]

        return throttles

    def get_permissions(self):
        if self.action == "recovery_login":
            return [AllowAny()]
        if self.action in ("list", "retrieve", "approve", "reject"):
            return [IsSupportAgent()]
        return super().get_permissions()

    def _refuse_own_request(self, request, rr):
        # Nobody decides the own request, superusers included.
        if rr.user_id == request.user.pk:
            raise PermissionDenied(
                {
                    "code": "Auth.OWN_RECOVERY_REQUEST",
                    "detail": "Cannot decide your own recovery request. Another person has to decide it.",
                }
            )

    def get_queryset(self):
        qs = super().get_queryset()
        status_param = self.request.query_params.get("status")
        if status_param:
            qs = qs.filter(status=status_param)
        return qs

    @action(methods=["post"], detail=True)
    def approve(self, request, pk=None):
        rr = self.get_object()
        # Object-level permission check (defense-in-depth — `get_permissions`
        # gates the class but custom permissions.py logic is not always
        # automatically invoked by DRF for detail-actions).
        self.check_object_permissions(request, rr)
        self._refuse_own_request(request, rr)

        support_note = request.data.get("support_note", "")

        # S164: the service still builds the absolute URL for the user-facing
        # email; the support agent does not need the plaintext recovery link
        # back in the API response (it would leak through access logs and
        # any DevTools history). Discard the return value here.
        services.approve_recovery_request(request, rr, support_note)

        serializer = self.get_serializer(rr)
        return Response(serializer.data)

    @action(methods=["post"], detail=True)
    def reject(self, request, pk=None):
        rr = self.get_object()
        self.check_object_permissions(request, rr)
        self._refuse_own_request(request, rr)

        support_note = request.data.get("support_note", "")

        # Call Service
        services.reject_recovery_request(request, rr, support_note)
        
        serializer = self.get_serializer(rr)
        return Response(serializer.data)

    @action(
        methods=["post"],
        detail=False,
        permission_classes=[AllowAny],
        throttle_classes=[CoreScopedRateThrottle, CoreAnonRateThrottle],
        url_path="recovery-login",
    )
    def recovery_login(self, request):
        # S50: Token wird aus dem Body gelesen statt aus dem URL-Path.
        # URL-Pfade landen in Referer-Headern, Access-Logs und Browser-History;
        # bei einem POST-Credentials-Exchange ist der Token im Body sicherer.
        token = request.data.get("token")
        identifier = request.data.get("email") or request.data.get("identifier")
        password = request.data.get("password")

        if not token:
            return Response({"code": "Auth.RECOVERY_TOKEN_INVALID"}, status=400)
        if not identifier or not password:
            return Response({"code": "Auth.CREDENTIALS_REQUIRED"}, status=400)

        try:
            # Call Service
            services.perform_recovery_login(request, identifier, password, token)
        except AuthenticationFailed as e:
            # Use the code from the service exception
            return Response({"code": e.detail.code}, status=400)

        return Response({"status": 200, "code": "Auth.RECOVERY_LOGIN_OK"}, status=200)
