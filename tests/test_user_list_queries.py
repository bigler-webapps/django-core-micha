"""The user list reads the second factors of all listed people with one query."""

import pytest
from allauth.mfa.models import Authenticator
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.auth.security import get_user_security_state
from django_core_micha.auth.serializers import BaseUserSerializer
from django_core_micha.auth.views import BaseUserViewSet

SETTINGS = {
    "SECURITY_LEVELS": ["basic", "strong"],
    "SECURITY_DEFAULT_LEVEL": "basic",
}
TYPES = Authenticator.Type


class AppUserViewSet(BaseUserViewSet):
    """An app that builds its list on the queryset of the core."""

    serializer_class = BaseUserSerializer

    def get_queryset(self):
        return super().get_queryset().order_by("pk")


class OwnQuerysetViewSet(BaseUserViewSet):
    """An app that ignores the queryset of the core and builds its own."""

    serializer_class = BaseUserSerializer

    def get_queryset(self):
        return self.queryset.all().order_by("pk")


class ListViewSet(BaseUserViewSet):
    """An app whose get_queryset returns a plain list of user objects."""

    serializer_class = BaseUserSerializer

    def get_queryset(self):
        return list(super().get_queryset().order_by("pk"))


class UnionViewSet(BaseUserViewSet):
    """An app whose get_queryset returns a union of two user querysets."""

    serializer_class = BaseUserSerializer

    def get_queryset(self):
        users = get_user_model().objects
        return users.filter(username__startswith="ul-u-a").union(
            users.filter(username__startswith="ul-u-b")
        ).order_by("pk")


def make_user(username, *types, **fields):
    user = get_user_model().objects.create_user(
        username=username, email=f"{username}@example.test", password="password", **fields
    )
    for factor_type in types:
        Authenticator.objects.create(user=user, type=factor_type, data={})
    return user


def make_viewer():
    return make_user("ul-viewer", is_superuser=True, is_staff=True)


def request_for(user, path="/users/"):
    request = APIRequestFactory().get(path)
    request.user = user
    request.session = {}
    force_authenticate(request, user=user)
    return request


def call(action, user, viewset=AppUserViewSet, **kwargs):
    request = request_for(user)
    response = viewset.as_view({"get": action})(request, **kwargs)
    assert response.status_code == 200, response.data
    return response.data, request


def queryset_for(action, user):
    view = AppUserViewSet()
    view.action = action
    view.request = request_for(user)
    return view.filter_queryset(view.get_queryset())


@pytest.mark.django_db
@override_settings(**SETTINGS)
@pytest.mark.parametrize("count", [3, 10])
def test_list_reads_second_factors_with_one_query(count):
    viewer = make_viewer()
    for index in range(count):
        make_user(f"ul-{count}-{index}", TYPES.TOTP)

    with CaptureQueriesContext(connection) as queries:
        rows, _ = call("list", viewer)

    assert len(rows) == count + 1
    factor_queries = [q for q in queries.captured_queries if "mfa_authenticator" in q["sql"].lower()]
    assert len(factor_queries) == 1, factor_queries


@pytest.mark.django_db
@override_settings(**SETTINGS)
def test_list_of_an_app_that_ignores_the_core_queryset_reads_second_factors_with_one_query():
    viewer = make_viewer()
    for index in range(5):
        make_user(f"ul-own-{index}", TYPES.TOTP)

    with CaptureQueriesContext(connection) as queries:
        rows, _ = call("list", viewer, viewset=OwnQuerysetViewSet)

    assert len(rows) == 6
    factor_queries = [q for q in queries.captured_queries if "mfa_authenticator" in q["sql"].lower()]
    assert len(factor_queries) == 1, factor_queries


@pytest.mark.django_db
@override_settings(**SETTINGS)
def test_list_rows_equal_the_state_of_the_single_person():
    viewer = make_viewer()
    users = [
        viewer,
        make_user("ul-totp", TYPES.TOTP),
        make_user("ul-webauthn", TYPES.WEBAUTHN),
        make_user("ul-recovery", TYPES.RECOVERY_CODES),
        make_user("ul-several", TYPES.TOTP, TYPES.WEBAUTHN, TYPES.RECOVERY_CODES),
        make_user("ul-none"),
    ]

    rows, request = call("list", viewer)

    assert [row["id"] for row in rows] == [user.pk for user in users]
    for user, row in zip(users, rows):
        fresh = get_user_model().objects.get(pk=user.pk)
        assert row["security_state"] == get_user_security_state(fresh, request=request)
    assert [
        (row["security_state"]["has_totp"], row["security_state"]["has_webauthn"],
         row["security_state"]["has_recovery_codes"])
        for row in rows
    ] == [
        (False, False, False),
        (True, False, False),
        (False, True, False),
        (False, False, True),
        (True, True, True),
        (False, False, False),
    ]


@pytest.mark.django_db
@override_settings(**SETTINGS)
def test_list_of_an_app_returning_a_list_or_a_union_is_read_without_error():
    viewer = make_viewer()
    first = make_user("ul-u-a", TYPES.TOTP)
    second = make_user("ul-u-b", TYPES.WEBAUTHN)

    list_rows, request = call("list", viewer, viewset=ListViewSet)
    union_rows, _ = call("list", viewer, viewset=UnionViewSet)

    assert [row["id"] for row in list_rows] == [viewer.pk, first.pk, second.pk]
    assert [row["id"] for row in union_rows] == [first.pk, second.pk]
    for rows in (list_rows, union_rows):
        for row in rows:
            fresh = get_user_model().objects.get(pk=row["id"])
            assert row["security_state"] == get_user_security_state(fresh, request=request)
    assert union_rows[0]["security_state"]["has_totp"] is True
    assert union_rows[1]["security_state"]["has_webauthn"] is True


@pytest.mark.django_db
@override_settings(**SETTINGS)
def test_regular_user_lists_exactly_the_own_row():
    regular = make_user("ul-regular", TYPES.TOTP)
    make_user("ul-stranger", TYPES.WEBAUTHN)

    # The test settings have no profile model, which ``can_manage`` reads for
    # everybody but a superuser; it is not part of this criterion.
    class NoProfileSerializer(BaseUserSerializer):
        def get_can_manage(self, obj):
            return False

    class RegularViewSet(AppUserViewSet):
        serializer_class = NoProfileSerializer

    rows, request = call("list", regular, viewset=RegularViewSet)

    assert [row["id"] for row in rows] == [regular.pk]
    fresh = get_user_model().objects.get(pk=regular.pk)
    assert rows[0]["security_state"] == get_user_security_state(fresh, request=request)
    assert rows[0]["security_state"]["has_totp"] is True


@pytest.mark.django_db
@override_settings(**SETTINGS)
def test_object_without_preloaded_factors_is_read_from_the_database():
    viewer = make_viewer()
    user = make_user("ul-plain", TYPES.TOTP)

    state = BaseUserSerializer(user, context={"request": request_for(viewer)}).data["security_state"]

    assert state["has_totp"] is True


@pytest.mark.django_db
@override_settings(**SETTINGS)
def test_only_the_list_preloads_and_the_own_account_is_read_fresh():
    viewer = make_viewer()
    rows, _ = call("list", viewer)
    assert rows[0]["security_state"]["has_totp"] is False

    Authenticator.objects.create(user=viewer, type=TYPES.TOTP, data={})

    own, _ = call("current", viewer)
    single, _ = call("retrieve", viewer, pk=viewer.pk)
    assert own["security_state"]["has_totp"] is True
    assert single["security_state"]["has_totp"] is True
    assert queryset_for("list", viewer)._prefetch_related_lookups
    for action in ("retrieve", "current", "update", "partial_update", "destroy"):
        assert not queryset_for(action, viewer)._prefetch_related_lookups, action
