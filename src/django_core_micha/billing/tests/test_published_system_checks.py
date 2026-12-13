import pytest
import yaml
from django.core import checks
from django.db import ProgrammingError

from django_core_micha.billing.config import load_billing_config


def test_published_system_check_never_queries_catalogue(tmp_path, settings, monkeypatch):
    settings.DCM_BILLING_APP = "sample"
    settings.DCM_BILLING_FILE = tmp_path / "billing.yaml"
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({"app": "sample", "catalogue": "published", "token_rates": {}}))
    settings.ENV_TYPE = "production"
    settings.BCO_PAYMENTS_URL = settings.BCO_PAYMENTS_TOKEN = settings.BCO_PAYMENTS_ENVIRONMENT = ""
    def unavailable(app):
        raise ProgrammingError("catalogue table missing")
    monkeypatch.setattr("django_core_micha.billing.offer_catalogue.load_published_plans", unavailable)
    ids = {item.id for item in checks.run_checks()}
    assert "dcm_billing.E001" not in ids
    assert "dcm_billing.E005" in ids
    with pytest.raises(ProgrammingError):
        load_billing_config()
