"""Operators and privileged users work without a purchase (DCM-BILL-30): ``access_state``, ``me/`` and ``operator/``."""
import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory, override_settings
from django.utils import timezone

from django_core_micha.ai_policy.groups import set_group
from django_core_micha.ai_policy.models import UserBillingGroup
from django_core_micha.billing import operator
from django_core_micha.billing.services import access_state
from django_core_micha.billing.tests.purchase_support import stored_purchase
from django_core_micha.billing.views import me

pytestmark = pytest.mark.django_db

APP = "free-groups"
FREE = {"status": "active", "source": "free", "ends_at": None}


@pytest.fixture(autouse=True)
def settings_for_the_app():
    with override_settings(
        DCM_AI_PAID=True, DCM_BILLING_APP=APP, SECURITY_DEFAULT_LEVEL="basic", SECURITY_LEVELS=("basic", "strong"),
        INVITE_MIN_ROLE_LEVEL=2, AUTH_POLICY_WRITE_MIN_ROLE_LEVEL=3, INVITE_ADMIN_ROLES=(),
        ROLE_DEFINITIONS={"user": {"level": 1}}, DEFAULT_ROLE_CODE="user",
    ):
        yield


def user(email, **kwargs):
    return get_user_model().objects.create_user(username=email, email=email, **kwargs)


def privileged(email):
    person = user(email)
    set_group(person, "privileged")
    return person


def operator_user(email):
    return user(email, is_staff=True, is_superuser=True)


def as_user(person, path="/"):
    req = RequestFactory().get(path)
    req.user = person
    req.session = {"auth_level": "strong"}
    return req


def access_of(person):
    return json.loads(me(as_user(person, "/me/")).content)["access"]


def account_row(admin, person):
    rows = json.loads(operator.accounts(as_user(admin, "/?page_size=100")).content)["results"]
    return next(row for row in rows if row["user_id"] == person.pk)


def test_access_state_of_both_groups_without_a_purchase_is_free_and_active():
    for person in (privileged("priv@example.test"), operator_user("op@example.test")):
        state = access_state(person)
        assert (state.status, state.source, state.ends_at) == ("active", "free", None)


def test_a_plain_user_without_a_purchase_stays_read_only():
    state = access_state(user("plain@example.test"))
    assert (state.status, state.source, state.ends_at) == ("read_only", None, None)


def test_withdrawing_the_group_returns_to_purchase_rules():
    person = privileged("withdrawn@example.test")
    assert access_state(person).source == "free"
    UserBillingGroup.objects.filter(user=person).delete()
    assert access_state(person).status == "read_only"
    set_group(person, "privileged")
    set_group(person, "user")
    assert (access_state(person).status, access_state(person).source) == ("read_only", None)


def test_a_deactivated_superuser_is_no_operator_and_has_no_free_access():
    person = operator_user("inactive-op@example.test")
    get_user_model().objects.filter(pk=person.pk).update(is_active=False)
    person.refresh_from_db()
    assert access_state(person).status == "read_only"


def test_a_purchase_does_not_change_the_free_state_of_a_group_member():
    person = privileged("paying-priv@example.test")
    stored_purchase(person, "priv-sub", app=APP, product_id="basic", end=timezone.now() + timedelta(days=5))
    assert access_state(person).source == "free"


def test_me_reports_free_access_for_both_groups_and_read_only_for_a_user():
    assert access_of(privileged("me-priv@example.test")) == FREE
    assert access_of(operator_user("me-op@example.test")) == FREE
    assert access_of(user("me-user@example.test")) == {"status": "read_only", "source": None, "ends_at": None}


def test_me_after_the_group_was_withdrawn_is_read_only_again():
    person = privileged("me-withdrawn@example.test")
    assert access_of(person) == FREE
    set_group(person, "user")
    assert access_of(person)["status"] == "read_only"


def test_operator_accounts_list_shows_free_access_for_both_groups_and_matches_access_state():
    admin = operator_user("list-op@example.test")
    priv = privileged("list-priv@example.test")
    plain = user("list-plain@example.test")
    withdrawn = privileged("list-withdrawn@example.test")
    set_group(withdrawn, "user")
    for person in (admin, priv, plain, withdrawn):
        state = access_state(person)
        row = account_row(admin, person)
        assert row["access"] == {"status": state.status, "source": state.source,
                                 "ends_at": state.ends_at.isoformat() if state.ends_at else None}
    assert account_row(admin, priv)["access"] == FREE and account_row(admin, priv)["plan_key"] is None
    assert account_row(admin, admin)["access"] == FREE
    assert account_row(admin, plain)["access"]["status"] == "read_only"
    assert account_row(admin, withdrawn)["access"]["status"] == "read_only"


def test_operator_overview_counts_the_free_groups_once():
    admin = operator_user("ov-free-op@example.test")
    privileged("ov-free-priv@example.test")
    both = privileged("ov-free-both@example.test")
    stored_purchase(both, "ov-sub", app=APP, product_id="basic", end=timezone.now() + timedelta(days=5))
    paying = user("ov-free-paying@example.test")
    stored_purchase(paying, "ov-paying", app=APP, product_id="basic", end=timezone.now() + timedelta(days=5))
    data = json.loads(operator.overview(as_user(admin)).content)
    assert data["accounts"]["by_source"]["free"] == 3  # the operator and both privileged users
    assert data["accounts"]["by_source"]["subscription"] == {"basic": 1}  # the paying user only
    assert data["accounts"]["active"] == 4


def test_a_superuser_who_also_holds_the_privileged_group_is_counted_once():
    admin = operator_user("both-op@example.test")
    UserBillingGroup.objects.create(user=admin, group="privileged")  # set_group refuses a superuser, the table does not
    data = json.loads(operator.overview(as_user(admin)).content)
    assert data["accounts"] == {"active": 1, "by_source": {"subscription": {}, "team": 0, "trial": 0, "free": 1}}


def test_operator_queries_do_not_grow_with_the_number_of_free_people():
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    admin = operator_user("fixed-op@example.test")

    def queries():
        with CaptureQueriesContext(connection) as captured:
            response = operator.accounts(as_user(admin, "/?page_size=100"))
        return len(captured), json.loads(response.content)["results"]

    few, _ = queries()
    for i in range(6):
        privileged(f"fixed-priv{i}@example.test")
    many, rows = queries()
    assert many == few
    assert sum(1 for row in rows if row["access"] == FREE) == 7  # the operator and the six privileged users
