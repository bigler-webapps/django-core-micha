import pytest
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.utils import timezone
from django_core_micha.billing.services import access_state, debit_tokens, grant_tokens, token_balance
from django_core_micha.billing.services import InsufficientTokens
from django_core_micha.billing.tests.purchase_support import APP, stored_purchase

pytestmark=pytest.mark.django_db

def _user(email): return get_user_model().objects.create_user(username=email,email=email)

def test_subscription_status_mapping_ended_access_stays_read_only(settings):
    settings.DCM_BILLING_APP=APP
    settings.DCM_AI_PAID=True
    now=timezone.now()
    def state(status,end):
        u=_user(f"{status}@example.com")
        stored_purchase(u,f"purchase-{status}",status=status,end=end)
        return access_state(u)
    for status in ("active","cancel_scheduled"):
        assert state(status,now+timedelta(days=1)).status=="active"
    for status in ("ended","refunded"):
        ended=state(status,now-timedelta(days=100))
        assert ended.status=="read_only" and ended.ends_at is not None
    assert state("pending",now+timedelta(days=1)).status=="read_only"

def test_debit_interleaving_never_spends_past_balance():
    u=_user("race@example.com"); grant_tokens(u,10,reference="interleave",purpose="test")
    debit_tokens(u,7,purpose="first",reference="first")
    with pytest.raises(InsufficientTokens): debit_tokens(u,7,purpose="second",reference="second")
    assert token_balance(u)==3
