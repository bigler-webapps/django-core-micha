from django.urls import include, path

urlpatterns = [path("api/ai-policy/", include("django_core_micha.ai_policy.urls"))]
