"""Routes of an app that signs in with Google and Microsoft (the core's API routes
and the one user viewset an app mounts)."""
from django.contrib.auth import get_user_model
from django.urls import include, path
from rest_framework import serializers
from rest_framework.routers import DefaultRouter

from django_core_micha.api_urls import urlpatterns as api_urlpatterns
from django_core_micha.auth.views import BaseUserViewSet


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = get_user_model()
        fields = ["id", "email", "first_name", "last_name"]


class UserViewSet(BaseUserViewSet):
    """The app's viewset: its registration rules (``policy``) and its hook."""

    serializer_class = UserSerializer
    policy = None
    hook_calls = []

    def get_auth_policy(self):
        return type(self).policy

    def apply_registration_context(self, user, registration_context):
        profile = getattr(user, "profile", None)
        type(self).hook_calls.append(
            {
                "user": user.pk,
                "context": registration_context,
                "is_new": getattr(profile, "is_new", None),
                "is_invited": getattr(profile, "is_invited", None),
                "language": getattr(profile, "language", None),
            }
        )


users_router = DefaultRouter()
users_router.register(r"", UserViewSet, basename="user")

urlpatterns = [
    path("api/", include(api_urlpatterns)),
    path("api/users/", include(users_router.urls)),
]
