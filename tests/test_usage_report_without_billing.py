"""The AI cost report of an app with or without django_core_micha.billing.

Runs in the default suite and, through tests/test_usage_report.py, with tests.settings_ai_policy_only.
"""

import json
from datetime import timedelta
from io import BytesIO

import pytest

from django_core_micha.ai_policy import cap_ledger
from django_core_micha.ai_policy.ai_guard import release, reserve, settle
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.ai_policy.tests.ai_config_support import PRICE, store_config
from django_core_micha.ai_policy.transport import EnrollmentTransport
from django_core_micha.ai_policy.usage_report import report_usage

pytestmark = pytest.mark.django_db

PRICES = {"m-std": PRICE, "stt": {"usd_per_audio_second": 0.001, "tokens_per_audio_second": 2}}
TEXT = {"model": "m-std", "max_input_tokens": 1000, "max_output_tokens": 1000}
TEXT_USED = {"input_tokens": 1000, "output_tokens": 1000}  # 12000 USD micros
AUDIO = {"model": "stt", "max_audio_seconds": 60}
AUDIO_USED = {"audio_seconds": 30}  # 30000 USD micros


class Opener:
    """BCO behind ``EnrollmentTransport``: records the requests; a queued exception answers instead of 200."""

    def __init__(self, *failures):
        self.failures = list(failures)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        failure = self.failures.pop(0) if self.failures else None
        if failure is not None:
            raise failure
        return BytesIO(b'{"accepted": true}')


def configure_bco(settings):
    settings.DCM_AI_POLICY_BASE_URL = "https://bco.test"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "cred"
    settings.DCM_AI_POLICY_APP_ID = "test-app"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"


def report(opener=None):
    opener = opener or Opener()
    report_usage(transport=EnrollmentTransport(opener=opener))
    return opener


def months():
    """``(previous, current)`` as first days."""
    current = cap_ledger.month_start()
    return (current - timedelta(days=1)).replace(day=1), current


def body(month, *rows):
    """The exact bytes of one report from ``(user, cost_usd, free_usd)`` rows."""
    accounts = [{"account_ref": str(user.pk), "cost_usd": cost, "free_usd": free}
                for user, cost, free in sorted(rows, key=lambda row: str(row[0].pk))]
    return json.dumps({"month": month.strftime("%Y-%m"), "accounts": accounts}, separators=(",", ":")).encode()


def call(user, reference, admit=TEXT, used=TEXT_USED, **kwargs):
    reserve(user, reference=reference, purpose="chat", **admit, **kwargs)
    settle(reference, **used)


def change(reference, **values):
    AIGuardReservation.objects.filter(reference=reference).update(**values)


def test_the_report_holds_the_finished_calls_of_two_months_and_nothing_else(settings, django_user_model):
    store_config(prices=PRICES)
    first = django_user_model.objects.create_user("first", email="first@example.test")
    second = django_user_model.objects.create_user("second")
    unfinished = django_user_model.objects.create_user("unfinished")
    call(first, "text")
    call(first, "audio", AUDIO, AUDIO_USED)
    call(second, "second")
    call(first, "before")
    change("before", month=months()[0])
    call(first, "too-old")
    change("too-old", month=(months()[0] - timedelta(days=1)).replace(day=1))
    call(first, "other-app")
    change("other-app", app="other-app")
    call(second, "gone-team")
    change("gone-team", mode="pool", pool_team_id=999_999)
    reserve(unfinished, reference="open", purpose="chat", **TEXT)
    reserve(unfinished, reference="released", purpose="chat", **TEXT)
    release("released", reason="nothing reached the provider")
    store_config(prices={"m-std": {**PRICE, "usd_per_million_input": 200}})  # calls keep their pinned price
    configure_bco(settings)

    requests = report().requests

    assert [request.data for request in requests] == [
        body(months()[0], (first, "0.012000", "0.012000")),
        body(months()[1], (first, "0.042000", "0.042000"), (second, "0.012000", "0.012000")),
    ]
    assert {(request.get_method(), request.full_url) for request in requests} == {
        ("PUT", "https://bco.test/api/app-config/ai-usage/")}
    assert requests[0].get_header("Authorization") == "Bearer cred"
    assert requests[0].get_header("Content-type") == "application/json"
