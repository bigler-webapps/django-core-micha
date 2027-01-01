# django_core_micha/api_urls.py
from django.apps import apps
from django.conf import settings
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from allauth.headless import app_settings as headless_settings
from allauth.headless.constants import Client

# Views
from django_core_micha.invitations.views import PasswordResetConfirmView
from django_core_micha.invitations import urls as invitations_urls
from django_core_micha.notifications import urls as notifications_urls
from django_core_micha.messaging import urls as messaging_urls
from django_core_micha.activity import urls as activity_urls
from django_core_micha.onboarding import urls as onboarding_urls
from django_core_micha.auth.views import (
    csrf_token_view,
    auth_methods_view,
    RecoveryRequestViewSet,
    recovery_complete_view,
    recovery_session_token_view,
)
from django_core_micha.health.views import healthz_view
from django_core_micha.bootstrap import bootstrap_view

router = DefaultRouter()
router.register(
    r"recovery-requests",
    RecoveryRequestViewSet,
    basename="recovery-request",
)

# The confirmation of an account opened with a provider (DCM-AUTH-18), only where
# the social account app is installed. It takes allauth's place at its path, so it
# stands before the headless include below.
social_signup_urls = []
if apps.is_installed("allauth.socialaccount") and Client.BROWSER in headless_settings.CLIENTS:
    from django_core_micha.auth.social_signup_views import SocialSignupView

    social_signup_urls.append(
        path(
            "auth/browser/v1/auth/provider/signup",
            SocialSignupView.as_api_view(client=Client.BROWSER),
            name="dcm-social-signup",
        )
    )

urlpatterns = [
    path("bootstrap/", bootstrap_view, name="dcm-bootstrap"),
    # Health probe (public, no auth) — used by Uptime Kuma and the
    # staging-health PR gate. Checks DB + cache.
    path("healthz", healthz_view, name="healthz"),

    *social_signup_urls,
    # Allauth Headless Endpoints (Login, Signup, MFA, etc.)
    # URLs sind dann z.B. /api/auth/login, /api/auth/signup
    path("auth/", include("allauth.headless.urls")),
    # OAuth provider callback/login URLs required by allauth social providers.
    # Mounted under /api/accounts/* so they work in SPA setups behind /api proxy.
    path("accounts/", include("allauth.urls")),
    path("accounts/mfa/", include("allauth.mfa.urls")),
    
    # Hilfs-Endpoint für CSRF (wichtig für SPA)
    path("csrf/", csrf_token_view, name="csrf-token"),
    path("auth-methods/", auth_methods_view, name="auth-methods"),
    
    # Support-APIs (Recovery Requests verwalten)
    path("support/", include(router.urls)),
    
    # Recovery Abschluss (User klickt auf Link)
    path(
        "mfa/recovery/<str:token>/",
        recovery_complete_view,
        name="mfa-recovery-complete",
    ),

    # S164: one-shot session handoff. After `recovery_complete_view` parks
    # the plaintext token in the user's server session and redirects to
    # `/login#recovery=ok`, the SPA pulls the token back from here and
    # submits it in the `/recovery-login` POST body. Pops on every read.
    path(
        "auth/recovery/session-token/",
        recovery_session_token_view,
        name="mfa-recovery-session-token",
    ),

    # Password Reset Confirm (User klickt auf E-Mail Link)
    path(
        "users/password-reset/<uidb64>/<token>/", 
        PasswordResetConfirmView.as_view(), 
        name="password-reset-api"
    ),

    # Access-Code-API (Einladungen)
    # Hängt AccessCodeViewSet unter /access-codes/ ein
    path("", include(invitations_urls)),
    path("notifications/", include(notifications_urls)),
    path("messaging/", include(messaging_urls)),
    path("activity/", include(activity_urls)),
    path("onboarding/", include(onboarding_urls)),
]

# The public payment routes of an app's own orders exist only where the shop module is switched on.
if apps.is_installed("django_core_micha.shop"):
    urlpatterns.append(path("shop/", include("django_core_micha.shop.urls")))

# The optional MCP routes are selected when this URLconf is loaded.
if apps.is_installed("django_core_micha.assistant") and getattr(settings, "DCM_ASSISTANT_MCP_ENABLED", False) is True:
    from django_core_micha.assistant.mcp_protocol import MCPTransportView
    urlpatterns.append(path("mcp", MCPTransportView.as_view()))
    urlpatterns.append(path("mcp/", include("django_core_micha.assistant.mcp_urls")))
