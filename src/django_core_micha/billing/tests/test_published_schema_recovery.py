import json
from types import SimpleNamespace

import pytest
import yaml
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory

from django_core_micha.billing import stripe_service
from django_core_micha.billing.config import load_billing_config
from django_core_micha.billing.models import (AnnualInstallment, BillingCustomer, Contract,
    PublishedCatalogue, PublishedPriceIdentity, StripePrice, TokenEntry)
from django_core_micha.billing.views import checkout


@pytest.mark.django_db(transaction=True)
def test_abort_adoption_keeps_latest_schema_and_legacy_flow(tmp_path, monkeypatch, settings, django_user_model):
    settings.DCM_BILLING_APP = "sample"
    settings.DCM_BILLING_FILE = tmp_path / "billing.yaml"
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({"app": "sample", "currency": "chf", "token_rates": {},
        "plans": [{"key": "legacy", "kind": "token_package", "name": "Legacy", "amount_cents": 500,
                   "tokens": 75, "tax_code": "tx"}]}))
    user = django_user_model.objects.create_user(username="schema-recovery")
    BillingCustomer.objects.create(user=user, stripe_customer_id="cus_legacy")
    StripePrice.objects.create(app="sample", plan_key="legacy", version=1, lookup_key="legacy",
        fingerprint="legacy", stripe_product_id="prod_legacy", stripe_price_id="price_legacy")
    assert load_billing_config().plans[0].key == "legacy"
    assert not PublishedCatalogue.objects.exists() and not PublishedPriceIdentity.objects.exists()
    assert not AnnualInstallment.objects.exists()
    fake = SimpleNamespace(checkout=SimpleNamespace(Session=SimpleNamespace(
        create=lambda **kwargs: SimpleNamespace(url="https://example.test/legacy"))))
    monkeypatch.setattr(stripe_service, "_stripe", lambda: fake)
    request = RequestFactory().post("/checkout", data=json.dumps({"plan_key": "legacy"}), content_type="application/json")
    request.user = user
    assert checkout(request).status_code == 200
    event = {"type": "checkout.session.completed", "data": {"object": {"id": "cs_legacy", "payment_status": "paid",
        "currency": "chf", "metadata": {"app": "sample", "plan_key": "legacy", "user_id": str(user.pk)}}}}
    with transaction.atomic():
        assert stripe_service.process_stripe_event(event) == "processed"
    assert TokenEntry.objects.get().amount == 75
    contract = Contract.objects.create(user=user, app="sample", kind="token_package", plan_key="legacy", stripe_object_id="cs_legacy")
    assert Contract.objects.get(pk=contract.pk).published_price_id is None
    executor = MigrationExecutor(connection)
    assert executor.migration_plan(executor.loader.graph.leaf_nodes("dcm_billing")) == []
    assert not PublishedCatalogue.objects.exists() and not AnnualInstallment.objects.exists()
