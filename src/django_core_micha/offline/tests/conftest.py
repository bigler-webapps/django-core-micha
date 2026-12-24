import pytest
from django.contrib.auth.models import Group
from django.core.cache import cache

from django_core_micha.offline.tests import action_support as support


@pytest.fixture
def hooks():
    support.HOOKS = support.Hooks()
    yield support.HOOKS
    support.HOOKS = support.Hooks()


@pytest.fixture
def app(settings, hooks, db):
    settings.ROOT_URLCONF = support.__name__
    cache.clear()


@pytest.fixture
def owner(app):
    return support.make_user("one")


@pytest.fixture
def other(app):
    return support.make_user("two")


@pytest.fixture
def group(app):
    return Group.objects.create(name="start")


@pytest.fixture
def owner_client(owner):
    return support.api(owner)


@pytest.fixture
def other_client(other):
    return support.api(other)
