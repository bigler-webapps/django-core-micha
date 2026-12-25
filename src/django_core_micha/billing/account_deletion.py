"""What billing adds to a person's own account deletion (DCM-AUTH-22).

``auth/account_deletion.py`` adds these matters and texts to the app's own and calls the steps below.
``docs/design/account-deletion.md`` is the contract.

- ``open_matters``: a subscription that is not cancelled, and a payment that is not finished. Stored state only.
- ``describe``: what lapses and what stays, only where it applies to the person.
- ``refresh_state``: the state asked fresh from the payment service, before the account row is locked.
- ``leave_billing``: inside the deleting transaction; stored state only, never a call to the payment service.
- ``scrub_cost_references``: before the account goes, no AI cost record leads back to a call of the person.
"""
import logging
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db.models import Q, Sum
from django.utils import timezone

from . import account_deletion_texts as texts
from .models import (AICostRecord, BillingTeam, BillingTeamInvitation, BillingTeamMember, CentralPurchase,
                     CheckoutAttempt, TokenEntry)
from .purchase_checkout import payable_checkouts
from .purchase_sync import SUBSCRIPTION_KINDS, _claim, sync_purchases
from .services import record_team_access_end, subscription_access
from .team_service import _verified_emails

log = logging.getLogger(__name__)

_BATCH = 250
_FRESH_SECONDS = 10
_RESUME_SECONDS = 60


class StateUnavailable(Exception):
    """The payment service could not tell the current state; nothing may be deleted."""


def _app():
    return getattr(settings, "DCM_BILLING_APP", "")


def _purchases(user_id):
    return CentralPurchase.objects.filter(user_id=user_id, app=_app())


def refresh_state(user):
    """Ask the payment service for the current state of a person who ever started a purchase in this app.

    A person who never did makes no call. Not called while the account row is locked.
    """
    app = _app()
    if not (_purchases(user.pk).exists() or CheckoutAttempt.objects.filter(user_id=user.pk, app=app).exists()):
        return
    fresh_key = f"dcm-billing-deletion-fresh:{app}:user:{user.pk}"
    if _remembered_fresh(fresh_key):  # a successful read of the last 10 seconds serves a corrected entry
        return
    if not _claim(f"dcm-billing-deletion-sync:{app}:user:{user.pk}"):  # once per person in 10 seconds
        raise StateUnavailable("repeated_too_soon")
    not_applied = set()
    counts = sync_purchases(not_applied=not_applied)
    if counts["unavailable"] or counts["refused"] or str(user.pk) in not_applied:
        raise StateUnavailable("state_not_current")
    _remember_fresh(fresh_key)


def _remembered_fresh(key):
    """Whether a successful fresh read of this person is remembered; a cache that cannot be read says no."""
    from django.core.cache import cache
    try:
        return cache.get(key) is not None
    except Exception:
        return False


def _remember_fresh(key):
    from django.core.cache import cache
    try:
        cache.set(key, 1, timeout=_FRESH_SECONDS)
    except Exception:
        pass  # nothing is remembered: the next request reads again


def resume_in_flight(user):
    """Whether a resume of one of the person's purchases in this app was asked in the last minute.

    Inside the deleting transaction, the account row locked: the resume may have reached the service
    after the state was read, and the person would be charged without an account.
    """
    since = timezone.now() - timedelta(seconds=_RESUME_SECONDS)
    return _purchases(user.pk).filter(resume_requested_at__gt=since).exists()


def open_matters(user, language, path):
    """The matters of billing, as ``(code, title, summary, action_label)`` with the page where they are settled."""
    purchases = _purchases(user.pk)
    found = []
    if purchases.filter(kind__in=SUBSCRIPTION_KINDS, status="active").exists():
        found.append("active_subscription")
    if purchases.filter(status="pending").exists() or payable_checkouts(user.pk, _app()):
        found.append("unfinished_payment")
    from django_core_micha.auth.account_deletion import OpenMatter

    matters = []
    for code in found:
        title, summary, action_label = texts.matter_texts(code, language)
        matters.append(OpenMatter(code, title, summary, path, action_label))
    return matters


def _date(value, language):
    day = timezone.localtime(value).date()
    return {"de": day.strftime("%d.%m.%Y"), "fr": day.strftime("%d/%m/%Y")}.get(language, day.isoformat())


def bought_tokens(user_id, now=None):
    """The bought tokens that are left now."""
    now = now or timezone.now()
    total = TokenEntry.objects.filter(account__user_id=user_id, kind="purchase", remaining__gt=0).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now)).aggregate(v=Sum("remaining"))["v"]
    return int(total or 0)


def describe(user, language):
    """``(deleted, kept)``: the lines of billing that apply to this person at this moment."""
    now = timezone.now()
    purchases = _purchases(user.pk)
    deleted, kept = [], []
    cancelled = purchases.filter(kind__in=SUBSCRIPTION_KINDS, status="cancel_scheduled", period_end__gt=now)
    for purchase in cancelled.order_by("period_end", "pk"):
        deleted.append(texts.text(texts.DELETED, "cancelled_subscription", language,
                                  date=_date(purchase.period_end, language)))
    if BillingTeamMember.objects.filter(team__payer_id=user.pk, team__dissolved_at__isnull=True).exists():
        deleted.append(texts.text(texts.DELETED, "seats", language))
    tokens = bought_tokens(user.pk, now)
    if tokens:
        deleted.append(texts.text(texts.DELETED, "tokens", language, tokens=tokens))
    if BillingTeamMember.objects.filter(user_id=user.pk, team__dissolved_at__isnull=True).exists():
        deleted.append(texts.text(texts.DELETED, "own_seat", language))
    if purchases.exclude(status="pending").exists():
        kept.append(texts.text(texts.KEPT, "invoices", language))
    return deleted, kept


def leave_billing(user):
    """Inside the deleting transaction, the account row locked: what billing needs besides the cascade.

    Reads and writes stored rows only. The team of a payer is not locked here: a settlement locks its
    reservation and then the team, and the deletion of the account locks the reservations first.
    """
    now = timezone.now()
    for team in BillingTeam.objects.filter(payer_id=user.pk, dissolved_at__isnull=True).select_related("purchase"):
        # The seats end with the team: keep when, as a member who leaves would.
        runs_until, stopped_at = subscription_access(team.purchase, now)
        ended_at = now if runs_until else stopped_at
        if ended_at is not None:
            for member_id in team.members.values_list("user_id", flat=True):
                record_team_access_end(member_id, team.purchase.app, ended_at)
    # Only verified addresses: an address typed into the account proves nothing about its owner.
    addresses = set(_verified_emails(user))
    if addresses:
        BillingTeamInvitation.objects.filter(email__in=addresses).delete()


def scrub_cost_references(sender, instance, using, **kwargs):
    """``pre_delete`` of the account: the person's AI cost records stay, each with a reference of its own that
    leads to no call. The cost record has no other link to the person than its user, which the deletion clears."""
    rows = AICostRecord.objects.using(using).filter(user_id=instance.pk).filter(
        ~Q(reference="") | Q(operation_reference__isnull=False))
    last = 0
    while batch := list(rows.filter(pk__gt=last).order_by("pk").only("pk", "reference", "operation_reference")[:_BATCH]):
        for row in batch:
            fresh = uuid4().hex
            row.reference = fresh if row.reference else ""
            row.operation_reference = fresh if row.operation_reference is not None else None
        AICostRecord.objects.using(using).bulk_update(batch, ["reference", "operation_reference"])
        last = batch[-1].pk
