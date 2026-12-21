import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from django_core_micha.ai_policy.groups import group_for

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("ai_policy_urls")]


@pytest.fixture
def ai_policy_urls():
    with override_settings(ROOT_URLCONF="tests.urls_ai_policy"):
        yield


@pytest.fixture
def people(django_user_model):
    return {
        "admin": django_user_model.objects.create_superuser("admin", password="x"),
        "plain": django_user_model.objects.create_user("plain"),
        "other": django_user_model.objects.create_user("other"),
    }


def client_for(user=None):
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def test_superuser_is_operator_unassigned_is_user_assigned_is_privileged(people):
    assert group_for(people["admin"]) == "operator"
    assert group_for(people["plain"]) == "user"
    response = client_for(people["admin"]).put(f"/api/ai-policy/groups/{people['plain'].pk}/",
                                               {"group": "privileged"}, format="json")
    assert response.status_code == 200 and response.json() == {"user_id": people["plain"].pk, "group": "privileged"}
    assert group_for(people["plain"]) == "privileged"
    assert group_for(people["other"]) == "user"


def test_inactive_superuser_is_not_operator(people, django_user_model):
    from django_core_micha.ai_policy.models import UserBillingGroup

    people["admin"].is_active = False
    people["admin"].save()
    assert group_for(people["admin"]) == "user"
    UserBillingGroup.objects.create(user=people["admin"], group="privileged")
    assert group_for(people["admin"]) == "privileged"
    assert client_for(people["plain"]).get("/api/ai-policy/groups/").status_code == 403


def test_list_maps_every_user_id_to_its_group(people):
    client_for(people["admin"]).put(f"/api/ai-policy/groups/{people['plain'].pk}/", {"group": "privileged"}, format="json")
    response = client_for(people["admin"]).get("/api/ai-policy/groups/")
    assert response.status_code == 200
    assert response.json() == {str(people["admin"].pk): "operator", str(people["plain"].pk): "privileged",
                               str(people["other"].pk): "user"}


def test_write_refuses_operator_a_superuser_target_and_an_unknown_group(people, django_user_model):
    client = client_for(people["admin"])
    other_admin = django_user_model.objects.create_superuser("admin2", password="x")
    assert client.put(f"/api/ai-policy/groups/{people['plain'].pk}/", {"group": "operator"}, format="json").status_code == 400
    assert client.put(f"/api/ai-policy/groups/{other_admin.pk}/", {"group": "user"}, format="json").status_code == 400
    assert client.put(f"/api/ai-policy/groups/{people['plain'].pk}/", {"group": "root"}, format="json").status_code == 400
    assert client.put(f"/api/ai-policy/groups/{people['plain'].pk}/", {}, format="json").status_code == 400
    assert client.put("/api/ai-policy/groups/999999/", {"group": "user"}, format="json").status_code == 404
    assert group_for(people["plain"]) == "user"


def test_write_and_list_refuse_a_non_superuser_and_anonymous(people):
    path = f"/api/ai-policy/groups/{people['other'].pk}/"
    assert client_for(people["plain"]).put(path, {"group": "privileged"}, format="json").status_code == 403
    assert client_for(people["plain"]).get("/api/ai-policy/groups/").status_code == 403
    assert client_for().put(path, {"group": "privileged"}, format="json").status_code in (401, 403)
    assert client_for().get("/api/ai-policy/groups/").status_code in (401, 403)
    assert group_for(people["other"]) == "user"
