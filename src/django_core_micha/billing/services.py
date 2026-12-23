from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import logging
from django.conf import settings
from django.db import transaction, IntegrityError
from django.db.models import Q, Sum
from django.utils import timezone
from django_core_micha.ai_policy.paid_declaration import ai_paid
from .models import TokenAccount, TokenEntry, TokenDebitSource, AICostRecord, CentralPurchase, TrialActivation, BillingTeam, TeamAccessEnd
from .refunded_credits import withhold_restored

log=logging.getLogger(__name__)
class InsufficientTokens(Exception): pass
@dataclass(frozen=True)
class AccessState:
    status: str
    source: str|None
    ends_at: object|None

# The payment provider bills a renewal about an hour after the period's end, and the central service reports the new
# period only once that invoice is paid.
RENEWAL_GRACE=timedelta(days=2)

def access_end(status, period_end):
    """Until when a subscription gives access, else None: only a renewing (``active``) one gets the grace."""
    if status not in CentralPurchase.ENTITLING or not period_end: return None
    return period_end+RENEWAL_GRACE if status=="active" else period_end

def entitled(now, prefix=""):
    """``access_end(...) > now`` as a query filter; ``prefix`` leads to the purchase over a relation."""
    return (Q(**{f"{prefix}status":"active",f"{prefix}period_end__gt":now-RENEWAL_GRACE})
            |Q(**{f"{prefix}status":"cancel_scheduled",f"{prefix}period_end__gt":now}))

def subscription_access(row, now):
    """``(runs_until, stopped_at)`` of one central subscription; at most one of the two is set.

    Both are real dates of the purchase: in the grace ``runs_until`` is the period's end, already past.
    """
    end=row.period_end
    until=access_end(row.status,end)
    if until and until>now: return end,None
    if row.status=="pending": return None,None
    # A refund or an early end stopped access when that state arrived, not at the period end.
    stopped=row.refunded_at or (row.remote_updated_at if row.status=="ended" else None)
    return None,min((value for value in (end,stopped) if value),default=None)

def record_team_access_end(user_id, app, ended_at):
    """Keep when a person's team access ended; an earlier end never overwrites a later one."""
    row,created=TeamAccessEnd.objects.get_or_create(app=app,user_id=user_id,defaults={"ended_at":ended_at})
    if not created: TeamAccessEnd.objects.filter(pk=row.pk,ended_at__lt=ended_at).update(ended_at=ended_at)

def team_access_ends(user_ids, app):
    """``(user_id, ended_at)`` of the latest ended team access of these people."""
    return TeamAccessEnd.objects.filter(user_id__in=user_ids,app=app).values_list("user_id","ended_at")

FREE_GROUPS=("privileged","operator")

def free_group_user_ids(user_ids=None):
    """Ids of the people who work without paying: active superusers (operator) and users assigned privileged.

    Two queries whatever the number of people; user_ids restricts the lookup, None reads everybody.
    """
    from django.apps import apps
    from django.contrib.auth import get_user_model
    people=get_user_model().objects.filter(is_superuser=True,is_active=True)
    if user_ids is not None: people=people.filter(pk__in=user_ids)
    found=set(people.values_list("pk",flat=True))
    if apps.is_installed("django_core_micha.ai_policy"):
        from django_core_micha.ai_policy.models import UserBillingGroup
        assigned=UserBillingGroup.objects.filter(group="privileged")
        if user_ids is not None: assigned=assigned.filter(user_id__in=user_ids)
        found.update(assigned.values_list("user_id",flat=True))
    return found

def access_state(user):
    """Everybody in a free app, and operators and privileged users always, work (active, source free); everybody else
    of a paid app by purchase, team or trial."""
    from .effective import billing_group
    if not ai_paid() or billing_group(user) in FREE_GROUPS: return AccessState("active","free",None)
    now=timezone.now(); candidates=[]; ends=[]
    app=getattr(settings,"DCM_BILLING_APP","")
    for row in CentralPurchase.objects.filter(user=user,app=app,kind="personal_monthly"):
        runs_until,stopped_at=subscription_access(row,now)
        if runs_until: candidates.append((runs_until,"subscription"))
        elif stopped_at: ends.append(stopped_at)
    from .team_service import entitling_team_purchase
    team_purchase=entitling_team_purchase(user,app,now)  # the payer's and every member's access
    if team_purchase: candidates.append((team_purchase.period_end,"team"))
    for trial in TrialActivation.objects.filter(user=user,app=app):
        if trial.ends_at>now: candidates.append((trial.ends_at,"trial"))
        else: ends.append(trial.ends_at)
    if candidates:
        end,source=max(candidates,key=lambda row:row[0]); return AccessState("active",source,end)
    ends.extend(end for _,end in team_access_ends((user.pk,),app))  # former members and payers
    ended=max(ends,default=None)
    # Operator decision 2026-10-16: nothing is deleted automatically. Without access the app stays read-only, without a date.
    return AccessState("read_only",None,ended)

def _account(owner, create=True):
    """The account of a user or a team pool."""
    query={"team":owner} if isinstance(owner,BillingTeam) else {"user":owner}
    if create: return TokenAccount.objects.get_or_create(**query)[0]
    return TokenAccount.objects.filter(**query).first()
def token_balance(owner):
    account=_account(owner,False)
    if not account: return 0
    now=timezone.now()
    credits=account.entries.filter(kind__in=("grant","purchase","adjustment"),remaining__gt=0).filter(models_q_expiry(now)).aggregate(v=Sum("remaining"))["v"] or 0
    return int(credits)

def models_q_expiry(now):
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
            if created: withhold_restored(account,[row],app)
            return row
        rows=[]; new=[]
        for part in sources:
            # One source keeps the plain reference; several get one row per source, `reversal-part:<reference>:<source pk>`.
            ref=reversal_ref if len(sources)==1 else f"reversal-part:{reference}:{part.source_id}"
            row,created=TokenEntry.objects.get_or_create(account=account,kind="adjustment",reference=ref,defaults={"amount":part.amount,"remaining":part.amount,"expires_at":part.source.expires_at,"purpose":purpose,"app":app})
            rows.append(row)
            if created: new.append(row)
        if new: withhold_restored(account,new,app)  # expired, refunded and ended-pool portions stay unspendable
        return rows[0]
def expire_tokens(now=None):
    now=now or timezone.now(); count=0
    with transaction.atomic():
        grants=TokenEntry.objects.select_for_update().filter(kind="grant",expires_at__lte=now,remaining__gt=0)
        for g in grants:
            amt=g.remaining; g.remaining=0; g.save(update_fields=("remaining",))
            TokenEntry.objects.get_or_create(account=g.account,kind="expiry",reference=f"expiry:{g.pk}",defaults={"amount":-amt,"purpose":"expired grant"}); count+=1
    return count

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
