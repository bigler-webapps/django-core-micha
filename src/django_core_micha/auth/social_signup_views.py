"""The confirmation of an account opened with a provider (headless browser API).

Takes the place of allauth's ``auth/provider/signup`` at the same path: the
started registration of the session (kept under a key of the core, which no
library view reads), but nothing the client sends is used, the
rules are checked again, the number of registrations is limited and the
account is made by ``open_account``. The view is not exempt from CSRF.
"""
from __future__ import annotations

from allauth.core import ratelimit
from allauth.headless.base.response import (
    AuthenticationResponse,
    ConflictResponse,
    ForbiddenResponse,
)
from allauth.headless.base.views import APIView
from allauth.headless.socialaccount.response import SocialLoginResponse
from allauth.socialaccount.internal import flows

from django_core_micha.auth.social_signup import (
    SignupRefused,
    clear_started_registration,
    open_account,
    open_signup,
    started_registration,
)


class SocialSignupView(APIView):
    """GET reads the started registration, POST confirms it."""

    def handle(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return ConflictResponse(request)
        sociallogin = started_registration(request)
        if not sociallogin:
            return ConflictResponse(request)
        self.sociallogin = sociallogin
        self.signup = open_signup(request, sociallogin)
        if self.signup is None:
            return ForbiddenResponse(request)
        return super().handle(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return SocialLoginResponse(request, self.sociallogin)

    def post(self, request, *args, **kwargs):
        limited = ratelimit.consume_or_429(request, action="signup")
        if limited is not None:
            return limited
        viewset, email = self.signup
        clear_started_registration(request)  # one confirmation, whatever follows
        try:
            open_account(request, self.sociallogin, viewset, email)
        except SignupRefused:
            return ForbiddenResponse(request)
        response = flows.signup.complete_social_signup(request, self.sociallogin)
        return AuthenticationResponse.from_response(request, response)
