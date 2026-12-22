"""Immutable settlements and account-local reversals of reserved AI costs."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .fx import chf_pico
from .metering import MeteringError, TOKEN_PICO, _credits, _fingerprint, _locked
from .metering_prices import exact_duration_amount, exact_source_amount, normalize_audio_seconds
from .models import AISettlement, AISettlementReversal, TokenEntry
from .refunded_credits import withhold_restored
from .services import debit_tokens


def settle_ai_reservation(owner, reference, *, input_tokens, output_tokens,
                          cache_read_tokens=0, cache_write_tokens=0, now=None):
    """Settle once at the reserved prices; excess cost is absorbed by the operator."""
    usage = dict(input_tokens=input_tokens, output_tokens=output_tokens,
                 cache_read_tokens=cache_read_tokens, cache_write_tokens=cache_write_tokens)
    return _settle(owner, reference, usage=usage, unit="token", now=now)


def settle_ai_duration(owner, reference, *, audio_seconds, provider_audio_seconds=None, now=None):
    """Charge measured seconds once; provider duration is observational only."""
    usage = {"unit": "audio_second", "audio_seconds": normalize_audio_seconds(audio_seconds)}
    if provider_audio_seconds is not None:
        usage["provider_audio_seconds"] = normalize_audio_seconds(provider_audio_seconds)
    return _settle(owner, reference, usage=usage, unit="audio_second", now=now)


def _settle(owner, reference, *, usage, unit, now):
    now = now or timezone.now()
    fingerprint = _fingerprint({key: value for key, value in usage.items() if key != "provider_audio_seconds"})
    with transaction.atomic():
        account = _locked(owner)
        row = account.ai_reservations.select_related("fx_snapshot").filter(reference=reference).first() if account else None
        if not row:
            raise MeteringError("unknown_reservation")
        if row.pinned_rates.get("unit", "token") != unit:
            raise MeteringError("ai_unit_mismatch")
        if row.status == "released":
            raise MeteringError("reservation_released")
        if row.status == "settled":
            settlement = row.settlement
            if settlement.usage_fingerprint != fingerprint:
                raise MeteringError("ai_usage_conflict")
            return settlement
        if TokenEntry.objects.filter(account=account, kind="debit", reference=f"ai:{reference}").exists():
            raise MeteringError("ai_debit_reference_conflict")  # a foreign debit already owns the settlement reference
        amount = (exact_duration_amount(row.pinned_rates, audio_seconds=usage["audio_seconds"])
                  if unit == "audio_second" else exact_source_amount(row.pinned_rates, **usage))
        actual = chf_pico(str(amount), row.source_currency, row.fx_snapshot.rates if row.fx_snapshot else None)
        before = account.fractional_carry_pico
        # debit_tokens judges expiry on the wall clock; never plan more than it can take.
        available = max(0, _credits(account, max(now, timezone.now())) * TOKEN_PICO - before)
        covered = 0 if row.internal_usage else min(actual, row.allowance_pico)
        charged = 0 if row.internal_usage else min(actual - covered, row.reserved_pico - row.allowance_pico, available)
        tokens, after = divmod(before + charged, TOKEN_PICO)
        debit = debit_tokens(owner, tokens, purpose=row.purpose, reference=f"ai:{reference}", precedence=row.precedence, _skip_hold_check=True) if tokens else None
        account.fractional_carry_pico = after
        account.save(update_fields=("fractional_carry_pico",))
        settlement = AISettlement.objects.create(reservation=row, usage=usage, usage_fingerprint=fingerprint,
            source_amount=str(amount), actual_pico=actual, charged_pico=charged, allowance_pico=covered, overrun_pico=max(0, actual-row.reserved_pico) if row.internal_usage else actual-charged-covered,
            tokens_debited=tokens, carry_before_pico=before, carry_after_pico=after, debit_entry=debit, created_at=now)
        row.status = "settled"
        row.resolved_at = now
        row.save(update_fields=("status", "resolved_at"))
        return settlement


def reverse_ai_settlement(owner, reference, *, reason, now=None):
    """Reverse the original charged value on its original account, exactly once."""
    if not reason:
        raise MeteringError("reason_required")
    now = now or timezone.now()
    with transaction.atomic():
        account = _locked(owner)
        settlement = AISettlement.objects.filter(reservation__account=account, reservation__reference=reference).first() if account else None
        if not settlement:
            raise MeteringError("unknown_settlement")
        existing = AISettlementReversal.objects.filter(settlement=settlement).first()
        if existing:
            return existing
        before = account.fractional_carry_pico
        difference = before - settlement.charged_pico
        restored = max(0, (-difference + TOKEN_PICO - 1) // TOKEN_PICO)
        after = difference + restored * TOKEN_PICO
        entry = None
        if restored:
            entry = TokenEntry.objects.create(account=account, kind="adjustment", amount=restored,
                remaining=restored, reference=f"ai-reversal:{reference}", purpose=str(reason)[:120],
                app=getattr(settings, "DCM_BILLING_APP", ""), created_at=now)
        account.fractional_carry_pico = after
        account.save(update_fields=("fractional_carry_pico",))
        reversal = AISettlementReversal.objects.create(settlement=settlement, reason=str(reason)[:120],
            tokens_restored=restored, carry_before_pico=before, carry_after_pico=after,
            restore_entry=entry, created_at=now)
        if entry:  # after the reversal exists: it links the restored credit to the debit's sources
            withhold_restored(account, [entry], entry.app)
        return reversal
