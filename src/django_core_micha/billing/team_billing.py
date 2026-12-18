"""App-attested team billing. Never construct a context from client-supplied fields."""
from dataclasses import dataclass
from uuid import UUID

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .metering import (OPEN, TOKEN_PICO, MeteringError, _credits, _fingerprint, _holds,
                       _locked, format_chf)
from .models import AIReservation, AISettlement, TeamBinding, TeamPackage, TeamSeat


@dataclass(frozen=True)
class TeamContext:
    app: str
    team: UUID
    member_id: object
    active_member: bool
    package_id: int | None = None
    revision: int | None = None
    authority: bool = False
    ambiguous: bool = False
    can_purchase: bool = False
    environment: str | None = None


def check_actor(actor, context, *, administer=False):
    if not isinstance(context, TeamContext) or not isinstance(context.team, UUID):
        raise MeteringError("team_unbound")
    if not context.app or context.app != getattr(settings, "DCM_BILLING_APP", None):
        raise MeteringError("team_app_mismatch")
    if (not actor.is_authenticated or not actor.is_active or actor.pk is None
            or actor.pk != context.member_id or context.active_member is not True):
        raise MeteringError("team_membership_required")
    if context.ambiguous:
        raise MeteringError("team_ambiguous")
    if administer and context.authority is not True:
        raise MeteringError("team_authority_required")


def _package(actor, context, administer=False):
    check_actor(actor, context, administer=administer)
    if type(context.package_id) is not int or type(context.revision) is not int or context.revision < 1:
        raise MeteringError("team_unbound")
    package = TeamPackage.objects.select_for_update().filter(pk=context.package_id).first()
    if not package or not package.purchase_attempt_id:
        raise MeteringError("team_unbound")
    attempt = package.purchase_attempt
    if (attempt.team_uuid != context.team or attempt.app != context.app
            or attempt.team_environment != getattr(settings, "BCO_PAYMENTS_ENVIRONMENT", None)
            or attempt.user_id != package.owner_id or not package.term_revision):
        raise MeteringError("team_purchase_mismatch")
    if administer and package.owner_id != actor.pk:
        raise MeteringError("team_owner_required")
    return package


@transaction.atomic
def confirm_binding(actor, context, *, ceilings, revoked=False):
    """Store a complete owner-confirmed snapshot. Limits are whole tokens per paid term."""
    package = _package(actor, context, administer=True)
    if (type(revoked) is not bool or not isinstance(ceilings, dict)
            or any(not isinstance(k, str) or not k or type(v) is not int or v < 0
                   for k, v in ceilings.items())):
        raise MeteringError("team_invalid_limits")
    current = TeamBinding.objects.select_for_update().filter(
        app=context.app, team=context.team, current=True).first()
    if current:
        if context.revision < current.revision:
            raise MeteringError("team_stale")
        if context.revision == current.revision:
            if (current.package_id, current.ceilings, current.revoked) == (package.pk, ceilings, revoked):
                return current
            raise MeteringError("team_conflict")
        current.current = False
        current.save(update_fields=["current"])
    try:
        with transaction.atomic():
            return TeamBinding.objects.create(app=context.app, team=context.team, package=package,
                revision=context.revision, ceilings=ceilings, revoked=revoked)
    except IntegrityError as exc:
        raise MeteringError("team_conflict") from exc


def bound_package(actor, context, *, administer=False):
    package = _package(actor, context, administer)
    binding = TeamBinding.objects.select_for_update().filter(
        app=context.app, team=context.team, current=True).first()
    if not binding:
        raise MeteringError("team_unbound")
    if binding.revoked:
        raise MeteringError("team_revoked")
    if (binding.package_id, binding.revision) != (package.pk, context.revision):
        raise MeteringError("team_stale")
    if not package.starts_at <= timezone.now() < package.ends_at:
        raise MeteringError("team_expired")
    return package, binding


def _access(actor, context):
    package, binding = bound_package(actor, context)
    if not TeamSeat.objects.select_for_update().filter(package=package, user=actor, active=True).first():
        raise MeteringError("team_seat_required")
    now = timezone.now()
    term = package.paid_terms.filter(checkout_attempt_id=package.purchase_attempt_id,
        claim__app=context.app, claim__team=context.team,
        claim__environment=package.purchase_attempt.team_environment,
        starts_at__lte=now, ends_at__gt=now).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=now)).order_by("-starts_at").first()
    if not term and package.purchase_attempt.context == "team_subscription":
        raise MeteringError("team_expired")
    if term and package.term_start != term.starts_at:
        from .models import PaymentDelivery
        delivery = PaymentDelivery.objects.get(contract_ref=package.stripe_ref,
            kind="payment_confirmed", payload__payment_ref=term.settlement_reference, status="applied")
        package.term_start, package.term_revision = term.starts_at, delivery.sequence
        package.save(update_fields=["term_start", "term_revision"])
    if term:
        from .team_grants import grant_due
        grant_due(term, now=now)
    account = _locked(package)
    now = timezone.now()
    if not package.starts_at <= now < package.ends_at:
        raise MeteringError("team_expired")
    if not account:
        raise MeteringError("team_exhausted")
    return package, binding, account, now


def term_reference(ref, start):
    return "team:" + _fingerprint([ref, start.timestamp()])


def apply_paid_term(attempt, delivery, plan, start, end):
    """Called inside serialized delivery after verification of the purchase and term."""
    from .services import grant_tokens
    package, _ = TeamPackage.objects.select_for_update().get_or_create(
        stripe_ref=delivery.contract_ref, defaults={"owner": attempt.user, "plan_key": plan.key,
        "seats": plan.seats, "starts_at": start, "ends_at": end, "purchase_attempt": attempt})
    package.ends_at = end
    package.term_start = start
    package.term_revision = delivery.sequence
    package.save(update_fields=["ends_at", "term_start", "term_revision"])
    _locked(package, create=True)
    if plan.token_allowance:
        grant_tokens(package, plan.token_allowance, expires_at=end,
                     reference=term_reference(delivery.contract_ref, start), purpose=f"plan:{plan.key}")


def apply_recurring_paid_term(attempt, delivery, plan, start, end, now):
    """Record a confirmed term against its original team and isolated package."""
    from .team_grants import grant_due
    from .team_terms import TeamClaimConflict, record_team_paid_term
    package, _ = TeamPackage.objects.select_for_update().get_or_create(
        stripe_ref=delivery.contract_ref, defaults={"owner": attempt.user, "plan_key": plan.key,
        "seats": plan.seats, "starts_at": start, "ends_at": end, "purchase_attempt": attempt})
    if (package.purchase_attempt_id != attempt.pk or package.owner_id != attempt.user_id
            or package.plan_key != plan.key or package.seats != plan.seats):
        raise TeamClaimConflict("team_purchase_mismatch")
    term = record_team_paid_term(attempt, package=package,
        settlement_reference=delivery.payload["payment_ref"], starts_at=start, ends_at=end,
        interval=plan.interval, monthly_allowance=plan.token_allowance)
    package.ends_at = max(package.ends_at, end)
    fields = ["ends_at"]
    if start <= now and (package.term_start is None or package.term_start <= start):
        package.term_start, package.term_revision = start, delivery.sequence
        fields += ["term_start", "term_revision"]
    package.save(update_fields=fields)
    grant_due(term, now=now)


def _remaining(actor, package, binding, account):
    limit = binding.ceilings.get(str(actor.pk))
    if limit is None:
        return None
    rows = AIReservation.objects.filter(account=account, team_member_id=str(actor.pk), team_term=package.term_revision)
    held = rows.filter(status__in=OPEN).aggregate(n=Sum("reserved_pico"))["n"] or 0
    spent = AISettlement.objects.filter(reservation__in=rows, reversal__isnull=True).aggregate(
        n=Sum("charged_pico"))["n"] or 0
    return max(0, limit * TOKEN_PICO - held - spent)


@transaction.atomic
def team_preview(actor, context):
    try:
        package, binding, account, now = _access(actor, context)
    except MeteringError as exc:
        return {"available": False, "reason": str(exc)}
    left = _remaining(actor, package, binding, account)
    pool = max(0, _credits(account, now) * TOKEN_PICO - account.fractional_carry_pico - _holds(account))
    reason = "team_exhausted" if not pool else "member_limit" if left == 0 else None
    return {"team_uuid": str(binding.team), "package_id": package.pk, "revision": binding.revision,
            "app": binding.app, "term_revision": package.term_revision, "ends_at": package.ends_at.isoformat(),
            "team_remaining_chf": format_chf(pool), "member_limit_tokens": binding.ceilings.get(str(actor.pk)),
            "member_remaining_chf": None if left is None else format_chf(left),
            "available": reason is None, "reason": reason}


@transaction.atomic
def reserve_team_cost(actor, context, **request):
    """Token-priced team hold. The app supplies the authenticated project actor and a fresh local attestation."""
    if request.get("unit", "token") != "token" or "max_audio_seconds" in request:
        raise MeteringError("team_duration_entry_required")
    return _reserve_team(actor, context, request)


@transaction.atomic
def reserve_team_duration(actor, context, *, reference, purpose, model, max_audio_seconds,
                          source_id="", precedence="expiration_first", now=None, feature=None, paid_plan=None):
    """Duration-priced (audio second) team hold under the same rules as reserve_team_cost."""
    return _reserve_team(actor, context, dict(reference=reference, purpose=purpose, model=model,
        max_audio_seconds=max_audio_seconds, unit="audio_second", source_id=source_id,
        precedence=precedence, now=now, feature=feature, paid_plan=paid_plan))


def _reserve_team(actor, context, request):
    """Shared authorisation, operation key, member ceiling and binding for both team entry points."""
    from .metering import _reserve_cost
    # A live retry must still be authorized. Trusted jobs use original_payer instead.
    package, binding, account, _ = _access(actor, context)
    key = _fingerprint([context.app, str(context.team), request["reference"]])
    prior = AIReservation.objects.filter(team_operation=key).first()
    if prior and (prior.account_id != account.pk or prior.team_member_id != str(actor.pk)):
        raise MeteringError("team_operation_conflict")
    left = _remaining(actor, package, binding, account)
    row = _reserve_cost(package, **request)
    if prior:
        return row
    if row.binding_id or row.team_member_id:
        raise MeteringError("team_operation_conflict")
    if left is not None and row.reserved_pico > left:
        raise MeteringError("member_limit")
    row.binding, row.team_member_id, row.team_operation, row.team_term = binding, str(actor.pk), key, package.term_revision
    row.save(update_fields=["binding", "team_member_id", "team_operation", "team_term"])
    return row


def original_payer(reservation):
    """For trusted completion, release and reversal jobs, independent of current seats."""
    return AIReservation.objects.select_related("account__team_package").get(
        pk=reservation.pk, binding__isnull=False, team_operation__isnull=False).account.team_package
