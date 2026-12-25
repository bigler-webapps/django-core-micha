"""A password removed on purpose stays removed; a provider sign-in keeps a password."""

import pytest
from allauth.account.internal.flows import login as login_flows
from allauth.socialaccount.models import SocialAccount
from django.test import RequestFactory

from tests.test_social_auto_connect import User, add_local_email, make_user
from tests.test_social_signup import (
    PASSWORD,
    SESSION,
    browser,  # noqa: F401  (fixture)
    confirmed_account,
    google_person,
    returned,
    sign_in,  # noqa: F401  (fixture)
)


@pytest.mark.django_db
@pytest.mark.parametrize("update_fields", [None, ["password"]])
def test_saving_after_set_unusable_password_removes_the_password(update_fields):
    user = make_user("removed@example.com")
    assert user.has_usable_password()

    user.set_unusable_password()
    user.save(update_fields=update_fields)

    assert not User.objects.get(pk=user.pk).has_usable_password()


@pytest.mark.django_db
@pytest.mark.parametrize("update_fields", [None, ["password"]])
def test_saving_after_setting_an_empty_password_keeps_the_empty_value(update_fields):
    """has_usable_password() is True for "", so the stored value and check_password are asserted."""
    user = make_user("emptied@example.com")
    assert user.check_password("test-password")

    user.password = ""
    user.save(update_fields=update_fields)

    stored = User.objects.get(pk=user.pk)
    assert stored.password == ""
    assert not stored.check_password("test-password")


@pytest.mark.django_db
def test_google_sign_in_by_confirmed_address_keeps_the_password(
    social_api, browser, sign_in, monkeypatch  # noqa: F811
):
    """The whole sign-in, so that the library's own removal condition is asked."""
    user = confirmed_account("ada@example.test")
    asked = []
    original = login_flows.wipe_credentials_if_unverified

    def spy(request, account, **kwargs):
        asked.append((account.pk, kwargs.get("email")))
        original(request, account, **kwargs)

    monkeypatch.setattr(login_flows, "wipe_credentials_if_unverified", spy)

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == {}
    assert asked == [(user.pk, "ada@example.test")]
    assert SocialAccount.objects.get(user=user).provider == "google"
    assert browser.get(SESSION).status_code == 200
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


@pytest.mark.django_db
def test_library_removal_for_unconfirmed_address_takes_effect():
    user = make_user("unconfirmed@example.com")
    add_local_email(user, user.email, verified=False)
    request = RequestFactory().post("/")
    request.session = {}

    login_flows.wipe_credentials_if_unverified(request, user, email=user.email)

    assert not User.objects.get(pk=user.pk).has_usable_password()
