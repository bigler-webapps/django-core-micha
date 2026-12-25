"""The one guard every model call passes: release, served flag, monthly USD cap and token payment.

``reserve`` before the call, then ``settle`` (anything reached the provider, with known or estimated
usage) or ``release`` (nothing did), once per reference. The checks never depend on the billing app:
only the token debit imports ``django_core_micha.billing``, and a call that must pay tokens without it
is denied.

A hold that a crashed worker left open is released without a charge by the next ``reserve`` or
``usage_state`` it would weigh on, so no scheduled job is needed. Chat turns are excepted: the assistant
settles their holds by estimate.

``team`` is the app's project reference (a ``str``): billing decides from the user's membership and the
team's bound projects, or with ``DCM_BILLING_PROJECTS`` from the project's owner, whether the team pool pays.
A call the pool cannot cover is paid from the user's own tokens and marked ``pool_fallback``; one call has one
source. An app that cannot name the owner refuses the call, so that no guessed source pays.
"""

import hashlib
import json
import logging
from datetime import timedelta
from decimal import Decimal

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from . import cap_ledger, guard_pricing
from .app_config import AUDIO_PRICE_KEYS, current_config
from .groups import group_for
from .models import AIGuardReservation
from .paid_declaration import ai_paid

log = logging.getLogger(__name__)

MAX_REFERENCE_LENGTH = 200
CODES = ("not_served", "model_not_released", "monthly_cap_reached", "insufficient_tokens", "unpriced_route")
# Text calls end within minutes; speech jobs can run for hours.
TEXT_HOLD_LIMIT = timedelta(hours=1)
SPEECH_HOLD_LIMIT = timedelta(hours=24)
CHAT_TURN_PREFIX = "chat-turn:"  # ``assistant.turns`` settles these itself
ABANDONED_REASON = "abandoned_hold"


class AIUsageDenied(Exception):
    """A call refused before it reached the provider.

    ``code`` is one of ``CODES``, or ``project_owner_unavailable`` where ``DCM_BILLING_PROJECTS`` is set and the
    app cannot name the owner of the project.
    """

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _billing_installed():
    return apps.is_installed("django_core_micha.billing")


def _fingerprint(values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":"), default=str).encode()).hexdigest()


def _speech_call(entry, max_input_tokens, max_output_tokens, max_audio_seconds):
    """Whether a route without a model release goes on to pricing as a speech route.

    Speech routes are served under ``prices`` only, never under ``models``: an audio price admits one. A call for
    audio seconds alone on a route without any price goes on too, and pricing refuses it ``unpriced_route``. A
    token price names a language model, which needs its release whatever it is asked for.
    """
    if entry is not None:
        return guard_pricing.is_audio(entry)
    return max_audio_seconds is not None and max_input_tokens is None and max_output_tokens is None


def reserve(user, *, reference, purpose, model, max_input_tokens=None, max_output_tokens=None,
            max_audio_seconds=None, team=None):
    """Admit one model call and hold its maximum cost, or raise ``AIUsageDenied``."""
    if type(reference) is not str or not reference or len(reference) > MAX_REFERENCE_LENGTH or not purpose:
        raise ValueError("reference_and_purpose_required")
    if getattr(user, "pk", None) is None:
        raise ValueError("user_required")
    if team is not None and not isinstance(team, str):
        raise ValueError("team_must_be_a_project_reference")
    fingerprint = _fingerprint([user.pk, purpose, model, max_input_tokens, max_output_tokens,
                                max_audio_seconds, team if isinstance(team, str) else team is not None])
    config = current_config()
    _close_abandoned_for(user, team)  # in transactions of its own: a denial below keeps them closed
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)  # serialises one user's reservations
        old = AIGuardReservation.objects.filter(reference=reference).first()
        if old:
            if old.request_fingerprint != fingerprint:
                raise ValueError("ai_guard_reference_reused")
            if old.status != "released":
                return old
            if old.release_reason != ABANDONED_REASON:
                raise ValueError("ai_guard_reference_released")
            old.delete()  # the retry of a crashed call is admitted anew; a denial rolls this back
        if config is None or not config.served:
            raise AIUsageDenied("not_served")
        entry = config.prices.get(model)
        if config.model(model) is None and not _speech_call(entry, max_input_tokens, max_output_tokens,
                                                            max_audio_seconds):
            raise AIUsageDenied("model_not_released")
        try:
            usd_micros, tokens = guard_pricing.worst_case(entry, max_input_tokens=max_input_tokens,
                max_output_tokens=max_output_tokens, max_audio_seconds=max_audio_seconds)
        except guard_pricing.PricingError:
            raise AIUsageDenied("unpriced_route") from None
        group = group_for(user)
        month = cap_ledger.month_start()
        values = {"reference": reference, "user": user, "app": config.app_id, "month": month, "group": group,
                  "purpose": purpose, "model": model, "request_fingerprint": fingerprint, "price": entry}
        if group == "user" and ai_paid():
            if team is not None:
                payment = _reserve_for_project(user, team, tokens)
            else:
                _require_billing()
                payment = _reserve_own_tokens(user, tokens)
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
        raise AIUsageDenied("insufficient_tokens")  # a paid app without billing can debit nothing


def _reserve_own_tokens(user, tokens):
    """The payment fields of a call held against the user's own balance."""
    from django_core_micha.billing.services import token_balance
    if token_balance(user) - _open_tokens(user=user, mode="tokens") < tokens:
        raise AIUsageDenied("insufficient_tokens")
    return {"mode": "tokens"}


def _reserve_for_project(user, project_ref, tokens):
    """The payment fields of a call in a project: the team pool when it covers the call, else own tokens.

    Runs under the user lock. The team lock comes second and serialises the holds against one pool; the
    paying source is read again under it, so a dissolved team, an unbound project or a new owner pays nothing
    from it.
    """
    _require_billing()
    from django_core_micha.billing.config import ProjectsUnavailable
    from django_core_micha.billing.models import BillingTeam
    from django_core_micha.billing.services import token_balance
    from django_core_micha.billing.team_service import paying_source
    try:
        team = paying_source(user, project_ref).team
        if team is not None:
            BillingTeam.objects.select_for_update().get(pk=team.pk)
            team = paying_source(user, project_ref).team
    except ProjectsUnavailable as exc:
        raise AIUsageDenied(exc.code) from None
    if team is None:
        return _reserve_own_tokens(user, tokens)
    if tokens <= token_balance(team) - _open_tokens(pool_team_id=team.pk, mode="pool"):
        return {"mode": "pool", "pool_team_id": team.pk}
    return {**_reserve_own_tokens(user, tokens), "pool_fallback": True}


def settle(reference, *, input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0,
           audio_seconds=None, usage_estimated=False):
    """Charge a call that reached the provider, once; a replay returns the first settlement unchanged.

    The price card pinned at reserve time applies, so a later configuration refresh never reprices it. A call
    that finishes after its hold was closed as abandoned is not charged: only its cost is recorded, and the
    released row is returned.
    """
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens, "cache_read_tokens": cache_read_tokens,
             "cache_write_tokens": cache_write_tokens, "audio_seconds": None if audio_seconds is None else str(audio_seconds)}
    with transaction.atomic():
        row = _locked(reference)
        if row is None:
            raise ValueError("unknown_reservation")
        if row.status == "settled":
            if row.user_id is not None:
                _record_metering(row, row.usage)  # idempotent per reference
            return row
        abandoned = row.status == "released" and row.release_reason == ABANDONED_REASON
        if row.status == "released" and not abandoned:
            raise ValueError("reservation_released")
        try:
            usd_micros, tokens = guard_pricing.cost(row.price, input_tokens=input_tokens, output_tokens=output_tokens,
                cache_read_tokens=cache_read_tokens, cache_write_tokens=cache_write_tokens, audio_seconds=audio_seconds)
        except guard_pricing.PricingError as exc:
            raise ValueError(str(exc)) from None
        if abandoned:
            log.warning("An AI call finished after its hold was closed as abandoned; it is not charged")
        else:
            debited = 0
            if row.mode == "free":
                cap_ledger.settle(row.user, row.app, row.month, reserved=row.reserved_micros, actual=usd_micros)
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


def _record_metering(row, usage):
    """The billing app's cost record of the call; the guard's own tables already hold the charge."""
    if not _billing_installed():
        return
    from django_core_micha.billing.services import record_ai_call
    config = current_config()
    family = ((config.model(row.model) if config else None) or {}).get("family", "")
    seconds = usage["audio_seconds"]
    if seconds is not None and Decimal(seconds).as_tuple().exponent < -9:
        seconds = str(Decimal(seconds).quantize(Decimal("1e-9")))  # a measured float; the meter takes nine decimals
    record_ai_call(user=row.user, provider=family, model=row.model, input_tokens=usage["input_tokens"],
        output_tokens=usage["output_tokens"], cache_read_tokens=usage["cache_read_tokens"],
        cache_write_tokens=usage["cache_write_tokens"], purpose=row.purpose, reference=row.reference,
        audio_seconds=seconds, extra_cost_usd_micros=_unmetered_audio_micros(row, seconds))


def _unmetered_audio_micros(row, seconds):
    """The cost of a speech call the meter cannot price itself, from the card pinned at reserve time.

    The meter prices seconds only from a locally configured tariff; where it has one, nothing is added.
    """
    if not guard_pricing.is_audio(row.price):
        return 0
    from django_core_micha.ai_prices import price_audio_usage
    if price_audio_usage(row.model, seconds) is not None:
        return 0
    return guard_pricing.cost(row.price, audio_seconds=seconds)[0]


def release(reference, *, reason):
    """Free the reservation of a call that never reached the provider."""
    if not reason:
        raise ValueError("reason_required")
    with transaction.atomic():
        row = _locked(reference)
        if row is None:
            raise ValueError("unknown_reservation")
        if row.status == "settled":
            raise ValueError("reservation_settled")
        if row.status == "released":
            return row
        return _free(row, reason)


def account_gone(user_id):
    """Whether no account with this id exists any more (it was deleted, and its reservations went with it).

    For the core's own callers that settle or release a running call: a call whose account is gone ends quietly.
    ``settle`` and ``release`` themselves still raise ``unknown_reservation``. ``None`` (a call without a user) is
    never gone. Never raises: a check that fails answers ``False``.
    """
    if user_id is None:
        return False
    try:
        return not get_user_model()._default_manager.filter(pk=user_id).exists()
    except Exception as exc:
        log.warning("The account check after an AI call failed (%s)", type(exc).__name__)
        return False


def _locked(reference):
    return AIGuardReservation.objects.select_for_update(of=("self",)).select_related("user").filter(
        reference=reference).first()


def _free(row, reason):
    """Release a locked open reservation."""
    if row.mode == "free":
        cap_ledger.drop(row.user, row.app, row.month, reserved=row.reserved_micros)
    AIGuardReservation.objects.filter(pk=row.pk).update(status="released", release_reason=str(reason)[:120],
                                                        resolved_at=timezone.now())
    row.refresh_from_db()
    return row


def _close_abandoned_for(user, project_ref=None):
    """Close the abandoned holds that weigh on a call of ``user``: their own and those on the paying team pool."""
    scope = Q(user=user)
    if project_ref is not None and _billing_installed():
        from django_core_micha.billing.config import ProjectsUnavailable
        from django_core_micha.billing.team_service import paying_source
        try:
            team = paying_source(user, project_ref).team
        except ProjectsUnavailable:
            team = None  # only the own holds are closed here; the reservation itself refuses the call
        if team is not None:
            scope |= Q(mode="pool", pool_team_id=team.pk)
    _close_abandoned(scope)


def _close_abandoned(scope):
    now = timezone.now()
    stale = AIGuardReservation.objects.filter(scope, status="reserved", created_at__lt=now - TEXT_HOLD_LIMIT).exclude(
        reference__startswith=CHAT_TURN_PREFIX)
    for reference, price, created_at in list(stale.values_list("reference", "price", "created_at")):
        if guard_pricing.is_audio(price) and created_at >= now - SPEECH_HOLD_LIMIT:
            continue
        with transaction.atomic():
            row = _locked(reference)
            if row is not None and row.status == "reserved":  # it may have been settled meanwhile
                _free(row, ABANDONED_REASON)


def usage_state(user):
    """``{group, cap_usd, used_usd, remaining_usd, pays_with_tokens, resets_on}`` of the user this month.

    ``resets_on`` is the first day of the next cap month as ``YYYY-MM-DD``.
    """
    group = group_for(user)
    config = current_config()
    month = cap_ledger.month_start()
    resets_on = (month + timedelta(days=31)).replace(day=1).isoformat()
    pays_with_tokens = group == "user" and ai_paid()
    if config is None:
        return {"group": group, "cap_usd": 0.0, "used_usd": 0.0, "remaining_usd": 0.0,
                "pays_with_tokens": pays_with_tokens, "resets_on": resets_on}
    cap = cap_ledger.cap_micros(config.group_cap_usd(group))
    used = 0
    if getattr(user, "pk", None):
        _close_abandoned_for(user)
        used = cap_ledger.used_micros(user, config.app_id, month)
    return {"group": group, "cap_usd": cap_ledger.usd_from_micros(cap), "used_usd": cap_ledger.usd_from_micros(used),
            "remaining_usd": cap_ledger.usd_from_micros(max(0, cap - used)),
            "pays_with_tokens": pays_with_tokens, "resets_on": resets_on}


def price_card(model):
    """The token price card of a released model, or ``None`` (unreleased, unpriced or an audio route)."""
    config = current_config()
    entry = config.prices.get(model) if config and config.model(model) else None
    if entry is None or guard_pricing.is_audio(entry):
        return None
    return dict(entry)


def audio_price_card():
    """``{route: {usd_per_audio_second, tokens_per_audio_second}}`` of every speech route of the configuration."""
    config = current_config()
    if config is None:
        return {}
    return {route: {key: entry[key] for key in AUDIO_PRICE_KEYS}
            for route, entry in config.prices.items() if guard_pricing.is_audio(entry)}
