import hashlib
import json

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory, override_settings

from django_core_micha.billing.models import AICostRecord, TokenEntry
from django_core_micha.billing.services import debit_tokens, grant_tokens, record_ai_call
from django_core_micha.billing.views import cost_report

pytestmark = pytest.mark.django_db


def _user(email):
    return get_user_model().objects.create_user(username=email, email=email)


def test_cost_report_and_debits_are_scoped_to_the_configured_app():
    user = _user("scope@example.com")
    grant_tokens(user, 100, reference="g", purpose="test")
    with override_settings(DCM_BILLING_APP="maana"):
        record_ai_call(user=user, provider="openai_api", model="gpt-4o-mini", input_tokens=10, output_tokens=5, purpose="chat", reference="a")
        debit_tokens(user, 7, purpose="chat", reference="debit-maana")
    with override_settings(DCM_BILLING_APP="cinevia"):
        record_ai_call(user=user, provider="openai_api", model="gpt-4o-mini", input_tokens=1000, output_tokens=1000, purpose="chat", reference="b")
        debit_tokens(user, 30, purpose="chat", reference="debit-cinevia")
    token = "report-secret"
    with override_settings(DCM_BILLING_APP="maana", DCM_BILLING_REPORT_TOKEN_SHA256=[hashlib.sha256(token.encode()).hexdigest()]):
        request = RequestFactory().get("/cost-report/", HTTP_AUTHORIZATION=f"Bearer {token}")
        data = json.loads(cost_report(request).content)
    assert data["app"] == "maana" and data["calls"] == 1 and data["input_tokens"] == 10 and data["tokens_debited"] == 7


def test_ai_cost_record_keeps_provider_model_usage_cost_and_reference():
    user = _user("record@example.com")
    with override_settings(DCM_BILLING_APP="maana"):
        row = record_ai_call(user=user, provider="openai_api", model="gpt-4o-mini", input_tokens=2000, output_tokens=1000,
                             cache_tokens=300, purpose="chat", reference="turn-1")
    # gpt-4o-mini (legacy table): $0.15 / $0.60 per million -> 2000 * 0.15 + 1000 * 0.60 = 900 micro-USD, plus 300 cache tokens at the input rate = 45
    assert (row.app, row.provider, row.model, row.input_tokens, row.output_tokens, row.cache_tokens, row.purpose, row.reference) == \
        ("maana", "openai_api", "gpt-4o-mini", 2000, 1000, 300, "chat", "turn-1")
    assert row.cost_usd_micros == 945


def test_a_reused_debit_reference_with_another_amount_is_refused():
    user = _user("reuse@example.com")
    grant_tokens(user, 100, reference="g", purpose="test")
    debit_tokens(user, 10, purpose="chat", reference="same")
    assert debit_tokens(user, 10, purpose="chat", reference="same").amount == -10  # an exact retry is idempotent
    with pytest.raises(ValueError):
        debit_tokens(user, 50, purpose="chat", reference="same")
    assert TokenEntry.objects.filter(kind="debit").count() == 1


def test_a_purchase_needs_a_reference_and_an_invalid_month_is_a_controlled_400():
    from django_core_micha.billing.services import credit_purchase
    user = _user("purchase@example.com")
    with pytest.raises(ValueError):
        credit_purchase(user, 10, reference="")
    with override_settings(DCM_BILLING_APP="maana", DCM_BILLING_REPORT_TOKEN_SHA256=[hashlib.sha256(b"t").hexdigest()]):
        for month in ("2026-13", "2026-00", "abcd-ef"):
            request = RequestFactory().get("/cost-report/", {"month": month}, HTTP_AUTHORIZATION="Bearer t")
            assert cost_report(request).status_code == 400


def test_cost_record_failure_does_not_poison_the_callers_transaction(monkeypatch):
    from django.db import transaction
    user = _user("savepoint@example.com")
    def broken(*args, **kwargs):
        raise RuntimeError("insert failed")
    monkeypatch.setattr(AICostRecord.objects, "create", broken)
    with transaction.atomic():
        assert record_ai_call(user=user, provider="openai_api", model="gpt-4o-mini", input_tokens=1, output_tokens=1, purpose="chat") is None
        TokenEntry.objects.count()  # the surrounding transaction is still usable


def test_a_debit_needs_a_reference():
    user = _user("noref@example.com")
    grant_tokens(user, 100, reference="g", purpose="test")
    with pytest.raises(ValueError):
        debit_tokens(user, 5, purpose="chat", reference="")


@pytest.mark.parametrize("view_name,path", [("checkout", "/checkout/"), ("trial", "/trial/")])
def test_session_authenticated_billing_mutations_enforce_csrf(view_name, path):
    from django_core_micha.billing import views
    user = _user(f"csrf-{view_name}@example.com")
    request = RequestFactory().post(path, data="{}", content_type="application/json")
    request.user = user
    request._dont_enforce_csrf_checks = False  # a real browser request without a CSRF token
    assert getattr(views, view_name)(request).status_code == 403
