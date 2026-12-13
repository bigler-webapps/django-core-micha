import pytest
import yaml
from django.core.management import call_command
from django.core.management.base import CommandError

from django_core_micha.billing.models import PublishedCatalogue, PublishedPriceIdentity
from django_core_micha.billing.tests.central_fakes import catalogue  # noqa: F401

pytestmark = pytest.mark.django_db


def test_accepted_catalogue_passes(catalogue, capsys):
    call_command("billing_check_catalogue")
    assert "catalogue ok: offers=3 prices=5" in capsys.readouterr().out


def test_missing_identity_blocks_activation(catalogue):
    PublishedPriceIdentity.objects.filter(offer_key="personal", currency="eur").delete()
    with pytest.raises(CommandError, match="personal/month/eur"):
        call_command("billing_check_catalogue")


def test_invalid_stored_catalogue_blocks_activation(catalogue):
    snapshot = PublishedCatalogue.objects.get(scope="offers")
    PublishedCatalogue.objects.filter(pk=snapshot.pk).update(content={"offers": [{"key": "broken"}]})
    with pytest.raises(CommandError, match="invalid"):
        call_command("billing_check_catalogue")


def test_empty_catalogue_and_legacy_app_refuse(tmp_path, settings):
    path = tmp_path / "billing.yaml"
    path.write_text(yaml.safe_dump({"app": "sample", "catalogue": "published", "token_rates": {}}))
    settings.DCM_BILLING_APP, settings.DCM_BILLING_FILE = "sample", path
    with pytest.raises(CommandError, match="no accepted catalogue"):
        call_command("billing_check_catalogue")
    path.write_text(yaml.safe_dump({"app": "sample", "currency": "chf", "token_rates": {},
        "plans": [{"key": "t", "kind": "token_package", "name": "T", "tax_code": "x", "amount_cents": 100, "tokens": 5}]}))
    with pytest.raises(CommandError, match="does not select"):
        call_command("billing_check_catalogue")
