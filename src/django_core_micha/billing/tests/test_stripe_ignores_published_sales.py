import pytest
import yaml

from django_core_micha.billing import stripe_service
from django_core_micha.billing.models import AnnualInstallment, Contract, Purchase, Subscription, TokenEntry
from django_core_micha.billing.tests.central_fakes import catalogue, identity_for, install

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind,container,metadata", [
    ("checkout.session.completed", "line_items", {}),
    ("checkout.session.completed", None, {"offer_key": "personal"}),
    ("checkout.session.completed", None, {"offer_revision": "1"}),
    ("checkout.session.completed", None, {"price_identity": "1"}),
    ("invoice.paid", "lines", {}),
    ("customer.subscription.created", "items", {}),
])
def test_published_event_is_ignored(catalogue, settings, monkeypatch, django_user_model, kind, container, metadata):
    install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="buyer")
    identity = identity_for("sample", "personal", "month", "chf", 1)
    obj = {"id": "event-object", "metadata": {"app": "sample", "user_id": str(user.pk),
           "plan_key": "personal", **metadata}, "payment_status": "paid", "subscription": "sub"}
    if container:
        obj[container] = {"data": [{"price": {"id": identity.price_ref}}]}
    assert stripe_service.process_stripe_event({"type": kind, "data": {"object": obj}}) == "ignored"
    for model in (Purchase, Subscription, Contract, TokenEntry, AnnualInstallment):
        assert not model.objects.exists()


def test_legacy_plan_key_overlap_is_processed(catalogue, settings, monkeypatch, django_user_model):
    install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="buyer")
    identity_for("sample", "personal", "month", "chf", 1)
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({"app": "sample", "currency": "chf", "token_rates": {},
        "plans": [{"key": "personal", "kind": "token_package", "name": "Personal",
                   "amount_cents": 500, "tokens": 75, "tax_code": "tx"}]}))
    obj = {"id": "legacy", "payment_intent": "pi_legacy", "payment_status": "paid", "currency": "chf",
           "metadata": {"app": "sample", "user_id": str(user.pk), "plan_key": "personal"}}
    assert stripe_service.process_stripe_event({"type": "checkout.session.completed", "data": {"object": obj}}) == "processed"
    assert TokenEntry.objects.get().amount == 75
