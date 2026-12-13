import pytest

from django_core_micha.billing.central_payments import CentralUnavailable
from django_core_micha.billing.object_checkout import ObjectCheckoutConflict, start_object_checkout
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.tests.central_fakes import catalogue, install

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def project(catalogue, settings, monkeypatch, django_user_model):
    fake = install(monkeypatch, settings)
    offer = {"key": "project", "kind": "object_subscription", "name": "Project", "tax_code": "tx",
             "member_limit": 5, "prices": {"month": {"chf": 1000}}}
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=2, content={"offers": [offer]})
    user = django_user_model.objects.create_user(username="buyer")
    args = dict(object_key="project-1", plan_key="project", idempotency_key="a" * 16,
        authorize=lambda u, k: True, success_url="https://app.test/ok", cancel_url="https://app.test/no",
        term="month", currency="chf", offer_revision=2)
    return fake, user, args


def test_checkout_project_and_conflict(project, django_user_model):
    fake, user, args = project
    attempt = start_object_checkout(user=user, **args)
    assert fake.calls[0][2]["beneficiary"] == {"type": "project", "id": "project-1"}
    assert start_object_checkout(user=user, **args).pk == attempt.pk
    other = django_user_model.objects.create_user(username="other")
    with pytest.raises(ObjectCheckoutConflict):
        start_object_checkout(user=other, **args)
    with pytest.raises(PermissionError):
        start_object_checkout(user=other, **{**args, "authorize": lambda u, k: False})


def test_unknown_outcome_reuses_attempt(project, monkeypatch):
    fake, user, args = project
    from django_core_micha.billing import central_payments
    def fail(*args):
        raise TimeoutError()
    monkeypatch.setattr(central_payments, "_transport", fail)
    with pytest.raises(CentralUnavailable):
        start_object_checkout(user=user, **args)
    from django_core_micha.billing.models import ObjectCheckoutAttempt
    attempt = ObjectCheckoutAttempt.objects.get()
    monkeypatch.setattr(central_payments, "_transport", fake)
    assert start_object_checkout(user=user, **args).pk == attempt.pk


def test_uncertain_retry_after_new_revision(project, monkeypatch):
    fake, user, args = project
    from django_core_micha.billing import central_payments
    def uncertain(*call):
        fake(*call)
        raise TimeoutError()
    monkeypatch.setattr(central_payments, "_transport", uncertain)
    with pytest.raises(CentralUnavailable):
        start_object_checkout(user=user, **args)
    offer = {"key": "project", "kind": "object_subscription", "name": "Project", "tax_code": "tx",
             "member_limit": 9, "prices": {"month": {"chf": 1200}}}
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=3, content={"offers": [offer]})
    monkeypatch.setattr(central_payments, "_transport", fake)
    start_object_checkout(user=user, **args)
    assert fake.calls[0][2] == fake.calls[1][2]
