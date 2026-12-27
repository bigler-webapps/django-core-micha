"""Two days of grace after a period's end for a renewing subscription, and only for it."""
import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing import operator, team_views, views
from django_core_micha.billing.effective import resolve_effective_billing
from django_core_micha.billing.models import BillingTeam, CentralPurchase, TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_state, debit_tokens, token_balance
from django_core_micha.billing.team_service import bind, source_balance
from django_core_micha.billing.tests.purchase_support import APP, TEAM_CATALOGUE, purchase, setup_central, travel
from django_core_micha.billing.tests.team_support import join, person, team_purchase

pytestmark = pytest.mark.django_db

KINDS = ["personal", "team"]


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    settings.SECURITY_DEFAULT_LEVEL = "basic"  # what the operator routes' guard reads
    settings.SECURITY_LEVELS = ("basic", "strong")
    settings.INVITE_MIN_ROLE_LEVEL = 2
    settings.AUTH_POLICY_WRITE_MIN_ROLE_LEVEL = 3
    settings.INVITE_ADMIN_ROLES = ()
    settings.ROLE_DEFINITIONS = {"user": {"level": 1}}
    settings.DEFAULT_ROLE_CODE = "user"
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


class Subscribed:
    """A paid subscription ending in an hour: who it serves, which account holds its tokens and how to restate it."""

    def __init__(self, central, kind):
        self.central, self.kind = central, kind
        self.end = timezone.now() + timedelta(hours=1)
        payer = person("payer")
        self.people = [payer]
        self.item = (team_purchase(payer, end=self.end) if kind == "team" else purchase(payer, end=self.end))
        central.purchases = [self.item]
        sync_purchases()
        if kind == "team":
            self.owner = BillingTeam.objects.get()
            member = person("member")
            join(self.owner, member)
            bind(self.owner, payer, "project-1")
            self.people.append(member)
        else:
            self.owner = payer
        self.source = "team" if kind == "team" else "subscription"
        self.tokens = 1000 if kind == "team" else 100

    def restate(self, **fields):
        self.item = dict(self.item, updated_at=timezone.now().isoformat(), **fields)
        self.central.purchases = [self.item]
        sync_purchases()


def _get(view, user):
    request = RequestFactory().get("/")
    request.user = user
    request.session = {"auth_level": "strong"}
    return json.loads(view(request).content)


def _operator_view(view):
    admin = (get_user_model().objects.filter(username="admin").first()
             or person("admin", is_staff=True, is_superuser=True))
    return _get(view, admin)


def _assert_access(subscribed, running):
    plan, features = (("team", {"voice"}) if subscribed.kind == "team" else ("personal", {"export"}))
    rows = {row["user_id"]: row for row in _operator_view(operator.accounts)["results"]}
    for user in subscribed.people:
        state = access_state(user)
        effective = resolve_effective_billing(app=APP, user=user)
        assert (state.status, state.source) == (("active", subscribed.source) if running else ("read_only", None))
        assert (effective.plan, set(effective.features)) == ((plan, features) if running else ("free", set()))
        assert rows[user.pk]["access"]["status"] == state.status
        assert rows[user.pk]["plan_key"] == (plan if running else None)
    by_source = _operator_view(operator.overview)["accounts"]["by_source"]
    assert by_source["team"] == (2 if running and subscribed.kind == "team" else 0)
    assert by_source["subscription"] == ({"personal": 1} if running and subscribed.kind == "personal" else {})


@pytest.mark.parametrize("kind", KINDS)
def test_a_renewing_subscription_keeps_everything_for_two_days_after_the_period_end(central, monkeypatch, kind):
    subscribed = Subscribed(central, kind)

    travel(monkeypatch, timedelta(hours=2))
    _assert_access(subscribed, running=True)
    assert token_balance(subscribed.owner) == subscribed.tokens
    for user in subscribed.people:
        assert access_state(user).ends_at == subscribed.end  # dates stay the period's real end
        assert [row["period_end"] for row in _get(views.me, user)["purchases"]] == (
            [subscribed.end.isoformat()] if user == subscribed.people[0] else [])
    if kind == "team":
        member = subscribed.people[1]
        assert source_balance(member, "project-1") == {"source": "team_pool", "balance": 1000}
        assert _get(team_views.overview, member)["team"]["period_end"] == subscribed.end.isoformat()

    travel(monkeypatch, timedelta(days=2))
    _assert_access(subscribed, running=False)
    assert token_balance(subscribed.owner) == 0
    if kind == "team":
        assert source_balance(subscribed.people[1], "project-1") == {"source": "own_tokens", "balance": 0}
    else:  # a lapsed personal subscription names its period's end, not the end of the grace
        assert access_state(subscribed.people[0]).ends_at == subscribed.end


@pytest.mark.parametrize("kind", KINDS)
def test_a_failed_renewal_keeps_the_two_days_of_grace_and_names_their_end(central, monkeypatch, kind):
    subscribed = Subscribed(central, kind)
    subscribed.restate(renewal_failed_at=timezone.now().isoformat())

    travel(monkeypatch, timedelta(hours=2))
    _assert_access(subscribed, running=True)
    assert token_balance(subscribed.owner) == subscribed.tokens
    row = _get(views.me, subscribed.people[0])["purchases"][0]
    assert (row["status"], row["access_until"]) == ("active", (subscribed.end + timedelta(days=2)).isoformat())

    travel(monkeypatch, timedelta(days=2))
    _assert_access(subscribed, running=False)
    assert token_balance(subscribed.owner) == 0


@pytest.mark.parametrize("status", ["cancel_scheduled", "ended", "refunded"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_subscription_that_does_not_renew_gets_no_grace(central, monkeypatch, kind, status):
    subscribed = Subscribed(central, kind)
    subscribed.restate(status=status)
    _assert_access(subscribed, running=status == "cancel_scheduled")  # the others end at once

    travel(monkeypatch, timedelta(hours=2))
    _assert_access(subscribed, running=False)
    assert token_balance(subscribed.owner) == 0


def test_a_cancellation_that_is_taken_back_restores_the_grace_of_the_tokens(central):
    subscribed = Subscribed(central, "personal")
    for status, grace in (("cancel_scheduled", 0), ("active", 2)):
        subscribed.restate(status=status)
        assert TokenEntry.objects.get(kind="grant").expires_at == subscribed.end + timedelta(days=grace)


@pytest.mark.parametrize("kind", KINDS)
def test_a_sync_moves_the_expiry_of_a_grant_made_without_the_grace(central, kind):
    subscribed = Subscribed(central, kind)
    TokenEntry.objects.filter(kind="grant").update(expires_at=subscribed.end)

    sync_purchases()  # the purchase itself is unchanged
    assert TokenEntry.objects.get(kind="grant").expires_at == subscribed.end + timedelta(days=2)

    written = CentralPurchase.objects.get().updated_at
    sync_purchases()
    assert CentralPurchase.objects.get().updated_at == written  # aligned: nothing is written again


@pytest.mark.parametrize("kind", KINDS)
def test_the_new_period_is_granted_next_to_the_leftover_tokens_which_are_spent_first(central, monkeypatch, kind):
    subscribed = Subscribed(central, kind)
    debit_tokens(subscribed.owner, 40, purpose="use", reference="d-1")

    travel(monkeypatch, timedelta(hours=2))
    subscribed.restate(period_start=subscribed.end.isoformat(),
                       period_end=(subscribed.end + timedelta(days=30)).isoformat())
    assert token_balance(subscribed.owner) == 2 * subscribed.tokens - 40
    debit_tokens(subscribed.owner, subscribed.tokens - 30, purpose="use", reference="d-2")
    left = TokenEntry.objects.filter(kind="grant").order_by("expires_at").values_list("remaining", flat=True)
    assert list(left) == [0, subscribed.tokens - 10]
