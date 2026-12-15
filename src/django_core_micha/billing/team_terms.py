"""Locked identities and immutable payment history for recurring team purchases."""
from datetime import timezone as utc

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import CheckoutAttempt, TeamPaidTerm, TeamSubscriptionClaim


class TeamClaimConflict(ValueError):
    pass


def matches_recorded_payment(row, attempt, package, contract, plan, start, end, occurred, effect):
    """Require independent settlement and term evidence for a pending receipt."""
    p = row.payload
    if (row.delivery_id != p.get("delivery_id") or row.sequence != p["sequence"]
            or row.kind != p["kind"] or row.contract_ref != p["contract_ref"]
            or row.purchase_ref != attempt.reference or row.effect_key != effect
            or attempt.status != "paid" or package.owner_id != attempt.user_id
            or package.plan_key != attempt.plan_key or package.seats != plan.seats
            or not contract or contract.kind != "team_subscription"
            or contract.plan_key != attempt.plan_key or not contract.purchase_id):
        return False
    purchase = contract.purchase
    if (purchase.stripe_object_id != row.contract_ref or purchase.user_id != attempt.user_id
            or purchase.kind != contract.kind or purchase.plan_key != attempt.plan_key):
        return False
    payments = contract.payments.filter(term_start=start)
    if payments.count() != 1 or not payments.filter(
            stripe_payment_intent_id=p["payment_ref"], term_end=end, paid_at=occurred,
            amount_paid_cents=p["amount_paid_minor"], currency=p["currency"],
            billing_reason="initial" if row.sequence == 1 else "renewal").exists():
        return False
    return TeamPaidTerm.objects.filter(
        settlement_reference=p["payment_ref"], checkout_attempt=attempt, package=package,
        claim__app=attempt.app, claim__team=attempt.team_uuid, claim__environment=attempt.team_environment,
        starts_at=start, ends_at=end, interval=plan.interval, monthly_allowance=plan.token_allowance,
    ).exists()


def _lock_claim(app, environment, team):
    if not app or not environment or not team:
        raise ValueError("missing_team_identity")
    claim, _ = TeamSubscriptionClaim.objects.get_or_create(app=app, environment=environment, team=team)
    return TeamSubscriptionClaim.objects.select_for_update().get(pk=claim.pk)


def _check_attempt(claim, attempt):
    if (attempt.app, attempt.team_environment, attempt.team_uuid) != (claim.app, claim.environment, claim.team):
        raise TeamClaimConflict("attempt_team_mismatch")


@transaction.atomic
def reserve_team_claim(attempt, *, now=None):
    """Reserve a team for an already persisted attempt; repeat calls are idempotent."""
    claim = _lock_claim(attempt.app, attempt.team_environment, attempt.team_uuid)
    attempt = CheckoutAttempt.objects.select_for_update().get(pk=attempt.pk)
    _check_attempt(claim, attempt)
    if claim.pending_attempt_id == attempt.pk:
        return claim
    if attempt.status not in ("open", "processing"):
        raise TeamClaimConflict("attempt_not_pending")
    if claim.pending_attempt_id:
        raise TeamClaimConflict("team_claim_pending")
    now = now or timezone.now()
    if claim.paid_terms.filter(ends_at__gt=now).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=now)).exists():
        raise TeamClaimConflict("team_term_exists")
    claim.pending_attempt = attempt
    claim.save(update_fields=["pending_attempt"])
    return claim


@transaction.atomic
def release_team_claim(attempt):
    """Release only a definitively failed or expired attempt, never a paid attempt."""
    claim = _lock_claim(attempt.app, attempt.team_environment, attempt.team_uuid)
    attempt = CheckoutAttempt.objects.select_for_update().get(pk=attempt.pk)
    _check_attempt(claim, attempt)
    if attempt.status not in ("failed", "expired"):
        raise TeamClaimConflict("attempt_not_failed")
    if claim.pending_attempt_id == attempt.pk:
        claim.pending_attempt = None
        claim.save(update_fields=["pending_attempt"])
    return claim


@transaction.atomic
def record_team_paid_term(attempt, *, package, settlement_reference, starts_at, ends_at, interval, monthly_allowance):
    """Record a verified paid term or validate a replay of the same settlement.

    The caller verifies payment and the current binding before calling. Renewal uses
    the original checkout attempt and must not overlap another paid term.
    """
    claim = _lock_claim(attempt.app, attempt.team_environment, attempt.team_uuid)
    attempt = CheckoutAttempt.objects.select_for_update().get(pk=attempt.pk)
    _check_attempt(claim, attempt)
    if not settlement_reference or interval not in ("month", "year") or monthly_allowance <= 0:
        raise ValueError("invalid_paid_term")
    if timezone.is_naive(starts_at) or timezone.is_naive(ends_at) or ends_at <= starts_at:
        raise ValueError("invalid_paid_term_dates")
    starts_at, ends_at = starts_at.astimezone(utc.utc), ends_at.astimezone(utc.utc)
    values = dict(claim=claim, checkout_attempt=attempt, package=package, starts_at=starts_at,
                  ends_at=ends_at, interval=interval, monthly_allowance=monthly_allowance)
    existing = TeamPaidTerm.objects.filter(settlement_reference=settlement_reference).first()
    if existing:
        if any(getattr(existing, key) != value for key, value in values.items()):
            raise TeamClaimConflict("settlement_mismatch")
        return existing
    if claim.pending_attempt_id not in (None, attempt.pk):
        raise TeamClaimConflict("team_claim_pending")
    prior = claim.paid_terms.filter(checkout_attempt=attempt, package=package).exists()
    if claim.pending_attempt_id != attempt.pk and not prior:
        raise TeamClaimConflict("team_claim_not_reserved")
    if claim.paid_terms.filter(starts_at__lt=ends_at, ends_at__gt=starts_at).filter(
            Q(ended_at__isnull=True) | Q(ended_at__gt=starts_at)).exists():
        raise TeamClaimConflict("team_term_overlap")
    term = TeamPaidTerm.objects.create(settlement_reference=settlement_reference, **values)
    if claim.pending_attempt_id == attempt.pk:
        claim.pending_attempt = None
        claim.save(update_fields=["pending_attempt"])
    return term
