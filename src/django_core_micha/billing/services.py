from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import logging
from django.conf import settings
from django.db import transaction, IntegrityError
from django.db.models import Sum
from django.utils import timezone
from .config import load_billing_config
from .models import TokenAccount, TokenEntry, TokenDebitSource, Subscription, TeamSeat, FreeAccess, TeamPackage, AICostRecord, CentralPurchase, TrialActivation, BillingTeam

log=logging.getLogger(__name__)
class InsufficientTokens(Exception): pass
@dataclass(frozen=True)
class AccessState:
    status: str
    source: str|None
    ends_at: object|None

def access_state(user):
    now=timezone.now(); candidates=[]; ends=[]
    for s in Subscription.objects.filter(user=user):
        if s.status in ("active", "trialing", "past_due") and s.current_period_end and s.current_period_end > now:
            try:
                from .installments import issue_due_installments
                issue_due_installments(s, now)
            except Exception as exc:
                log.error("Installment catch-up failed (%s)", type(exc).__name__)
        end=s.current_period_end
        if end and s.status in ("active","trialing","past_due") and end>now: candidates.append((end,"subscription"))
        elif s.ended_at: ends.append(s.ended_at)
        elif end and end<=now and s.status in ("active","trialing","past_due","canceled","unpaid","incomplete_expired"): ends.append(end)
    for seat in TeamSeat.objects.filter(user=user,state=TeamSeat.ACTIVE).select_related("package"):  # a pending invitation is neither a seat nor an ended one
        p=seat.package
        if seat.active and p.starts_at<=now<p.ends_at: candidates.append((p.ends_at,"team"))
        elif not seat.active and seat.removed_at: ends.append(seat.removed_at)
        elif seat.active and p.ends_at<=now: ends.append(p.ends_at)
        elif not seat.active: ends.append(p.ends_at if p.ends_at<=now else now)
    app=getattr(settings,"DCM_BILLING_APP","")
    for row in CentralPurchase.objects.filter(user=user,app=app,kind="personal_monthly"):
        end=row.period_end
        if row.status in ("active","cancel_scheduled") and end and end>now: candidates.append((end,"subscription"))
        elif row.status!="pending":
            # A refund or an early end stopped access when that state arrived, not at the period end.
            stopped=row.refunded_at or (row.remote_updated_at if row.status=="ended" else None)
            known=[value for value in (end,stopped) if value]
            if known: ends.append(min(known))
    from .team_service import entitling_team_purchase
    team_purchase=entitling_team_purchase(user,app,now)  # the payer's and every member's access
    if team_purchase: candidates.append((team_purchase.period_end,"team"))
    for trial in TrialActivation.objects.filter(user=user,app=app):
        if trial.ends_at>now: candidates.append((trial.ends_at,"trial"))
        else: ends.append(trial.ends_at)
    free=FreeAccess.objects.filter(user=user,revoked_at__isnull=True).order_by("-granted_at").first()
    if free: return AccessState("active","free",None)
    revoked=FreeAccess.objects.filter(user=user,revoked_at__isnull=False).order_by("-revoked_at").values_list("revoked_at",flat=True).first()
    if revoked: ends.append(revoked)
    if candidates:
        end,source=max(candidates,key=lambda row:row[0]); return AccessState("active",source,end)
    ended=max(ends,default=None)
    # Operator decision 2026-10-16: nothing is deleted automatically. Without access the app stays read-only, without a date.
    return AccessState("read_only",None,ended)

def _account(owner, create=True):
    """The account of a user, a legacy team package or a team pool."""
    if isinstance(owner,TeamPackage): query={"team_package":owner}
    elif isinstance(owner,BillingTeam): query={"team":owner}
    else: query={"user":owner}
    if create: return TokenAccount.objects.get_or_create(**query)[0]
    return TokenAccount.objects.filter(**query).first()
def token_balance(owner):
    account=_account(owner,False)
    if not account: return 0
    now=timezone.now()
    credits=account.entries.filter(kind__in=("grant","purchase","adjustment"),remaining__gt=0).filter(models_q_expiry(now)).aggregate(v=Sum("remaining"))["v"] or 0
    return int(credits)

def models_q_expiry(now):
    from django.db.models import Q
    return Q(expires_at__isnull=True)|Q(expires_at__gt=now)

def grant_tokens(owner,amount,*,expires_at=None,reference,purpose):
    if type(amount) is not int or amount<=0: raise ValueError("amount must be positive")
    account=_account(owner)
    with transaction.atomic():
        if reference:
            row,_=TokenEntry.objects.get_or_create(account=account,kind="grant",reference=reference,defaults={"amount":amount,"remaining":amount,"expires_at":expires_at,"purpose":purpose})
            return row
        return TokenEntry.objects.create(account=account,kind="grant",amount=amount,remaining=amount,expires_at=expires_at,reference="",purpose=purpose)
def credit_purchase(owner,amount,*,reference):
    if type(amount) is not int or amount<=0: raise ValueError("amount must be positive")
    if not reference: raise ValueError("a purchase needs a reference")
    account=_account(owner)
    with transaction.atomic():
        row,created=TokenEntry.objects.get_or_create(account=account,kind="purchase",reference=reference,defaults={"amount":amount,"remaining":amount})
        return row

def debit_tokens(owner,amount,*,purpose,reference,precedence="expiration_first",_skip_hold_check=False):
    if type(amount) is not int or amount<=0: raise ValueError("amount must be positive")
    if not reference: raise ValueError("a debit needs a reference")
    if precedence not in ("expiration_first","trial_first"): raise ValueError("unsupported_debit_precedence")
    account=_account(owner)
    with transaction.atomic():
        account=TokenAccount.objects.select_for_update().get(pk=account.pk)
        old=TokenEntry.objects.filter(account=account,kind="debit",reference=reference).first()
        if old:
            if old.amount!=-amount: raise ValueError("debit_reference_reused")  # a retry must repeat the same debit
            return old
        now=timezone.now()
        from django.db.models import F
        credits_query=TokenEntry.objects.select_for_update().filter(account=account,kind__in=("grant","purchase","adjustment"),remaining__gt=0).filter(models_q_expiry(now))
        if precedence=="trial_first":
            from django.db.models import Case, IntegerField, Value, When
            credits_query=credits_query.annotate(_trial_priority=Case(
                When(kind="grant",purpose="trial",then=Value(0)),
                default=Value(1),output_field=IntegerField(),
            )).order_by("_trial_priority",F("expires_at").asc(nulls_last=True),"created_at","pk")
        else:
            credits_query=credits_query.order_by(F("expires_at").asc(nulls_last=True),"created_at","pk")
        credits=list(credits_query)
        available=sum(x.remaining for x in credits)
        if not _skip_hold_check:
            from .models import AIReservation
            holds=AIReservation.objects.filter(account=account,status__in=("reserved","uncertain"),internal_usage=False).aggregate(v=Sum(F("reserved_pico")-F("allowance_pico")))["v"] or 0
            if amount*10**10 > available*10**10-account.fractional_carry_pico-holds: raise InsufficientTokens("insufficient_tokens")
        if available<amount: raise InsufficientTokens("insufficient_tokens")
        left=amount; taken=[]
        for grant in credits:
            take=min(left,grant.remaining); grant.remaining-=take; grant.save(update_fields=("remaining",)); left-=take
            taken.append((grant,take))
            if not left: break
        debit=TokenEntry.objects.create(account=account,kind="debit",amount=-amount,purpose=purpose,reference=reference,app=getattr(settings,"DCM_BILLING_APP",""))
        TokenDebitSource.objects.bulk_create([TokenDebitSource(debit=debit,source=grant,amount=take) for grant,take in taken])
        return debit

def reverse_debit(owner, *, reference, reason):
    if not reason: raise ValueError("reason_required")
    account=_account(owner,False)
    debit=TokenEntry.objects.filter(account=account,kind="debit",reference=reference).first() if account else None
    if debit is None: raise ValueError("unknown_debit")
    from .models import AISettlement
    if AISettlement.objects.filter(debit_entry=debit).exists(): raise ValueError("use_reverse_ai_settlement")  # one restore path only
    reversal_ref=f"reversal:{reference}"
    with transaction.atomic():
        account=TokenAccount.objects.select_for_update().get(pk=account.pk)
        app=getattr(settings,"DCM_BILLING_APP",""); purpose=str(reason)[:120]
        sources=list(TokenDebitSource.objects.filter(debit=debit).select_related("source").order_by("source_id"))
        if not sources:  # a debit from before sources were recorded
            row,created=TokenEntry.objects.get_or_create(account=account,kind="adjustment",reference=reversal_ref,defaults={"amount":abs(int(debit.amount)),"remaining":abs(int(debit.amount)),"purpose":purpose,"app":app})
            return row
        now=timezone.now(); rows=[]
        for part in sources:
            expires_at=part.source.expires_at
            spendable=expires_at is None or expires_at>now  # a portion whose source already expired is recorded, never spendable
            # One source keeps the plain reference; several get one row per source, `reversal-part:<reference>:<source pk>`.
            ref=reversal_ref if len(sources)==1 else f"reversal-part:{reference}:{part.source_id}"
            row,created=TokenEntry.objects.get_or_create(account=account,kind="adjustment",reference=ref,defaults={"amount":part.amount,"remaining":part.amount if spendable else 0,"expires_at":expires_at,"purpose":purpose,"app":app})
            rows.append(row)
        return rows[0]
def expire_tokens(now=None):
    now=now or timezone.now(); count=0
    with transaction.atomic():
        grants=TokenEntry.objects.select_for_update().filter(kind="grant",expires_at__lte=now,remaining__gt=0)
        for g in grants:
            amt=g.remaining; g.remaining=0; g.save(update_fields=("remaining",))
            TokenEntry.objects.get_or_create(account=g.account,kind="expiry",reference=f"expiry:{g.pk}",defaults={"amount":-amt,"purpose":"expired grant"}); count+=1
    return count
def tokens_for(rate_name,units):
    if type(units) is not int or units<0: raise ValueError("units must be a non-negative integer")
    rates=load_billing_config().token_rates
    if rate_name not in rates: raise KeyError(rate_name)
    return units*rates[rate_name]

def record_ai_call(*,user,provider,model,input_tokens=0,output_tokens=0,cache_tokens=0,cache_read_tokens=0,cache_write_tokens=0,purpose,reference="",extra_cost_usd_micros=0,source_id="",usage_reported=True,provider_cache_rates=False,audio_seconds=None):
    try:
        duration = audio_seconds is not None
        seconds = None
        if duration:
            from .metering_prices import normalize_audio_seconds
            seconds = Decimal(normalize_audio_seconds(audio_seconds)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            normalized_input = normalized_output = read_tokens = write_tokens = 0
        else:
            read_tokens = int(cache_read_tokens or 0) + (int(cache_tokens or 0) if not cache_read_tokens and not cache_write_tokens else 0)
            write_tokens = int(cache_write_tokens or 0)
            normalized_input = max(0,int(input_tokens)) if usage_reported else 0
            normalized_output = max(0,int(output_tokens)) if usage_reported else 0
            read_tokens = max(0, read_tokens) if usage_reported else 0
            write_tokens = max(0, write_tokens) if usage_reported else 0
        status = "reported" if usage_reported else "unresolved"
        price_basis = {}
        extra_micros = max(0, int(extra_cost_usd_micros or 0))
        micros = extra_micros or None
        if duration:
            from django_core_micha.ai_prices import price_audio_usage
            duration_micros = price_audio_usage(model, audio_seconds)
            if duration_micros is not None:
                micros = duration_micros + extra_micros
        elif usage_reported:
            from django_core_micha.ai_prices import price_usage_with_basis
            micros, price_basis = price_usage_with_basis(model, input_tokens=normalized_input, output_tokens=normalized_output,
                                 cache_read_tokens=read_tokens, cache_write_tokens=write_tokens,
                                 provider_cache_rates=provider_cache_rates)
            micros += extra_micros
            if source_id:
                from django_core_micha.ai_policy.resolver import source_config
                if (source_config(source_id) or {}).get("billing_source") == "subscription":
                    micros = extra_micros
        values = {"user":user,"provider":provider,"model":model,"source_id":str(source_id or "")[:192],
            "unit":"audio_second" if duration else "token","audio_seconds":seconds,
            "input_tokens":normalized_input,"output_tokens":normalized_output,"cache_tokens":read_tokens+write_tokens,
            "cache_read_tokens":read_tokens,"cache_write_tokens":write_tokens,
            "cost_usd_micros":max(0,micros) if micros is not None else None,"usage_status":status,
            "price_basis":price_basis,
            "reference":reference,"purpose":purpose}
        with transaction.atomic():
            app = getattr(settings,"DCM_BILLING_APP","")
            if reference:
                row, created = AICostRecord.objects.get_or_create(app=app,purpose=purpose,operation_reference=reference,
                    defaults=values)
                if not created and row.usage_status == "unresolved" and usage_reported:
                    identity = (row.user_id, row.provider, row.model, row.source_id, row.unit)
                    updated_identity = (values["user"].pk if values["user"] is not None else None,
                        values["provider"], values["model"], values["source_id"], values["unit"])
                    if identity != updated_identity:
                        raise ValueError("ai_cost_reference_route_changed")
                    for key,value in values.items(): setattr(row,key,value)
                    row.save(update_fields=tuple(values))
                elif not created:
                    ignored = {"price_basis"}
                    if (row.price_basis.get("source") == price_basis.get("source") == "central"
                            and row.price_basis != price_basis):
                        ignored.add("cost_usd_micros")
                    if not (row.usage_status == status and all(
                            getattr(row,key)==value for key,value in values.items() if key not in ignored)):
                        raise ValueError("ai_cost_reference_reused")
            else:
                row = AICostRecord.objects.create(app=app,**values)
        return row
    except Exception:
        log.error("Could not record AI cost (%s)", __import__("sys").exc_info()[0].__name__)
        return None
