"""Billing in a person's own account deletion: what stops it, what is said, what is asked fresh at the payment
service, what goes and what stays."""
import logging
from datetime import timedelta
from types import SimpleNamespace

import pytest
from allauth.account.models import EmailAddress
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone

from django_core_micha.ai_policy import ai_guard
from django_core_micha.ai_policy.ai_guard import settle
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import dictation, turns
from django_core_micha.auth import account_deletion as deletion
from django_core_micha.auth import account_deletion_confirmation as confirmation
from django_core_micha.auth import account_deletion_mail_code as mail_code
from django_core_micha.auth.account_deletion import AccountDeletionPolicy, Description
from django_core_micha.auth.account_deletion_views import AccountDeletionActionsMixin
from django_core_micha.assistant.drivers.base import DriverError, ModelCall
from django_core_micha.extraction import service as extraction
from django_core_micha.billing import central_payments, purchase_actions, purchase_sync
from django_core_micha.billing.models import (AICostRecord, BillingTeam, BillingTeamInvitation, BillingTeamMember,
                                              CentralPurchase, CheckoutAttempt, TeamAccessEnd, TokenAccount,
                                              TokenEntry, TrialActivation)
from django_core_micha.billing.services import credit_purchase, grant_tokens, token_balance
from django_core_micha.billing.tests.purchase_support import (APP, PACKAGE, TEAM_CATALOGUE, make_user, purchase,
                                                              setup_central, stored_purchase, stored_team)
from django_core_micha.billing.tests.team_support import verify

pytestmark = pytest.mark.django_db
User = get_user_model()
POLICY = "django_core_micha.billing.tests.test_account_deletion.Policy"
PAGE = "/subscription"
LIST = ("GET", "/v1/purchases/")


class Policy(AccountDeletionPolicy):
    def open_matters(self, *, user, language):
        return []

    def describe(self, *, user, language):
        return Description()

    def is_impersonating(self, *, request):
        return False


@pytest.fixture(autouse=True)
def central(monkeypatch, settings, tmp_path):
    fake = setup_central(monkeypatch, settings, tmp_path, TEAM_CATALOGUE)
    settings.ACCOUNT_DELETION_ENABLED = True
    settings.ACCOUNT_DELETION_POLICY = POLICY
    settings.ACCOUNT_DELETION_SUBSCRIPTION_PATH = PAGE
    return fake


def codes(user, language="en"):
    return [matter.code for matter in deletion.open_matters(deletion.get_policy(), user, language)]


def gone(user):
    return not User.objects.filter(pk=user.pk).exists()


def attempt(user, *, product=PACKAGE["id"], age=timedelta(hours=1), status="open"):
    row = CheckoutAttempt.objects.create(reference=f"ref-{CheckoutAttempt.objects.count()}", user=user, app=APP,
        plan_key=product, context="app", idempotency_key="chf:x", status=status, stripe_price_id="")
    CheckoutAttempt.objects.filter(pk=row.pk).update(created_at=timezone.now() - age)
    return CheckoutAttempt.objects.get(pk=row.pk)


def cancelled_team(payer, *members):
    team = stored_team(payer, *members)
    CentralPurchase.objects.filter(pk=team.purchase_id).update(status="cancel_scheduled")
    return team


# --- what stops the deletion -------------------------------------------------------------------------------------

@pytest.mark.parametrize("paid_ai", [True, False])  # a free app that still holds a running subscription refuses too
@pytest.mark.parametrize("kind", ["personal_monthly", "team_monthly", "unpaid_renewal"])
def test_a_subscription_that_is_not_cancelled_stops_it(settings, kind, paid_ai):
    settings.DCM_AI_PAID = paid_ai
    user = make_user()
    if kind == "team_monthly":
        stored_team(user)
    else:  # an unpaid renewal: still "active", the period over
        stored_purchase(user, end=timezone.now() - timedelta(hours=5) if kind == "unpaid_renewal" else None)
    matters = deletion.open_matters(deletion.get_policy(), user, "en")
    assert [(m.code, m.path) for m in matters] == [("active_subscription", PAGE)]
    with pytest.raises(deletion.OpenMattersError):
        deletion.delete_account(user)
    assert not gone(user)


def test_a_payment_that_is_not_finished_stops_it():
    pending, checkout, paid_later, lapsed = (make_user(name) for name in ("a", "b", "c", "d"))
    stored_purchase(pending, purchase_id="p-pending", kind="token_package", product_id=PACKAGE["id"], status="pending")
    attempt(checkout)
    attempt(paid_later)
    stored_purchase(paid_later, purchase_id="p-paid", kind="token_package", product_id=PACKAGE["id"],
                    status="ended")  # paid, then over
    attempt(lapsed, age=timedelta(days=2))
    assert codes(pending) == ["unfinished_payment"] and codes(checkout) == ["unfinished_payment"]
    assert codes(paid_later) == [] and codes(lapsed) == []
    with pytest.raises(deletion.OpenMattersError):
        deletion.delete_account(checkout)


def test_what_is_over_or_only_runs_out_does_not_stop_it(central):
    user, seat = make_user("a"), make_user("b")
    stored_purchase(user, "c-1", status="cancel_scheduled")
    stored_purchase(user, "e-1", kind="token_package", product_id=PACKAGE["id"], status="ended")
    stored_purchase(user, "r-1", kind="token_package", product_id=PACKAGE["id"], status="refunded")
    credit_purchase(user, 40, reference="purchase:x")
    TrialActivation.objects.create(user=user, app=APP, product_id="trial", ends_at=timezone.now() + timedelta(days=3), tokens=50)
    stored_team(make_user("payer"), seat)
    assert codes(user) == [] and codes(seat) == []
    deletion.delete_account(user)
    deletion.delete_account(seat)
    assert gone(user) and gone(seat)


def test_a_cancelled_failed_renewal_no_longer_stops_it(central):
    user = make_user()
    item = purchase(user, renewal_failed_at="2026-12-01T10:00:00+00:00")
    central.purchases = [item]
    purchase_sync.sync_purchases()
    assert codes(user) == ["active_subscription"]
    central.replies[("POST", "/v1/purchases/p-1/cancel")] = (
        200, dict(item, status="ended", updated_at=(timezone.now() + timedelta(seconds=5)).isoformat()))
    purchase_actions.cancel(user, "p-1")
    assert codes(user) == []


# --- what is said ---------------------------------------------------------------------------------------------------

def test_nothing_is_said_where_it_does_not_apply():
    user = make_user()
    for language in ("de", "en", "fr"):
        assert deletion.describe(deletion.get_policy(), user, language) == Description()


def test_the_lines_are_in_three_languages_and_only_for_the_person():
    payer, member = make_user("payer"), make_user("member")
    team = cancelled_team(payer, member)
    credit_purchase(payer, 40, reference="purchase:x")
    day = timezone.localtime(team.purchase.period_end).date()
    expected = {"de": (day.strftime("%d.%m.%Y"), "Rückzahlung"), "en": (day.isoformat(), "money back"),
                "fr": (day.strftime("%d/%m/%Y"), "remboursement")}
    for language, (date, refund) in expected.items():
        description = deletion.describe(deletion.get_policy(), payer, language)
        assert len(description.deleted) == 3 and len(description.kept) == 1
        assert date in description.deleted[0] and refund in description.deleted[0]
        assert "40" in description.deleted[2] and refund in description.deleted[2]
    own = deletion.describe(deletion.get_policy(), member, "en")
    assert own.deleted == ("The own seat in the subscription of somebody else ends.",) and own.kept == ()
    stored_purchase(member, "s-1")
    assert {m.title for m in deletion.open_matters(deletion.get_policy(), member, "fr")} == {"Résilier l'abonnement"}
    assert {m.title for m in deletion.open_matters(deletion.get_policy(), member, "de")} == {"Abonnement beenden"}


def test_the_seats_of_a_subscription_with_seats_are_named_only_with_seats():
    payer = make_user("payer")
    cancelled_team(payer)
    assert "lose it at once" not in " ".join(deletion.describe(deletion.get_policy(), payer, "en").deleted)
    BillingTeamMember.objects.create(team=BillingTeam.objects.get(payer=payer), user=make_user("member"))
    assert "lose it at once" in " ".join(deletion.describe(deletion.get_policy(), payer, "en").deleted)


# --- the payment state, asked fresh ---------------------------------------------------------------------------

def test_a_stored_state_that_is_old_does_not_decide_in_either_direction(central):
    over, resumed = make_user("over"), make_user("resumed")
    stored_purchase(over, "p-over")  # stored running, the service says it is over
    stored_purchase(resumed, "p-resumed", status="cancel_scheduled")  # stored cancelled, resumed elsewhere
    central.purchases = [purchase(over, "p-over", status="ended"), purchase(resumed, "p-resumed", status="active")]
    assert codes(over) == ["active_subscription"] and codes(resumed) == []

    deletion.refresh_billing_state(over)
    deletion.refresh_billing_state(resumed)
    assert codes(over) == [] and codes(resumed) == ["active_subscription"]
    cache.clear()
    with pytest.raises(deletion.OpenMattersError):
        deletion.delete_account(resumed)
    deletion.delete_account(over, state_fresh=True)
    assert gone(over) and not gone(resumed)


@pytest.mark.parametrize("failure", ["down", "refused"])
def test_a_service_that_does_not_answer_deletes_nothing(central, failure):
    user = make_user()
    stored_purchase(user, status="ended")
    if failure == "down":
        central.down = True
    else:
        central.replies[LIST] = (403, {"code": "forbidden"})
    with pytest.raises(deletion.CheckFailedError) as caught:
        deletion.delete_account(user)
    assert caught.value.status == 503 and caught.value.code == "Auth.ACCOUNT_DELETION_CHECK_FAILED"
    assert not gone(user) and CentralPurchase.objects.filter(user=user).exists()


def test_a_person_who_never_bought_makes_no_call(central):
    user = make_user()
    grant_tokens(user, 5, reference="g", purpose="t")
    deletion.delete_account(user)
    assert gone(user) and central.calls == []


def test_the_locked_step_makes_no_call_and_sees_a_purchase_that_appeared_meanwhile(central):
    user = make_user()
    stored_purchase(user, "p-new")  # arrived after the check and before the deleting step
    with pytest.raises(deletion.OpenMattersError):
        deletion.delete_account(user, state_fresh=True)
    assert central.calls == [] and not gone(user)


def test_a_purchase_state_for_a_deleted_account_is_ignored(central, monkeypatch):
    user = make_user()
    item = purchase(user, "late")
    central.purchases = [item]
    stale = User.objects.get(pk=user.pk)
    deletion.delete_account(user)
    with pytest.raises(purchase_sync.AccountGone):
        purchase_sync.apply_purchase(stale, APP, purchase_sync.parse_purchase(item))
    # looked up before the deletion, applied after it: counted as ignored, no failure, no row
    monkeypatch.setattr(purchase_sync, "_users_for", lambda refs: {str(user.pk): stale})
    not_applied = set()
    counts = purchase_sync.sync_purchases(not_applied=not_applied)
    assert (counts["ignored"], counts["failed"], not_applied) == (1, 0, set())
    assert not CentralPurchase.objects.exists() and not TokenAccount.objects.exists()


def test_a_running_call_settled_after_the_deletion_fails_quietly_and_charges_nobody():
    user, other = make_user("a"), make_user("b")
    grant_tokens(other, 10, reference="g", purpose="t")
    AIGuardReservation.objects.create(user=user, reference="running", month=timezone.localdate().replace(day=1),
        mode="tokens", model="cost", reserved_tokens=1,
        price={"usd_per_million_input": "10000", "usd_per_million_output": "0",
               "tokens_per_million_input": "1000000", "tokens_per_million_output": "0"})
    deletion.delete_account(user)
    with pytest.raises(ValueError, match="unknown_reservation"):
        settle("running", input_tokens=1)
    assert gone(user) and not AICostRecord.objects.exists() and token_balance(other) == 10
    assert not TokenAccount.objects.exclude(user=other).exists()


def test_a_model_call_settled_released_or_aborted_after_the_deletion_raises_nothing():
    user = make_user("a")
    deletion.delete_account(user)
    assert gone(user)
    for sent in (False, True):
        call = ModelCall(user, "cost", f"running-{sent}", 1, 1)
        call.sent = sent
        async_to_sync(call.abort)(RuntimeError("interrupted"))
        assert call.done
    settled = ModelCall(user, "cost", "running-settle", 1, 1)
    async_to_sync(settled.settle)({"input_tokens": 1})
    released = ModelCall(user, "cost", "running-release", 1, 1)
    async_to_sync(released.release)("not_sent")
    assert settled.done and released.done and not AICostRecord.objects.exists()


def test_a_missing_reservation_of_an_existing_account_still_fails():
    user = make_user("a")
    with pytest.raises(DriverError):
        async_to_sync(ModelCall(user, "cost", "absent", 1, 1).settle)({"input_tokens": 1})


# --- a resume and the repeated state read ------------------------------------------------------------------------

def test_a_resume_in_flight_stops_the_deletion_and_nothing_is_deleted(central, monkeypatch):
    user = make_user()
    stored_purchase(user, "p-1", status="cancel_scheduled")
    outcome = []

    def transport(method, path, body, headers, timeout):
        if path.endswith("/resume"):  # another device resumes while the deletion has read the state as fresh
            with pytest.raises(deletion.CheckFailedError) as caught:
                deletion.delete_account(user, state_fresh=True)
            outcome.append(caught.value.status)
            return 200, purchase(user, "p-1", status="active")
        return central(method, path, body, headers, timeout)

    monkeypatch.setattr(central_payments, "_transport", transport)
    row = purchase_actions.resume(user, "p-1")
    assert outcome == [503] and row.status == "active" and row.resume_requested_at is not None
    assert not gone(user)
    with pytest.raises(deletion.OpenMattersError):  # the resumed subscription itself stops it
        deletion.delete_account(user, state_fresh=True)


def test_an_old_resume_mark_does_not_stop_the_deletion():
    user = make_user()
    stored_purchase(user, "p-1", status="cancel_scheduled")
    CentralPurchase.objects.update(resume_requested_at=timezone.now() - timedelta(seconds=90))
    deletion.delete_account(user, state_fresh=True)
    assert gone(user)


def test_a_resume_for_a_deleted_account_makes_no_service_call(central):
    user = make_user()
    stored_purchase(user, "p-1", status="cancel_scheduled")
    stale = User.objects.get(pk=user.pk)
    deletion.delete_account(user, state_fresh=True)
    with pytest.raises(purchase_actions.PurchaseActionError) as caught:
        purchase_actions.resume(stale, "p-1")
    assert (caught.value.code, caught.value.status) == ("purchase_not_found", 404) and central.calls == []


def test_a_corrected_entry_within_ten_seconds_reuses_the_successful_read(central):
    user = make_user()
    stored_purchase(user, status="ended")
    deletion.refresh_billing_state(user)  # the first request: a wrong password follows
    deletion.refresh_billing_state(user)  # the corrected request
    deletion.delete_account(user)
    assert gone(user) and central.paths.count(("GET", "/v1/purchases/")) == 1


def test_a_failed_state_read_still_refuses_inside_ten_seconds(central):
    user = make_user()
    stored_purchase(user, status="ended")
    central.down = True
    with pytest.raises(deletion.CheckFailedError):
        deletion.refresh_billing_state(user)
    central.down = False
    with pytest.raises(deletion.CheckFailedError):
        deletion.refresh_billing_state(user)
    assert central.paths.count(("GET", "/v1/purchases/")) == 1 and not gone(user)


# --- what goes, what stays ------------------------------------------------------------------------------------------

def cost(user, reference, **fields):
    return AICostRecord.objects.create(user=user, provider="p", model="m", purpose="chat", app=APP,
        reference=reference, operation_reference=reference, cost_usd_micros=7, input_tokens=3, **fields)


def test_the_account_goes_with_its_billing_rows_and_the_costs_stay_without_a_way_back():
    user, host, other = make_user("a"), make_user("host"), make_user("other")
    verify(user)
    credit_purchase(user, 40, reference="purchase:x")
    stored_purchase(user, "c-1", status="cancel_scheduled")
    attempt(user, age=timedelta(days=3))
    TrialActivation.objects.create(user=user, app=APP, product_id="trial", ends_at=timezone.now(), tokens=5)
    team = stored_team(host, user)
    invitation = BillingTeamInvitation.objects.create(team=team, email=user.email, status="accepted")
    kept_invitation = BillingTeamInvitation.objects.create(team=team, email="else@example.test")
    mine, theirs = cost(user, "turn-1"), cost(other, "turn-2")
    AICostRecord.objects.create(user=user, provider="p", model="m", purpose="free", app=APP)  # no reference at all

    deletion.delete_account(user)

    assert gone(user)
    for model in (TokenAccount, TokenEntry, CentralPurchase, CheckoutAttempt, TrialActivation, BillingTeamMember):
        assert not model.objects.filter(**({"user": user} if model not in (TokenEntry,) else {"account__user": user})).exists()
    assert not BillingTeamInvitation.objects.filter(pk=invitation.pk).exists()
    assert BillingTeamInvitation.objects.filter(pk=kept_invitation.pk).exists() and BillingTeam.objects.filter(pk=team.pk).exists()
    rows = AICostRecord.objects.filter(purpose="chat", user__isnull=True)
    assert rows.count() == 1
    row = rows.get()
    assert (row.cost_usd_micros, row.input_tokens, row.pk) == (7, 3, mine.pk)
    assert "turn-1" not in (row.reference, row.operation_reference) and row.reference == row.operation_reference
    assert AICostRecord.objects.get(pk=theirs.pk).reference == "turn-2" and AICostRecord.objects.get(pk=theirs.pk).user == other
    assert AICostRecord.objects.filter(purpose="free", user__isnull=True, reference="", operation_reference=None).exists()
    assert EmailAddress.objects.filter(user=user).count() == 0


def test_members_and_payers_are_not_touched_by_each_others_deletion():
    payer, first, second = make_user("payer"), make_user("first"), make_user("second")
    team = cancelled_team(payer, first, second)
    grant_tokens(team, 30, reference="pool", purpose="t")
    grant_tokens(first, 4, reference="own", purpose="t")
    cost(first, "turn-first")
    cost(second, "turn-second")

    deletion.delete_account(first)
    assert BillingTeam.objects.get(pk=team.pk).dissolved_at is None and token_balance(team) == 30
    assert list(BillingTeamMember.objects.values_list("user_id", flat=True)) == [second.pk]
    assert AICostRecord.objects.get(user=second).reference == "turn-second"

    grant_tokens(second, 6, reference="own", purpose="t")
    cache.clear()
    deletion.delete_account(payer)
    assert not BillingTeam.objects.exists() and not BillingTeamMember.objects.exists()
    assert token_balance(second) == 6
    assert TeamAccessEnd.objects.filter(user=second, app=APP).exists()  # the seat ended, as a payer's end does
    assert AICostRecord.objects.filter(user=second).count() == 1


# --- the start check --------------------------------------------------------------------------------------------------

def ids():
    return [error.id for error in deletion.configuration_check(None)]


def test_the_start_check_asks_a_paid_app_for_its_subscription_page(settings):
    assert ids() == []  # billing alone no longer refuses
    settings.ACCOUNT_DELETION_SUBSCRIPTION_PATH = None
    assert ids() == ["dcm_auth.E005"]
    for bad in ("subscription", "//elsewhere.test", "/a\tb", 5):
        settings.ACCOUNT_DELETION_SUBSCRIPTION_PATH = bad
        assert ids() == ["dcm_auth.E005"], bad
    settings.DCM_AI_PAID = "yes"  # not a bool counts as paid
    settings.ACCOUNT_DELETION_SUBSCRIPTION_PATH = None
    assert ids() == ["dcm_auth.E005"]


def test_a_free_app_needs_no_page_and_its_matters_lead_to_the_start_page(settings):
    settings.DCM_AI_PAID = False
    settings.ACCOUNT_DELETION_SUBSCRIPTION_PATH = None
    assert ids() == []
    user = make_user()
    stored_purchase(user)
    assert [m.path for m in deletion.open_matters(deletion.get_policy(), user, "en")] == ["/"]


# --- an invitation goes only with a verified address -------------------------------------------------------------

def test_an_unverified_address_leaves_the_invitation_of_that_address_in_place():
    user, host = make_user("a"), make_user("host")
    verify(user)
    verify(user, "typed@example.test", verified=False)  # typed into the account, never proved
    team = stored_team(host, user)
    verified = BillingTeamInvitation.objects.create(team=team, email=user.email)
    unverified = BillingTeamInvitation.objects.create(team=team, email="typed@example.test")
    primary = BillingTeamInvitation.objects.create(team=team, email="primary@example.test")
    user.email = "primary@example.test"  # the account's own field, never proved either
    user.save(update_fields=["email"])
    deletion.delete_account(user)
    assert gone(user)
    assert not BillingTeamInvitation.objects.filter(pk=verified.pk).exists()
    assert BillingTeamInvitation.objects.filter(pk__in=[unverified.pk, primary.pk]).count() == 2


# --- through the route of the account deletion ----------------------------------------------------------------------

class Session:
    flushed = False

    def get(self, key, default=None):
        return default

    def flush(self):
        self.flushed = True


@pytest.fixture
def asked(monkeypatch):
    """What the route looked at after the payment state: a wrong password is refused, the code is accepted."""
    looked = []

    def verify_password(request, user, password):
        looked.append("password")
        if password != "right":
            raise confirmation.ConfirmationRefused(400, "Auth.ACCOUNT_DELETION_PASSWORD_INVALID")

    monkeypatch.setattr(confirmation, "verify", verify_password)
    monkeypatch.setattr(mail_code, "check", lambda request, user, code: looked.append("code"))
    monkeypatch.setattr(confirmation, "confirmation_options", lambda user: {})
    monkeypatch.setattr(deletion, "session_refusal", lambda request, policy: None)
    return looked


def route(user, method="POST", **data):
    request = SimpleNamespace(user=user, method=method, data=data, session=Session())
    return AccountDeletionActionsMixin().account_deletion(request), request.session


def test_the_route_reads_the_payment_state_before_the_open_matters(central, asked):
    user = make_user()
    stored_purchase(user, "p-1", status="cancel_scheduled")  # stored cancelled, resumed elsewhere
    central.purchases = [purchase(user, "p-1", status="active")]
    response, session = route(user, password="right", code="1")
    assert response.status_code == 409 and response.data["code"] == "Auth.ACCOUNT_DELETION_OPEN_MATTERS"
    assert [m["code"] for m in response.data["open_matters"]] == ["active_subscription"]
    assert asked == [] and not gone(user) and not session.flushed


def test_the_route_refuses_before_the_password_when_the_service_is_down(central, asked):
    user = make_user()
    stored_purchase(user, "p-1", status="ended")
    central.down = True
    response, session = route(user, password="wrong", code="1")
    assert (response.status_code, response.data) == (503, {"code": "Auth.ACCOUNT_DELETION_CHECK_FAILED"})
    assert asked == [] and not gone(user) and CentralPurchase.objects.filter(user=user).exists()
    assert not session.flushed


def test_the_route_deletes_after_the_state_the_password_and_the_code(central, asked):
    user = make_user()
    stored_purchase(user, "p-1", status="ended")
    central.purchases = [purchase(user, "p-1", status="ended")]
    response, session = route(user, password="right", code="1")
    assert (response.status_code, response.data) == (200, {"code": "Auth.ACCOUNT_DELETED"})
    assert gone(user) and session.flushed and asked == ["password", "code"]
    assert central.paths.count(("GET", "/v1/purchases/")) == 1


def test_the_page_answers_normally_while_a_resume_mark_is_fresh(central, asked):
    user = make_user()
    stored_purchase(user, "p-1", status="cancel_scheduled")
    CentralPurchase.objects.update(resume_requested_at=timezone.now())
    response, _ = route(user, method="GET")
    assert response.status_code == 200 and response.data["offered"] is True and response.data["can_delete"] is True
    assert central.calls == [] and not gone(user)


# --- a state that cannot be applied, a checkout only, a cache that fails ------------------------------------------------

def test_a_service_answer_that_cannot_be_applied_for_this_person_deletes_nothing(central):
    user, other = make_user("a"), make_user("b")
    stored_purchase(user, "p-1", status="ended")
    central.purchases = [{"id": "p-broken", "account_ref": str(user.pk)}, purchase(other, "p-other")]
    with pytest.raises(deletion.CheckFailedError):
        deletion.delete_account(user)
    assert not gone(user)
    cache.clear()
    central.purchases = [{"id": "p-broken", "account_ref": str(other.pk)}]  # not this person's: no reason to refuse
    deletion.delete_account(user)
    assert gone(user)


def test_a_person_with_only_a_checkout_attempt_makes_the_service_call(central):
    user = make_user()
    attempt(user, age=timedelta(days=3))
    assert not CentralPurchase.objects.filter(user=user).exists()
    deletion.delete_account(user)
    assert gone(user) and central.paths.count(("GET", "/v1/purchases/")) == 1


def break_cache(monkeypatch, *names):
    real = cache

    class Broken:
        def __getattr__(self, name):
            if name not in names:
                return getattr(real, name)

            def fail(*args, **kwargs):
                raise ConnectionError("cache is down")
            return fail

    purchase_sync._OUTAGE_SLOTS.clear()
    monkeypatch.setattr("django.core.cache.cache", Broken())


def test_a_cache_that_fails_on_read_never_counts_as_fresh(central, monkeypatch):
    user = make_user()
    stored_purchase(user, status="ended")
    deletion.refresh_billing_state(user)  # remembered as fresh
    break_cache(monkeypatch, "get")
    deletion.refresh_billing_state(user)  # not served from the cache: asked again
    assert central.paths.count(("GET", "/v1/purchases/")) == 2


def test_a_cache_that_fails_on_write_never_counts_as_fresh(central, monkeypatch):
    user = make_user()
    stored_purchase(user, status="ended")
    break_cache(monkeypatch, "set")
    deletion.refresh_billing_state(user)  # read, but nothing can be remembered
    with pytest.raises(deletion.CheckFailedError):  # the repeat is not served as fresh and the slot is taken
        deletion.refresh_billing_state(user)
    assert central.paths.count(("GET", "/v1/purchases/")) == 1


# --- the account is deleted while the payment service answers ----------------------------------------------------------

@pytest.mark.parametrize("operation, stored, answered", [("resume", "cancel_scheduled", "active"),
                                                         ("cancel", "active", "cancel_scheduled")])
def test_an_account_deleted_during_the_service_call_gets_no_row_back(central, monkeypatch, operation, stored, answered):
    user = make_user()
    stored_purchase(user, "p-1", status=stored)

    def transport(method, path, body, headers, timeout):
        if path.endswith(f"/{operation}"):
            User.objects.filter(pk=user.pk).delete()  # while the service answers
            return 200, purchase(user, "p-1", status=answered)
        return central(method, path, body, headers, timeout)

    monkeypatch.setattr(central_payments, "_transport", transport)
    with pytest.raises(purchase_actions.PurchaseActionError) as caught:
        getattr(purchase_actions, operation)(user, "p-1")
    assert (caught.value.code, caught.value.status) == ("purchase_not_found", 404)
    assert gone(user) and not CentralPurchase.objects.exists() and not TokenAccount.objects.exists()


# --- a call that ends after its account was deleted ----------------------------------------------------------------------

def test_dictation_settles_and_releases_quietly_after_the_deletion(caplog):
    user = make_user()
    deletion.delete_account(user)
    with caplog.at_level(logging.ERROR):
        dictation._settle(user, "dictation:gone", 3, estimated=False)
        dictation._release(user, "dictation:gone", "access_lost")
    assert gone(user) and not caplog.records


def test_extraction_settles_and_releases_quietly_after_the_deletion(caplog):
    user = make_user()
    deletion.delete_account(user)
    with caplog.at_level(logging.ERROR):
        extraction._settle(ai_guard, "extraction:gone", None, input_estimate=1, output_estimate=1, user_id=user.pk)
        extraction._release(ai_guard, "extraction:gone", user.pk)
    assert gone(user) and not caplog.records


def test_an_abandoned_turn_of_a_deleted_account_is_settled_quietly_and_the_loop_goes_on(monkeypatch, caplog):
    first, second = make_user("a"), make_user("b")
    month = timezone.localdate().replace(day=1)
    for turn_id, user in ((101, first), (102, second)):
        AIGuardReservation.objects.create(user=user, reference=f"{ai_guard.CHAT_TURN_PREFIX}{turn_id}:1", month=month,
            mode="tokens", model="cost", reserved_tokens=1, price={})
    seen = []

    def settle_gone(reference, **usage):
        seen.append(reference)
        if reference.startswith(f"{ai_guard.CHAT_TURN_PREFIX}101:"):
            User.objects.filter(pk=first.pk).delete()  # the account goes while the settlement runs
        raise ValueError("unknown_reservation")

    monkeypatch.setattr("django_core_micha.assistant.usage_estimate.estimated_usage", lambda *args, **kwargs: {})
    monkeypatch.setattr(ai_guard, "settle", settle_gone)
    with caplog.at_level(logging.ERROR):
        turns._settle_abandoned_requests([101, 102])
    assert len(seen) == 2 and gone(first) and not gone(second)
    assert [r.getMessage() for r in caplog.records] == ["Abandoned AI call could not be settled (ValueError)"]
