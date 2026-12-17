from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing.declarations import _receipt_times, send_acknowledgement
from django_core_micha.billing.models import CheckoutAttempt, Declaration, TokenEntry
from django_core_micha.billing.services import credit_purchase, debit_tokens, grant_tokens, reverse_debit, token_balance
from django_core_micha.billing.views import checkout_attempt

pytestmark = pytest.mark.django_db


def make_user(name):
    return get_user_model().objects.create_user(username=name, email=f"{name}@example.test", password="x")


def test_acknowledgement_mail_repeats_no_submitted_text():
    declaration = Declaration.objects.create(app="app", kind="cancellation", channel="public", name="NAMEMARKER7",
        email="receipt@example.test", contract_hint="HINTMARKER7", cancellation_type="extraordinary",
        requested_end_date=date(2031, 6, 30), reason="REASONMARKER7", message="MESSAGEMARKER7", status="received")
    mail.outbox.clear()
    assert send_acknowledgement(declaration.pk)
    message = mail.outbox[0]
    assert message.to == ["receipt@example.test"]
    for text in ("NAMEMARKER7", "HINTMARKER7", "REASONMARKER7", "MESSAGEMARKER7", "2031-06-30", "receipt@example.test"):
        assert text not in message.body
    utc, zurich = _receipt_times(declaration.received_at)
    for text in (declaration.reference, "Kündigung (ausserordentlich)", "cancellation (extraordinary)", f"{utc} / {zurich}"):
        assert text in message.body
    declaration.refresh_from_db()
    assert declaration.ack_email_status == "sent" and declaration.ack_attempts == 1


@pytest.mark.parametrize("kind,ctype,expected", [
    ("withdrawal", "", ("Widerruf.", "withdrawal.")),
    ("cancellation", "ordinary", ("Kündigung (ordentlich)", "cancellation (ordinary)")),
    ("MARKERKIND9", "MARKERTYPE9", ("Erklärung.", "declaration.")),
])
def test_acknowledgement_kind_and_type_come_from_a_fixed_mapping(kind, ctype, expected):
    declaration = Declaration.objects.create(app="app", kind=kind, channel="public", name="n", email="map@example.test",
        cancellation_type=ctype, status="received")
    mail.outbox.clear()
    assert send_acknowledgement(declaration.pk)
    body = mail.outbox[0].body
    for text in expected:
        assert text in body
    assert "MARKERKIND9" not in body and "MARKERTYPE9" not in body


def test_reverse_debit_restores_the_source_expiry_and_never_revives_expired_tokens():
    user = make_user("sec12-expiring")
    soon = timezone.now() + timedelta(days=3)
    grant = grant_tokens(user, 10, expires_at=soon, reference="exp-grant", purpose="test")
    debit_tokens(user, 10, purpose="test", reference="exp-debit")
    assert token_balance(user) == 0
    restored = reverse_debit(user, reference="exp-debit", reason="provider failed")
    assert restored.amount == 10 and restored.remaining == 10 and restored.expires_at == grant.expires_at
    assert token_balance(user) == 10
    count = TokenEntry.objects.count()
    again = reverse_debit(user, reference="exp-debit", reason="retry")
    assert again.pk == restored.pk and TokenEntry.objects.count() == count and token_balance(user) == 10

    late = make_user("sec12-expired")
    grant = grant_tokens(late, 6, expires_at=timezone.now() + timedelta(days=1), reference="late-grant", purpose="test")
    debit_tokens(late, 6, purpose="test", reference="late-debit")
    TokenEntry.objects.filter(pk=grant.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    row = reverse_debit(late, reference="late-debit", reason="too late")
    assert row.amount == 6 and row.remaining == 0 and token_balance(late) == 0


def test_reverse_debit_from_permanent_and_legacy_debits_restores_permanent_tokens():
    user = make_user("sec12-permanent")
    credit_purchase(user, 20, reference="bought")
    debit_tokens(user, 7, purpose="test", reference="perm-debit")
    row = reverse_debit(user, reference="perm-debit", reason="test")
    assert row.reference == "reversal:perm-debit" and row.amount == 7 and row.expires_at is None and token_balance(user) == 20

    legacy = make_user("sec12-legacy")
    account = grant_tokens(legacy, 5, reference="legacy-grant", purpose="test").account
    TokenEntry.objects.create(account=account, kind="debit", amount=-4, reference="legacy-debit")
    row = reverse_debit(legacy, reference="legacy-debit", reason="test")
    assert row.amount == 4 and row.remaining == 4 and row.expires_at is None


def test_reverse_debit_across_an_expiring_and_a_permanent_source_restores_each_with_its_expiry():
    user = make_user("sec12-spanning")
    soon = timezone.now() + timedelta(days=2)
    expiring = grant_tokens(user, 5, expires_at=soon, reference="span-grant", purpose="test")
    permanent = credit_purchase(user, 10, reference="span-bought")
    debit_tokens(user, 8, purpose="test", reference="span-debit")  # 5 from the expiring grant first, then 3
    assert token_balance(user) == 7
    reverse_debit(user, reference="span-debit", reason="test")
    parts = TokenEntry.objects.filter(kind="adjustment", reference__startswith="reversal-part:span-debit:")
    by_ref = {row.reference: row for row in parts}
    assert set(by_ref) == {f"reversal-part:span-debit:{expiring.pk}", f"reversal-part:span-debit:{permanent.pk}"}
    first, second = by_ref[f"reversal-part:span-debit:{expiring.pk}"], by_ref[f"reversal-part:span-debit:{permanent.pk}"]
    assert (first.amount, first.remaining, first.expires_at) == (5, 5, expiring.expires_at)
    assert (second.amount, second.remaining, second.expires_at) == (3, 3, None)
    assert token_balance(user) == 15
    reverse_debit(user, reference="span-debit", reason="again")
    assert TokenEntry.objects.filter(kind="adjustment").count() == 2 and token_balance(user) == 15


def test_reverse_debit_across_an_expired_and_a_valid_source_restores_only_the_valid_part():
    user = make_user("sec12-half-expired")
    gone = grant_tokens(user, 5, expires_at=timezone.now() + timedelta(days=1), reference="half-grant", purpose="test")
    kept = credit_purchase(user, 10, reference="half-bought")
    debit_tokens(user, 8, purpose="test", reference="half-debit")  # 5 from the expiring grant, then 3
    TokenEntry.objects.filter(pk=gone.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    before = token_balance(user)
    reverse_debit(user, reference="half-debit", reason="test")
    by_ref = {row.reference: row for row in TokenEntry.objects.filter(kind="adjustment")}
    assert (by_ref[f"reversal-part:half-debit:{gone.pk}"].amount, by_ref[f"reversal-part:half-debit:{gone.pk}"].remaining) == (5, 0)
    assert (by_ref[f"reversal-part:half-debit:{kept.pk}"].amount, by_ref[f"reversal-part:half-debit:{kept.pk}"].remaining) == (3, 3)
    assert token_balance(user) == before + 3


@pytest.fixture
def pull_setup(monkeypatch, settings):
    cache.clear()
    settings.DCM_BILLING_APP = "app"
    monkeypatch.setattr("django_core_micha.billing.config.central_payments_enabled", lambda: True)
    pull = Mock(return_value={})
    monkeypatch.setattr("django_core_micha.billing.central_sync.pull_and_apply", pull)
    yield pull
    cache.clear()


def get_attempt(user, attempt):
    request = RequestFactory().get("/")
    request.user = user
    return checkout_attempt(request, attempt.reference)


def make_attempt(user, reference, status="open"):
    return CheckoutAttempt.objects.create(reference=reference, user=user, app="app", plan_key="monthly", context="setup",
        idempotency_key=reference + "-key", stripe_price_id="price_1", status=status)


def test_pending_attempt_is_pulled_once_within_the_window_and_terminal_never(pull_setup, monkeypatch):
    user = make_user("sec12-pull")
    pending = make_attempt(user, "sec12-pending-0001")
    assert get_attempt(user, pending).status_code == 200 and get_attempt(user, pending).status_code == 200
    assert pull_setup.call_count == 1
    for status in ("paid", "failed", "expired"):
        assert get_attempt(user, make_attempt(user, f"sec12-{status}-0001", status)).status_code == 200
    assert pull_setup.call_count == 1

    def broken(*args, **kwargs):
        raise RuntimeError("cache down")
    monkeypatch.setattr(cache, "add", broken)  # whatever the configured backend is
    response = get_attempt(user, make_attempt(user, "sec12-cache-down-01"))
    assert response.status_code == 200 and pull_setup.call_count == 1


def test_pull_window_is_per_attempt_and_ten_seconds(pull_setup, monkeypatch):
    user = make_user("sec12-window")
    keys = []
    real_add = cache.add

    def spy(key, value, timeout=None, *args, **kwargs):
        keys.append((key, timeout))
        return real_add(key, value, timeout, *args, **kwargs)
    monkeypatch.setattr(cache, "add", spy)
    first, second = make_attempt(user, "sec12-window-0001"), make_attempt(user, "sec12-window-0002")
    for attempt in (first, second, first, second):
        assert get_attempt(user, attempt).status_code == 200
    assert pull_setup.call_count == 2  # one pull per attempt, not one for all
    assert len({key for key, _ in keys}) == 2 and {timeout for _, timeout in keys} == {10}
