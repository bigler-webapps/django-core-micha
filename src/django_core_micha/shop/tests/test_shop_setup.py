"""Switching the module on, the system checks and the double of local and test environments."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from django_core_micha.shop.apps import shop_config_check
from django_core_micha.shop.availability import availability
from django_core_micha.shop.models import ShopPayment
from django_core_micha.shop.payments import cancel_payment, read_payment, start_payment
from django_core_micha.shop.testing import create_test_payment
from tests.shop_reactions import reactions

ROOT = Path(__file__).resolve().parents[4]


def check_ids():
    return [error.id for error in shop_config_check(None)]


@pytest.fixture
def double(central, settings):
    settings.DCM_SHOP_TEST_TRANSPORT = True
    settings.PUBLIC_ORIGIN = "https://shop.example.test"
    return central


@pytest.mark.django_db
@pytest.mark.parametrize("env_type", ["local", "test"])
def test_the_double_answers_for_bco(double, settings, env_type):
    settings.ENV_TYPE = env_type
    assert check_ids() == []
    assert availability() == "available"
    started = start_payment("7", "12.50", "A-1", "de")
    assert started.url == f"https://shop.example.test/shop-test-payment?payment={started.reference}"
    assert cancel_payment(started.reference).state == "cancelled"
    create_test_payment("given-reference", "8", ShopPayment.PAID)
    assert read_payment("given-reference").state == "paid"
    create_test_payment("processing-reference", "9", ShopPayment.PROCESSING)
    assert read_payment("processing-reference").state == "processing"
    assert double.calls == []
    assert reactions.calls == [("ended", "7")]


@pytest.mark.django_db
@pytest.mark.parametrize("env_type", ["production", "staging", "edge", ""])
def test_the_double_is_refused_everywhere_else(double, settings, env_type):
    settings.ENV_TYPE = env_type
    assert "dcm_shop.E001" in check_ids()
    for use in (availability, lambda: start_payment("7", "12.50", "A-1", "de"),
                lambda: create_test_payment("reference", "7", ShopPayment.OPEN)):
        with pytest.raises(ImproperlyConfigured):
            use()
    assert not ShopPayment.objects.exists()


@pytest.mark.parametrize("name,value", [
    ("BCO_PAYMENTS_URL", ""), ("DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", ""), ("BCO_PAYMENTS_ENVIRONMENT", "x"),
    ("DCM_BILLING_APP", ""),
])
def test_the_connection_is_checked_outside_local_and_test(central, settings, name, value):
    settings.ENV_TYPE = "production"
    assert check_ids() == []
    setattr(settings, name, value)
    assert check_ids() == ["dcm_shop.E003"]
    settings.ENV_TYPE = "local"
    assert check_ids() == []


@pytest.mark.parametrize("value", [None, "tests.shop_reactions.Reactions", "tests.shop_reactions.missing",
                                   "django.utils.timezone"])
def test_unusable_reactions_are_reported(central, settings, value):
    settings.DCM_SHOP_REACTIONS = value
    assert check_ids() == ["dcm_shop.E002"]


def test_the_module_works_without_the_subscription_module():
    script = textwrap.dedent(
        """
        import django
        django.setup()
        from django.apps import apps
        from django.core.management import call_command
        from django.test.utils import setup_databases, setup_test_environment, teardown_databases

        assert not apps.is_installed("django_core_micha.billing")
        setup_test_environment()
        databases = setup_databases(verbosity=0, interactive=False)
        try:
            call_command("check")
            call_command("makemigrations", "dcm_shop", check=True, dry_run=True, verbosity=0)
            from rest_framework.test import APIClient
            from django_core_micha.shop.payments import start_payment
            started = start_payment("1", "5.00", "A-1", "de")
            assert APIClient().get(f"/payments/{started.reference}/").json()["status"] == "open"
            call_command("shop_sync_payments")
            print("SHOP-ONLY-OK")
        finally:
            teardown_databases(databases, verbosity=0)
        """
    )
    environment = {**os.environ, "DJANGO_SETTINGS_MODULE": "tests.settings_shop_only",
                   "PYTHONPATH": os.pathsep.join((str(ROOT / "src"), str(ROOT)))}
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=environment, capture_output=True,
                            text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SHOP-ONLY-OK" in result.stdout
