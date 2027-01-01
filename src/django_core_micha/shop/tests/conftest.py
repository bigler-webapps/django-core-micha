from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.utils import timezone

from django_core_micha.billing.central_payments import set_transport
from django_core_micha.billing.tests.central_fakes import FakeShopCentral
from django_core_micha.shop.models import ShopPayment
from django_core_micha.shop.payments import start_payment
from tests.shop_reactions import reactions


@pytest.fixture
def central(settings):
    """A configured connection to the double of BCO and a clean record of the app's reactions."""
    settings.ENV_TYPE = "test"
    settings.DCM_BILLING_APP = "test-app"
    settings.BCO_PAYMENTS_URL = "https://bco.example.test"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic"
    fake = FakeShopCentral()
    set_transport(fake)
    reactions.reset()
    cache.clear()
    yield fake
    set_transport(None)
    reactions.reset()


@pytest.fixture
def shop(central):
    def start(order_key="7", amount="12.50", order_number="A-1", language="de"):
        return start_payment(order_key, amount, order_number, language)

    def row(reference):
        return ShopPayment.objects.get(reference=reference)

    def age(reference, **fields):
        """Move stored times into the past, for example ``asked_at=11`` seconds or ``created_at=660``."""
        ShopPayment.objects.filter(reference=reference).update(
            **{name: timezone.now() - timedelta(seconds=seconds) for name, seconds in fields.items()})

    return SimpleNamespace(central=central, reactions=reactions, start=start, row=row, age=age)
