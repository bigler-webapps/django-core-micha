"""Account-isolated holds and exact CHF balances for AI metering."""
import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from .fx import chf_pico, pin_fx_snapshot
from .metering_prices import (UnpricedRoute, normalize_audio_seconds, pin_duration_tariff,
    pin_tariff, worst_case_duration_amount, worst_case_source_amount)
from .models import AIReservation, AISettlement, TokenAccount
from .services import InsufficientTokens, _account, models_q_expiry

TOKEN_PICO = 10**10
MAX_REFERENCE_LENGTH = 200  # TokenEntry.reference holds 255 characters including derived prefixes
PICO = 10**12
OPEN = ("reserved", "uncertain")


class MeteringError(ValueError):
    """Stable, machine-readable metering failure."""


def _fingerprint(values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def _credits(account, now):
    return int(account.entries.filter(kind__in=("grant", "purchase", "adjustment"), remaining__gt=0)
               .filter(models_q_expiry(now)).aggregate(total=Sum("remaining"))["total"] or 0)


def _holds(account):
    return int(account.ai_reservations.filter(status__in=OPEN, internal_usage=False).aggregate(total=Sum(F("reserved_pico") - F("allowance_pico")))["total"] or 0)


def _locked(owner, create=False):
    account = _account(owner, create)
    return TokenAccount.objects.select_for_update().get(pk=account.pk) if account else None


def _existing(account, reference, fingerprint):
    row = account.ai_reservations.filter(reference=reference).first() if account else None
    if row and row.request_fingerprint != fingerprint:
        raise MeteringError("ai_reservation_reference_reused")
    return row


def reserve_ai_cost(owner, *, reference, purpose, model, max_input_tokens, max_output_tokens,
                    source_id="", precedence="expiration_first", now=None, feature=None, paid_plan=None):
    """Hold bounded cost on one locked account; retries retain original price and FX."""
    _require_team_context(owner)
    return _reserve_cost(owner, reference=reference, purpose=purpose, model=model,
        max_input_tokens=max_input_tokens, max_output_tokens=max_output_tokens, source_id=source_id,
        precedence=precedence, now=now, feature=feature, paid_plan=paid_plan)


def reserve_ai_duration(owner, *, reference, purpose, model, max_audio_seconds,
                        source_id="", precedence="expiration_first", now=None, feature=None, paid_plan=None):
    """Hold a bounded duration workload on the existing account and ledger."""
    _require_team_context(owner)
    return _reserve_cost(owner, reference=reference, purpose=purpose, model=model,
        max_audio_seconds=max_audio_seconds, unit="audio_second", source_id=source_id,
        precedence=precedence, now=now, feature=feature, paid_plan=paid_plan)


def _require_team_context(owner):
    from .models import TeamPackage
    if isinstance(owner, TeamPackage) and (getattr(settings, "DCM_BILLING_TEAM_CONTEXT", None)
            or TeamPackage.objects.filter(pk=owner.pk, purchase_attempt__isnull=False).exists()):
        raise MeteringError("team_context_required")


def _reserve_cost(owner, *, reference, purpose, model, max_input_tokens=None, max_output_tokens=None,
                  source_id="", precedence="expiration_first", now=None, feature=None, paid_plan=None,
                  unit="token", max_audio_seconds=None):
    if not reference or not purpose:
        raise MeteringError("reference_and_purpose_required")
    if type(reference) is not str or len(reference) > MAX_REFERENCE_LENGTH:
        raise MeteringError("reference_too_long")  # derived ledger references add a prefix
    if precedence not in ("expiration_first", "trial_first"):
        raise MeteringError("unsupported_debit_precedence")
    identity = [purpose, model, source_id, max_input_tokens, max_output_tokens, precedence]
    if unit == "audio_second":
        try:
            bound = normalize_audio_seconds(max_audio_seconds)
            if bound == "0":
                raise ValueError
        except ValueError as exc:
            raise UnpricedRoute("unbounded_cost") from exc
        identity = [purpose, model, source_id, {"unit": "audio_second", "max_audio_seconds": bound}, precedence]
    if feature is not None or paid_plan not in (None, "free"):
        identity += [feature, paid_plan]
    fingerprint = _fingerprint(identity)
    supplied_now = now
    now = now or timezone.now()
    # Existing retries do not depend on current tariff availability or quote freshness.
    with transaction.atomic():
        account = _locked(owner)
        from .effective_usage import managed_policy
        old = _existing(account, reference, fingerprint)
        if old:
            return old
    if unit == "audio_second":
        tariff = pin_duration_tariff(model)
        worst = worst_case_duration_amount(tariff["rates"], max_audio_seconds=bound)
    else:
        tariff = pin_tariff(model)
        worst = worst_case_source_amount(tariff["rates"], max_input_tokens=max_input_tokens,
                                         max_output_tokens=max_output_tokens)
    snapshot = pin_fx_snapshot(tariff["source_currency"], now=now)
    reserved = chf_pico(str(worst), tariff["source_currency"], snapshot.rates if snapshot else None)
    expires = now + timedelta(seconds=getattr(settings, "DCM_BILLING_HOLD_SECONDS", 3600))
    with transaction.atomic():
        account = _locked(owner, create=True)
        now = supplied_now or timezone.now()
        expires = now + timedelta(seconds=getattr(settings, "DCM_BILLING_HOLD_SECONDS", 3600))
        old = _existing(account, reference, fingerprint)
        if old:
            return old
        policy = managed_policy(owner, feature or purpose, paid_plan, now)
        if policy:
            from .effective_usage import enforce_limits
            enforce_limits(account, policy, reserved, now)
        from .effective_usage import allowance_for
        allowance = allowance_for(account, policy, reserved, now)
        capacity = _credits(account, expires) * TOKEN_PICO - account.fractional_carry_pico - _holds(account)
        if not (policy and policy.internal_usage) and reserved - allowance > capacity:
            raise InsufficientTokens("insufficient_tokens")
        return AIReservation.objects.create(account=account, reference=reference, purpose=purpose,
            model=model, source_id=source_id, status="reserved", request_fingerprint=fingerprint,
            reserved_pico=reserved, allowance_pico=allowance, internal_usage=bool(policy and policy.internal_usage), precedence=precedence, source_currency=tariff["source_currency"],
            tariff_version=tariff["tariff_version"], pinned_rates=tariff["rates"], fx_snapshot=snapshot,
            hold_expires_at=expires, created_at=now)


def release_ai_reservation(owner, reference, *, reason, now=None):
    with transaction.atomic():
        account = _locked(owner)
        row = account.ai_reservations.filter(reference=reference).first() if account else None
        if not row:
            raise MeteringError("unknown_reservation")
        if row.status == "settled":
            raise MeteringError("reservation_settled")
        if row.status != "released":
            row.status = "released"
            row.release_reason = str(reason)[:120]
            row.resolved_at = now or timezone.now()
            row.save(update_fields=("status", "release_reason", "resolved_at"))
        return row


def reconcile_ai_reservations(*, now=None, owner=None):
    """Mark elapsed holds uncertain, preserving capacity until explicitly resolved."""
    now = now or timezone.now()
    account = _account(owner, False) if owner is not None else None
    if owner is not None and not account:
        return []
    query = AIReservation.objects.filter(status="reserved", hold_expires_at__lt=now)
    if account:
        query = query.filter(account=account)
    ids = list(query.order_by("account_id", "pk").values_list("account_id", "pk"))
    result = []
    for account_id, row_id in ids:
        with transaction.atomic():
            TokenAccount.objects.select_for_update().get(pk=account_id)
            row = AIReservation.objects.filter(pk=row_id, status="reserved", hold_expires_at__lt=now).first()
            if row:
                row.status = "uncertain"
                row.save(update_fields=("status",))
                result.append((account_id, row.reference))
    return result


def format_chf(pico):
    """Format integer pico-CHF without float conversion or unnecessary zeros."""
    sign = "-" if pico < 0 else ""
    whole, fraction = divmod(abs(pico), PICO)
    tail = f"{fraction:012d}".rstrip("0")
    return f"{sign}{whole}.{tail}" if tail else f"{sign}{whole}"


def ai_balance(owner, *, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        account = _locked(owner)
        tokens = _credits(account, now) if account else 0
        carry = account.fractional_carry_pico if account else 0
        holds = _holds(account) if account else 0
        rows = AISettlement.objects.filter(reservation__account=account) if account else AISettlement.objects.none()
        totals = rows.aggregate(overrun=Sum("overrun_pico"), charged=Sum("charged_pico"))
        reversed_total = rows.filter(reversal__isnull=False).aggregate(value=Sum("charged_pico"))["value"] or 0
        return {"currency": "CHF", "token_value_chf": "0.01", "tokens": tokens,
                "fractional_carry_chf": format_chf(carry), "open_holds_chf": format_chf(holds),
                "spendable_chf": format_chf(max(0, tokens * TOKEN_PICO - carry - holds)),
                "settled_chf": format_chf((totals["charged"] or 0) - reversed_total),
                "overrun_chf": format_chf(totals["overrun"] or 0), "settlements": rows.count()}
