import pytest
from django.test import RequestFactory


@pytest.fixture(autouse=True)
def _factory_requests_skip_csrf(monkeypatch):
    """The views enforce CSRF explicitly; factory requests opt out so the tests exercise the view logic."""
    original = RequestFactory.request

    def request(self, **kwargs):
        built = original(self, **kwargs)
        built._dont_enforce_csrf_checks = True
        return built

    monkeypatch.setattr(RequestFactory, "request", request)


@pytest.fixture
def projects(settings):
    """An app whose projects count by their owner."""
    from django_core_micha.billing.tests.team_support import Projects

    app = Projects()
    settings.DCM_BILLING_PROJECTS = app
    return app
