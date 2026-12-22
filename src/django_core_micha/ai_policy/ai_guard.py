"""The one guard every model call passes: release, served flag, monthly USD cap and token payment.

``reserve`` before the call, then ``settle`` (anything reached the provider, with known or estimated
usage) or ``release`` (nothing did), once per reference. The checks never depend on the billing app:
only the token debit imports ``django_core_micha.billing``, and a call that must pay tokens without it
is denied.

``team`` is the app's project reference (a ``str``): billing decides from the user's membership and the
team's bound projects whether the team pool pays. A call the pool cannot cover is paid from the user's own
tokens and marked ``pool_fallback``; one call has one source.
"""

import hashlib
import json

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from . import cap_ledger, guard_pricing
from .app_config import current_config
from .groups import group_for
from .models import AIGuardReservation

MAX_REFERENCE_LENGTH = 200
CODES = ("not_served", "model_not_released", "monthly_cap_reached", "insufficient_tokens", "unpriced_route")


class AIUsageDenied(Exception):
    """A call refused before it reached the provider; ``code`` is one of ``CODES``."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _billing_installed():
    return apps.is_installed("django_core_micha.billing")


def _fingerprint(values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":"), default=str).encode()).hexdigest()


def reserve(user, *, reference, purpose, model, max_input_tokens=None, max_output_tokens=None,
            max_audio_seconds=None, team=None):
    """Admit one model call and hold its maximum cost, or raise ``AIUsageDenied``."""
    if type(reference) is not str or not reference or len(reference) > MAX_REFERENCE_LENGTH or not purpose:
        raise ValueError("reference_and_purpose_required")
    if getattr(user, "pk", None) is None:
        raise ValueError("user_required")
    fingerprint = _fingerprint([user.pk, purpose, model, max_input_tokens, max_output_tokens,
                                max_audio_seconds, team if isinstance(team, str) else team is not None])
    config = current_config()
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)  # serialises one user's reservations
        old = AIGuardReservation.objects.filter(reference=reference).first()
        if old:
            if old.request_fingerprint != fingerprint:
                raise ValueError("ai_guard_reference_reused")
            if old.status == "released":
                raise ValueError("ai_guard_reference_released")
            return old
        if config is None or not config.served:
            raise AIUsageDenied("not_served")
        if config.model(model) is None:
            raise AIUsageDenied("model_not_released")
        entry = config.prices.get(model)
        try:
            usd_micros, tokens = guard_pricing.worst_case(entry, max_input_tokens=max_input_tokens,
                max_output_tokens=max_output_tokens, max_audio_seconds=max_audio_seconds)
        except guard_pricing.PricingError:
            raise AIUsageDenied("unpriced_route") from None
        group = group_for(user)
        month = cap_ledger.month_start()
        values = {"reference": reference, "user": user, "app": config.app_id, "month": month, "group": group,
                  "purpose": purpose, "model": model, "request_fingerprint": fingerprint, "price": entry}
        if group == "user" and config.sells():
            if isinstance(team, str):
                payment = _reserve_for_project(user, team, tokens)
            else:
                payment = _reserve_tokens(user, team, tokens, reference=reference, purpose=purpose,
                    model=model, audio=guard_pricing.is_audio(entry), max_input_tokens=max_input_tokens,
                    max_output_tokens=max_output_tokens, max_audio_seconds=max_audio_seconds)
            return AIGuardReservation.objects.create(reserved_tokens=tokens, **payment, **values)
        cap = cap_ledger.cap_micros(config.group_cap_usd(group))
        if not cap_ledger.hold(user, config.app_id, month, usd_micros, cap=cap):
            raise AIUsageDenied("monthly_cap_reached")
        return AIGuardReservation.objects.create(mode="free", reserved_micros=usd_micros, **values)


def _open_tokens(**owner):
    """The tokens held by open reservations of one payment source."""
    return AIGuardReservation.objects.filter(status="reserved", **owner).aggregate(
        n=Sum("reserved_tokens"))["n"] or 0


def _require_billing():
    if not _billing_installed():
        raise AIUsageDenied("insufficient_tokens")  # a selling app without billing can debit nothing


def _reserve_own_tokens(user, tokens):
    """The payment fields of a call held against the user's own balance."""
    from django_core_micha.billing.services import token_balance
    if token_balance(user) - _open_tokens(user=user, mode="tokens") < tokens:
        raise AIUsageDenied("insufficient_tokens")
    return {"mode": "tokens"}


def _reserve_for_project(user, project_ref, tokens):
    """The payment fields of a call in a project: the team pool when it covers the call, else own tokens.

    Runs under the user lock. The team lock comes second and serialises the holds against one pool; the
    paying source is read again under it, so a dissolved team or an unbound project pays nothing from it.
    """
    _require_billing()
    from django_core_micha.billing.models import BillingTeam
    from django_core_micha.billing.services import token_balance
    from django_core_micha.billing.team_service import paying_source
    team = paying_source(user, project_ref).team
    if team is not None:
        BillingTeam.objects.select_for_update().get(pk=team.pk)
        team = paying_source(user, project_ref).team
    if team is None:
        return _reserve_own_tokens(user, tokens)
    if tokens <= token_balance(team) - _open_tokens(pool_team_id=team.pk, mode="pool"):
        return {"mode": "pool", "pool_team_id": team.pk}
    return {**_reserve_own_tokens(user, tokens), "pool_fallback": True}


def _reserve_tokens(user, team, tokens, *, reference, purpose, model, audio, max_input_tokens,
                    max_output_tokens, max_audio_seconds):
    """Hold the token payment: a legacy team context through billing, otherwise the user's own balance."""
    _require_billing()
    if team is None:
        return _reserve_own_tokens(user, tokens)
    from django_core_micha.billing import team_billing
    from django_core_micha.billing.metering import MeteringError
    from django_core_micha.billing.metering_prices import UnpricedRoute
    from django_core_micha.billing.services import InsufficientTokens
    try:
        if audio:
            held = team_billing.reserve_team_duration(user, team, reference=reference, purpose=purpose,
                model=model, max_audio_seconds=max_audio_seconds)
        else:
            held = team_billing.reserve_team_cost(user, team, reference=reference, purpose=purpose, model=model,
                max_input_tokens=max_input_tokens, max_output_tokens=max_output_tokens)
    except InsufficientTokens:
        raise AIUsageDenied("insufficient_tokens") from None
    except UnpricedRoute:
        raise AIUsageDenied("unpriced_route") from None
    except MeteringError as exc:
        if str(exc) in ("member_limit", "team_exhausted"):
            raise AIUsageDenied("insufficient_tokens") from None
        raise
    return {"mode": "team", "team_reservation_id": held.pk}


def settle(reference, *, input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0,
           audio_seconds=None, usage_estimated=False):
    """Charge a call that reached the provider, once; a replay returns the first settlement unchanged.

    The price card pinned at reserve time applies, so a later configuration refresh never reprices it.
    """
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens, "cache_read_tokens": cache_read_tokens,
             "cache_write_tokens": cache_write_tokens, "audio_seconds": None if audio_seconds is None else str(audio_seconds)}
    with transaction.atomic():
        row = AIGuardReservation.objects.select_for_update(of=("self",)).select_related("user").filter(
            reference=reference).first()
        if row is None:
            raise ValueError("unknown_reservation")
        if row.status == "settled":
            _record_metering(row, row.usage)  # idempotent per reference; the pinned amounts stay untouched
            return row
        if row.status == "released":
            raise ValueError("reservation_released")
        try:
            usd_micros, tokens = guard_pricing.cost(row.price, input_tokens=input_tokens, output_tokens=output_tokens,
                cache_read_tokens=cache_read_tokens, cache_write_tokens=cache_write_tokens, audio_seconds=audio_seconds)
        except guard_pricing.PricingError as exc:
            raise ValueError(str(exc)) from None
        debited = 0
        if row.mode == "free":
            cap_ledger.settle(row.user, row.app, row.month, reserved=row.reserved_micros, actual=usd_micros)
        elif row.mode == "team":
            debited = _settle_team(row, usage, audio_seconds)
        elif row.mode == "pool":
            debited = _debit_pool(row, tokens)
        else:
            debited = _debit_own_tokens(row, tokens)
        AIGuardReservation.objects.filter(pk=row.pk).update(status="settled", resolved_at=timezone.now(),
            usage=usage, usage_estimated=bool(usage_estimated), tokens_due=tokens, tokens_debited=debited,
            overrun_tokens=tokens - debited if row.mode in ("tokens", "pool") else 0,
            settled_micros=usd_micros if row.mode == "free" else 0)
        row.refresh_from_db()
    _record_metering(row, usage)
    return row


def _debit_own_tokens(row, tokens):
    return _debit_up_to_balance(row.user, row, tokens)


def _debit_pool(row, tokens):
    """Debit the pool the reservation was made against, whatever happened to the team or membership since."""
    from django_core_micha.billing.models import BillingTeam
    # The lock serialises the settlements of one pool with each other and with the end of the team.
    team = BillingTeam.objects.select_for_update().filter(pk=row.pool_team_id).first()
    return _debit_up_to_balance(team, row, tokens) if team else 0


def _debit_up_to_balance(owner, row, tokens):
    from django_core_micha.billing.services import debit_tokens, token_balance
    # The part above the balance is not charged; settle records it as ``overrun_tokens``.
    amount = min(tokens, token_balance(owner))
    if amount > 0:
        debit_tokens(owner, amount, purpose=row.purpose[:120], reference=f"ai-guard:{row.reference}",
                     _skip_hold_check=True)
    return amount


def _settle_team(row, usage, audio_seconds):
    from django_core_micha.billing import metering_settlement, team_billing
    from django_core_micha.billing.models import AIReservation
    package = team_billing.original_payer(AIReservation.objects.get(pk=row.team_reservation_id))
    if audio_seconds is not None:
        settlement = metering_settlement.settle_ai_duration(package, row.reference, audio_seconds=audio_seconds)
    else:
        settlement = metering_settlement.settle_ai_reservation(package, row.reference,
            input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"],
            cache_read_tokens=usage["cache_read_tokens"], cache_write_tokens=usage["cache_write_tokens"])
    return settlement.tokens_debited


def _record_metering(row, usage):
    """The billing app's cost record of the call; the guard's own tables already hold the charge."""
    if not _billing_installed():
        return
    from django_core_micha.billing.services import record_ai_call
    config = current_config()
    family = ((config.model(row.model) if config else None) or {}).get("family", "")
    record_ai_call(user=row.user, provider=family, model=row.model, input_tokens=usage["input_tokens"],
        output_tokens=usage["output_tokens"], cache_read_tokens=usage["cache_read_tokens"],
        cache_write_tokens=usage["cache_write_tokens"], purpose=row.purpose, reference=row.reference,
        audio_seconds=usage["audio_seconds"])


def release(reference, *, reason):
    """Free the reservation of a call that never reached the provider."""
    if not reason:
        raise ValueError("reason_required")
    with transaction.atomic():
        row = AIGuardReservation.objects.select_for_update(of=("self",)).select_related("user").filter(
            reference=reference).first()
        if row is None:
            raise ValueError("unknown_reservation")
        if row.status == "settled":
            raise ValueError("reservation_settled")
        if row.status == "released":
            return row
        if row.mode == "free":
            cap_ledger.drop(row.user, row.app, row.month, reserved=row.reserved_micros)
        elif row.mode == "team":
            from django_core_micha.billing import team_billing
            from django_core_micha.billing.metering import release_ai_reservation
            from django_core_micha.billing.models import AIReservation
            package = team_billing.original_payer(AIReservation.objects.get(pk=row.team_reservation_id))
            release_ai_reservation(package, row.reference, reason=reason)
        AIGuardReservation.objects.filter(pk=row.pk).update(status="released", release_reason=str(reason)[:120],
                                                            resolved_at=timezone.now())
        row.refresh_from_db()
        return row


def usage_state(user):
    """``{group, cap_usd, used_usd, remaining_usd, pays_with_tokens}`` of the user this month."""
    group = group_for(user)
    config = current_config()
    if config is None:
        return {"group": group, "cap_usd": 0.0, "used_usd": 0.0, "remaining_usd": 0.0, "pays_with_tokens": False}
    cap = cap_ledger.cap_micros(config.group_cap_usd(group))
    used = cap_ledger.used_micros(user, config.app_id, cap_ledger.month_start()) if getattr(user, "pk", None) else 0
    return {"group": group, "cap_usd": cap_ledger.usd_from_micros(cap), "used_usd": cap_ledger.usd_from_micros(used),
            "remaining_usd": cap_ledger.usd_from_micros(max(0, cap - used)),
            "pays_with_tokens": group == "user" and config.sells()}


def price_card(model):
    """The token price card of a released model, or ``None`` (unreleased, unpriced or an audio route)."""
    config = current_config()
    entry = config.prices.get(model) if config and config.model(model) else None
    if entry is None or guard_pricing.is_audio(entry):
        return None
    return dict(entry)
