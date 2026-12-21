import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

pytestmark = pytest.mark.django_db


def _catalogue(user):
    from django_core_micha.assistant.views import CatalogueView
    request = APIRequestFactory().get("/assistant/models/")
    force_authenticate(request, user=user)
    return CatalogueView.as_view()(request).data


def test_unmanaged_catalogue_contract_remains_available():
    user = get_user_model().objects.create_user(username="unmanaged-compatible", password="synthetic-test-password")
    rows = [{"driver": "openai_api", "model": "legacy-model", "name": "Legacy model",
        "efforts": ["low"], "billing": "pay_per_use", "default": True}]
    with override_settings(DCM_AI_POLICY_ENABLED=False, DCM_ASSISTANT_CATALOGUE=rows,
                           OPENAI_API_KEY="synthetic-legacy-key"):
        response = _catalogue(user)
    assert response["entries"][0]["driver"] == "openai_api"
    assert response["entries"][0]["model"] == "legacy-model"
