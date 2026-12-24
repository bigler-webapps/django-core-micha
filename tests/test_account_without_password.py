"""An account opened with a provider has no password and is a full account:
it can get one, says that it has none, and keeps a way to sign in."""
import re
from types import SimpleNamespace

import pytest
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from rest_framework.throttling import ScopedRateThrottle

import django_core_micha.auth.signals  # noqa: F401  (the audit receivers)
from django_core_micha.auth.account_password import has_password

pytestmark = pytest.mark.django_db

User = get_user_model()
BASE = "/api/auth/browser/v1"
CHANGE = f"{BASE}/account/password/change"
PROVIDERS = f"{BASE}/account/providers"
PASSWORD = "Existing-Password-927!"
NEW_PASSWORD = "Brand-New-Password-927!"
JSON = "application/json"


def google_account(email="ada@example.test"):
    """An account opened with Google: a confirmed address, no password."""
    user = User.objects.create_user(username=email, email=email, password=None)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    SocialAccount.objects.create(user=user, provider="google", uid="google-1", extra_data={})
    return user


def password_account(email="bob@example.test"):
    user = User.objects.create_user(username=email, email=email, password=PASSWORD)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


@pytest.fixture
def reset_mails(social_api, monkeypatch):
    """The reset mails, handed over instead of sent from a thread."""
    sent = []
    monkeypatch.setattr(
        "django_core_micha.invitations.mixins._reset_mail_executor",
        SimpleNamespace(submit=lambda deliver, user, url: sent.append((user, url))),
    )
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES", {"password_reset": "1000/hour"})
    return sent


def test_forgot_password_gives_an_account_without_a_password_its_first(client, reset_mails):
    user = google_account()

    requested = client.post("/api/users/reset-request/", {"email": user.email}, content_type=JSON)

    assert requested.status_code == 200
    assert requested.json() == {"code": "Auth.RESET_REQUEST_ACCEPTED"}
    [(recipient, url)] = reset_mails
    assert recipient == user
    uid, token = re.search(r"/reset/([^/]+)/([^/]+)/", url).groups()
    done = client.post(
        f"/api/users/password-reset/{uid}/{token}/", {"new_password": NEW_PASSWORD}, content_type=JSON
    )
    assert done.status_code == 200, done.content
    assert done.json() == {"code": "Auth.RESET_PASSWORD_SUCCESS"}
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert has_password(user)
    assert SocialAccount.objects.filter(user=user).exists()


def test_signed_in_account_without_a_password_sets_one_without_a_former_one(client, social_api):
    user = google_account()
    client.force_login(user)

    response = client.post(CHANGE, {"new_password": NEW_PASSWORD}, content_type=JSON)

    assert response.status_code == 200, response.content
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)


def test_a_former_password_is_still_required_where_one_exists(client, social_api):
    user = password_account()
    client.force_login(user)

    missing = client.post(CHANGE, {"new_password": NEW_PASSWORD}, content_type=JSON)
    wrong = client.post(
        CHANGE, {"current_password": "Wrong-Password-927!", "new_password": NEW_PASSWORD}, content_type=JSON
    )

    assert (missing.status_code, wrong.status_code) == (400, 400)
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
    right = client.post(
        CHANGE, {"current_password": PASSWORD, "new_password": NEW_PASSWORD}, content_type=JSON
    )
    assert right.status_code == 200, right.content
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)


def test_the_flag_about_the_password_is_in_one_s_own_data_and_nowhere_else(
    client, social_api, monkeypatch
):
    monkeypatch.setattr("django_core_micha.auth.views.can_view_users_admin", lambda user, request=None: True)
    ada, bob = google_account(), password_account()
    client.force_login(ada)

    current = client.get("/api/users/current/")
    assert current.status_code == 200
    assert current.json()["has_password"] is False
    listed = client.get("/api/users/")
    assert listed.status_code == 200
    assert {person["email"] for person in listed.json()} == {ada.email, bob.email}
    assert not [person for person in listed.json() if "has_password" in person]
    detail = client.get(f"/api/users/{bob.pk}/")
    assert detail.status_code == 200
    assert "has_password" not in detail.json()

    client.force_login(bob)
    current = client.get("/api/users/current/")
    assert current.status_code == 200
    assert current.json()["has_password"] is True


def test_a_person_without_admin_rights_is_not_told_about_another_one_s_password(
    client, social_api, monkeypatch
):
    monkeypatch.setattr("django_core_micha.auth.views.can_view_users_admin", lambda user, request=None: False)
    ada, bob = google_account(), password_account()
    client.force_login(ada)

    listed = client.get("/api/users/")
    detail = client.get(f"/api/users/{bob.pk}/")

    assert b"has_password" not in listed.content  # whatever the status
    assert b"has_password" not in detail.content


def test_invited_account_with_its_empty_password_has_none(social_api):
    invited = User.objects.create(username="new@example.test", email="new@example.test")

    assert invited.has_usable_password()  # what Django says of an empty password
    assert not has_password(invited)


def test_the_flag_is_also_in_the_answer_to_a_change_of_one_s_own_data(client, social_api):
    user = google_account()
    client.force_login(user)

    response = client.patch("/api/users/current/", {"first_name": "Ada"}, content_type=JSON)

    assert response.status_code == 200, response.content
    assert response.json()["has_password"] is False


def test_invited_account_cannot_remove_its_only_connection(client, social_api):
    invited = User.objects.create(username="new@example.test", email="new@example.test")
    EmailAddress.objects.create(user=invited, email=invited.email, verified=True, primary=True)
    SocialAccount.objects.create(user=invited, provider="google", uid="google-1", extra_data={})
    client.force_login(invited)

    refused = client.delete(PROVIDERS, {"provider": "google", "account": "google-1"}, content_type=JSON)

    assert refused.status_code == 400
    assert [error["code"] for error in refused.json()["errors"]] == ["no_password"]
    assert SocialAccount.objects.filter(user=invited).count() == 1


def test_removing_the_only_way_in_is_refused_but_another_connection_or_a_password_allows_it(
    client, social_api
):
    user = google_account()
    client.force_login(user)
    google = {"provider": "google", "account": "google-1"}

    listed = client.get(PROVIDERS)
    assert listed.status_code == 200
    assert [(a["provider"]["id"], a["uid"]) for a in listed.json()["data"]] == [("google", "google-1")]

    refused = client.delete(PROVIDERS, google, content_type=JSON)
    assert refused.status_code == 400
    assert [error["code"] for error in refused.json()["errors"]] == ["no_password"]
    assert SocialAccount.objects.filter(user=user).count() == 1

    # Another connection is another way in.
    SocialAccount.objects.create(user=user, provider="microsoft", uid="microsoft-1", extra_data={})
    removed = client.delete(PROVIDERS, google, content_type=JSON)
    assert removed.status_code == 200, removed.content
    assert [a["provider"]["id"] for a in removed.json()["data"]] == ["microsoft"]

    # So is a password.
    user.set_password(NEW_PASSWORD)
    user.save()
    client.force_login(user)
    last = client.delete(PROVIDERS, {"provider": "microsoft", "account": "microsoft-1"}, content_type=JSON)
    assert last.status_code == 200, last.content
    assert last.json()["data"] == []


@pytest.mark.parametrize("uid", ["google-2", "google-unknown"], ids=["of-another-person", "unknown"])
def test_a_connection_of_another_person_or_an_unknown_one_is_not_removed(client, social_api, uid):
    user = google_account()
    SocialAccount.objects.create(user=user, provider="microsoft", uid="microsoft-1", extra_data={})
    other = password_account()
    SocialAccount.objects.create(user=other, provider="google", uid="google-2", extra_data={})
    client.force_login(user)

    refused = client.delete(PROVIDERS, {"provider": "google", "account": uid}, content_type=JSON)

    assert refused.status_code == 400
    assert SocialAccount.objects.filter(user=user).count() == 2
    assert SocialAccount.objects.filter(user=other, uid="google-2").exists()
