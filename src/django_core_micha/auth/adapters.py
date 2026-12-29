import copy
from urllib.parse import urlparse

from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib.auth import get_user_model
from allauth.account.adapter import DefaultAccountAdapter
from allauth.mfa.adapter import DefaultMFAAdapter
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils.encoding import force_str
from django_core_micha.emails.email_texts import get_project_name
from django_core_micha.auth.security import get_security_level, set_security_level
from django_core_micha.auth.social import provider_vouched_email
from django_core_micha.auth.client_ip import resolve_client_ip
import logging

logger = logging.getLogger(__name__)

class InvitationOnlySocialAdapter(DefaultSocialAccountAdapter):
    def is_open_for_signup(self, request, sociallogin):
        email = provider_vouched_email(sociallogin)
        if not email:
            return False

        User = get_user_model()
        user_qs = User.objects.filter(email__iexact=email)
        if not user_qs.exists():
            return False

        # S7 hardcoded defense-in-depth: social auto-connect is only allowed
        # when the target user has a verified EmailAddress entry. This closes
        # the pre-squat + social-takeover path. Combined with the pending-token
        # registration flow (S13), unconfirmed accounts no longer exist in DB
        # in the first place, but this check stays as belt-and-braces.
        from allauth.account.models import EmailAddress as _EmailAddress
        verified = _EmailAddress.objects.filter(
            user__in=user_qs, email__iexact=email, verified=True
        ).exists()
        return verified

    def authenticate_by_email(self, sociallogin):
        """Match a provider login to an account by address, for every way of signing in.

        Only an account with a confirmed ``EmailAddress`` for the address the
        provider confirmed is ever returned. The library also matches accounts
        that merely list the address (an address added to an account and never
        confirmed), connects them and signs the person in.
        """
        from allauth.account.internal.userkit import filter_users_by_email
        from allauth.account.models import EmailAddress

        for address in sociallogin.email_addresses:
            if not address.verified:
                continue
            email = address.email
            if not self.can_authenticate_by_email(sociallogin, email):
                continue
            for user in filter_users_by_email(email, prefer_verified=True, for_login=True):
                if EmailAddress.objects.filter(
                    user=user, email__iexact=email, verified=True
                ).exists():
                    return user, email
        return None

    def validate_disconnect(self, account, accounts):
        """Keep a way to sign in: the last connection of an account without a password stays.

        Django calls an empty password usable, so the library alone lets an invited
        account (password ``""``) remove its only connection.
        """
        super().validate_disconnect(account, accounts)
        from django_core_micha.auth.account_password import has_password

        if not accounts.exclude(pk=account.pk).exists() and not has_password(account.user):
            raise self.validation_error("no_password")

class CoreAccountAdapter(DefaultAccountAdapter):
    def send_notification_mail(self, template_prefix, user, context=None, email=None):
        try:
            # The account decides the language of the notice.
            return super().send_notification_mail(template_prefix, user, {"user": user, **(context or {})}, email)
        except Exception as exc:
            logger.warning("Security notification %s failed: %s", template_prefix, type(exc).__name__)
            return None

    def format_email_subject(self, subject):
        """The library names the site in the prefix; the core names the app."""
        from allauth.account import app_settings

        if app_settings.EMAIL_SUBJECT_PREFIX is None:
            return f"[{get_project_name()}] {force_str(subject)}"
        return super().format_email_subject(subject)

    def send_mail(self, template_prefix, email, context):
        """The code that confirms a change and the notices of a change are written by the core."""
        from allauth.core import context as allauth_context
        from django.contrib.sites.shortcuts import get_current_site

        from django_core_micha.auth import reauthentication
        from django_core_micha.emails.security_mail import build_security_mail

        if template_prefix == reauthentication.CODE_MAIL_TEMPLATE and context.get("reauthentication"):
            return reauthentication.send_code(context, email)
        notice = build_security_mail(template_prefix, email, context, self.get_from_email())
        if notice is not None:
            return notice.send()
        # A mail the core has no text for keeps the library's text, with the name of the app.
        request = allauth_context.request
        site = copy.copy(get_current_site(request))
        site.name = get_project_name()
        public_host = urlparse(getattr(settings, "PUBLIC_ORIGIN", None) or "").hostname
        if public_host:
            site.domain = public_host
        elif site.domain == "example.com":
            site.domain = site.name
        message = self.render_mail(
            template_prefix, email, {"request": request, "email": email, "current_site": site, **context}
        )
        return message.send()

    def get_client_ip(self, request):
        client_ip = resolve_client_ip(request)
        if client_ip is None:
            raise PermissionDenied("Unable to determine client IP address")
        return client_ip

    def is_open_for_signup(self, request):
        """
        Generic allauth signup endpoints are intentionally closed.

        Projects must route self-signup through the policy-aware register_request
        flow so access-code, domain and QR requirements are enforced centrally.
        """
        return False

    def login(self, request, user):
        response = super().login(request, user)

        if request.resolver_match:
            view_name = request.resolver_match.view_name or ""
            logger.debug(
                "CoreAccountAdapter.login via %s (before=%s)",
                view_name,
                get_security_level(request),
            )

            current = get_security_level(request)

            # 1) Reiner WebAuthn-Login -> immer strong
            if "webauthn" in view_name and ("login" in view_name or "authenticate" in view_name):
                set_security_level(request, "strong")

            # 2) 2FA-/MFA-Authentifizierung (z.B. TOTP, Recovery) -> ebenfalls strong
            elif "2fa" in view_name or "mfa" in view_name:
                set_security_level(request, "strong")

            # 3) Sonst: Standard-Level (typischerweise "basic"),
            #    aber nur, wenn nicht bereits strong/recovery gesetzt wurde.
            else:
                if current not in ("strong", "recovery"):
                    set_security_level(request, getattr(settings, "SECURITY_DEFAULT_LEVEL", "basic"))

            logger.debug(
                "CoreAccountAdapter.login after: auth_level=%s",
                get_security_level(request),
            )

        return response

class CoreMFAAdapter(DefaultMFAAdapter):
    def _get_site_name(self) -> str:
        """The name of a passkey and the issuer of an authenticator app is the app, not the site record."""
        return get_project_name()

    def get_public_key_credential_rp_entity(self) -> dict[str, str]:
        # Derive RP-ID from PUBLIC_ORIGIN so it is stable regardless of how the
        # Host header arrives (direct, Vite proxy with changeOrigin:true, nginx, …).
        # allauth's default uses request.get_host() which changes under proxies.
        name = self._get_site_name()
        public_origin = getattr(settings, "PUBLIC_ORIGIN", None)
        if public_origin:
            rp_id = urlparse(public_origin).hostname or "localhost"
        else:
            from allauth.core import context
            rp_id = context.request.get_host().partition(":")[0]
        return {"id": rp_id, "name": name}

    def on_authentication_success(self, request, user, **kwargs):
        # Successful MFA implies strong session security
        if getattr(request, "user", None) and request.user.is_authenticated:
            set_security_level(request, "strong")
        return super().on_authentication_success(request, user, **kwargs)
