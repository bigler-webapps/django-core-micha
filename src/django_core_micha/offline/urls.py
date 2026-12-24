"""Include in an app's root URLconf before its catch-all: `path("", include("django_core_micha.offline.urls"))`."""

from django.urls import path

from .worker import service_worker

urlpatterns = [
    path("sw.js", service_worker, name="dcm-offline-service-worker"),
]
