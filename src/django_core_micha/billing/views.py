import hashlib, hmac, json, re
from datetime import datetime, timezone as dt_timezone
from django.apps import apps
from django.conf import settings
from django.db.models import Sum, Count, F, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods
from django.views.decorators.csrf import csrf_protect
from django_core_micha.ai_policy.paid_declaration import ai_paid
from .models import AICostRecord, TokenEntry, CheckoutAttempt, CentralPurchase, TokenAccount
from .purchase_actions import PurchaseActionError, cancel, resume
from .purchase_catalogue import entries, features_of, declared_features
from .purchase_checkout import PurchaseCheckoutError, attempt_status, start_checkout
from .purchase_sync import SUBSCRIPTION_KINDS, request_sync_due, sync_purchases
from .services import access_end, access_state, token_balance, models_q_expiry
from .trial import TrialError, activate_trial, trial_state

_CHECKOUT_LOCALES = ("de", "en", "fr")


def _checkout_locale(data):
    """Return the validated optional checkout locale, or None when omitted."""
    if "locale" not in data:
        return None
    locale = data["locale"]
    if not isinstance(locale, str) or locale not in _CHECKOUT_LOCALES:
        raise ValueError("invalid_locale")
    return locale


def _grant_origin(entry):
    if entry.kind == "purchase": return "package"
    if entry.purpose.startswith("plan:"): return "plan"
    if entry.purpose == "trial": return "trial"
    return "credit"

def _purchase_row(row):
    until=access_end(row.status,row.period_end) if row.kind in SUBSCRIPTION_KINDS and not row.refunded_at else None
    return {"id":row.purchase_id,"kind":row.kind,"status":row.status,"period_end":row.period_end.isoformat() if row.period_end else None,"product_id":row.product_id,
        "currency":row.currency,"amount_minor":row.amount_minor,"refunded_at":row.refunded_at.isoformat() if row.refunded_at else None,
        "renewal_failed_at":row.renewal_failed_at.isoformat() if row.renewal_failed_at else None,"access_until":until.isoformat() if until else None}

def _purchase_state(user):
    """The keys of ``me`` that describe the central purchase path."""
    rows=CentralPurchase.objects.filter(user=user,app=getattr(settings,"DCM_BILLING_APP","")).order_by("-created_at","-pk")
    offered=entries() if ai_paid() else []  # a free app offers nothing, whatever the catalogue holds
    state={"usage_state":None,"balance":token_balance(user),"purchases":[_purchase_row(row) for row in rows],"trial":trial_state(user),
        "catalogue":[{"id":e["id"],"kind":e["kind"],"name":e.get("name"),"prices":e["prices"],"tokens":e.get("tokens"),"features":features_of(e),"duration_days":e.get("duration_days"),"max_members":e.get("max_members") if e["kind"]=="team_monthly" else None} for e in offered],
        "price_card":{},"price_card_audio":{}}
    if apps.is_installed("django_core_micha.ai_policy"):
        from django_core_micha.ai_policy import ai_guard, app_config
        state["usage_state"]=ai_guard.usage_state(user)
        state["price_card"]={model["id"]:ai_guard.price_card(model["id"]) for model in app_config.models()}
        state["price_card_audio"]=ai_guard.audio_price_card()
    return state

@require_GET
def me(request):
    if not request.user.is_authenticated: return JsonResponse({"detail":"authentication_required"},status=401)
    s=access_state(request.user)
    now=timezone.now()
    account=TokenAccount.objects.filter(user=request.user).first()
    grants=[]
    if account:
        entries=account.entries.filter(kind__in=("grant","purchase"),remaining__gt=0).filter(models_q_expiry(now)).order_by(F("expires_at").asc(nulls_last=True),"created_at","pk")
        grants=[{"source":"plan" if e.kind=="grant" else "package","origin":_grant_origin(e),"amount":e.amount,"remaining":e.remaining,"expires_at":e.expires_at.isoformat() if e.expires_at else None} for e in entries]
    result={"access":{"status":s.status,"source":s.source,"ends_at":s.ends_at.isoformat() if s.ends_at else None},"tokens":{"balance":token_balance(request.user),"grants":grants}}
    result.update(_purchase_state(request.user))
    if declared_features():
        from .effective import resolve_effective_billing
        effective = resolve_effective_billing(app=getattr(settings, "DCM_BILLING_APP", ""), user=request.user)
        if effective:
            result["effective"] = {"group": effective.group, "plan": effective.plan,
                "features": sorted(effective.features), "monthly_tokens": effective.monthly_tokens,
                "monthly_chf": effective.monthly_chf, "request_chf": effective.request_chf,
                "warning": effective.warning, "purchase_allowed": effective.purchase_allowed,
                "expires_at": effective.expires_at.isoformat() if effective.expires_at else None,
                "reason": effective.reason}
    response=JsonResponse(result); response["Cache-Control"]="no-store"
    return response
@require_GET
def cost_report(request):
    tokens=request.headers.get("Authorization","")
    if not tokens.startswith("Bearer "): return JsonResponse({},status=401)
    digest=hashlib.sha256(tokens[7:].encode()).hexdigest()
    allowed=getattr(settings,"DCM_BILLING_REPORT_TOKEN_SHA256",[])
    matches=[hmac.compare_digest(digest,x) for x in allowed]  # no short circuit: the time does not depend on the position of the match
    if not any(matches): return JsonResponse({},status=401)
    month=request.GET.get("month") or datetime.now(dt_timezone.utc).strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}",month): return JsonResponse({"detail":"invalid_month"},status=400)
    try: start=datetime.strptime(month,"%Y-%m").replace(tzinfo=dt_timezone.utc); end=datetime(start.year+int(start.month==12),start.month%12+1,1,tzinfo=dt_timezone.utc)
    except ValueError: return JsonResponse({"detail":"invalid_month"},status=400)
    app=getattr(settings,"DCM_BILLING_APP","")
    rows=AICostRecord.objects.filter(app=app,created_at__gte=start,created_at__lt=end)
    debit=TokenEntry.objects.filter(kind="debit",app=app,created_at__gte=start,created_at__lt=end).aggregate(v=Sum("amount"))["v"] or 0
    agg=rows.aggregate(calls=Count("id"),cost=Sum("cost_usd_micros"),inp=Sum("input_tokens"),out=Sum("output_tokens"),cache=Sum("cache_tokens"),seconds=Sum("audio_seconds"))
    by=[{"provider":r["provider"],"model":r["model"],"calls":r["calls"],"cost_usd_micros":r["cost"] or 0,
        **({"audio_seconds":str(r["seconds"] or 0)} if r["duration"] else {}), **({"unit":"audio_second"} if r["duration"] == r["calls"] else {})}
        for r in rows.values("provider","model").annotate(calls=Count("id"),cost=Sum("cost_usd_micros"),seconds=Sum("audio_seconds"),duration=Count("id",filter=Q(unit="audio_second"))).order_by("provider","model")]
    by_purpose=[{"purpose":r["purpose"],"unit":r["unit"],"calls":r["calls"],
        "audio_seconds":str(r["seconds"] or 0),"cost_usd_micros":r["cost"] or 0}
        for r in rows.values("purpose","unit").annotate(calls=Count("id"),seconds=Sum("audio_seconds"),cost=Sum("cost_usd_micros")).order_by("purpose","unit")]
    return JsonResponse({"app":getattr(settings,"DCM_BILLING_APP",""),"month":month,"calls":agg["calls"] or 0,"ai_cost_usd_micros":agg["cost"] or 0,"input_tokens":agg["inp"] or 0,"output_tokens":agg["out"] or 0,"cache_tokens":agg["cache"] or 0,"audio_seconds":str(agg["seconds"] or 0),"tokens_debited":-debit,"by_model":by,"by_purpose":by_purpose})

@csrf_protect
@require_http_methods(["POST"])
def checkout(request):
    if not request.user.is_authenticated:
        return JsonResponse({"detail":"authentication_required"},status=401)
    try: data=json.loads(request.body or b"{}")
    except (ValueError,UnicodeDecodeError): data=None
    if isinstance(data,dict) and "plan_key" in data: return JsonResponse({"detail":"plan_key_not_supported"},status=400)
    if not isinstance(data,dict) or "product_id" not in data: return JsonResponse({"detail":"product_id_required"},status=400)
    try: locale=_checkout_locale(data)
    except ValueError: return JsonResponse({"detail":"invalid_locale"},status=400)
    try: attempt=start_checkout(request.user,data["product_id"],data.get("currency"),locale)
    except PurchaseCheckoutError as exc: return JsonResponse({"detail":exc.code},status=exc.status)
    return _no_store(_checkout_body(None,attempt))

def _attempt_data(attempt):
    status=attempt.status
    if not attempt.stripe_price_id: status=attempt_status(attempt)  # a central attempt: its payment shows as a purchase
    elif status=="open" and attempt.expires_at and attempt.expires_at<=timezone.now():
        status="expired"
    return {"reference":attempt.reference,"context":attempt.context,"plan_key":attempt.plan_key,"status":status,
            "created_at":attempt.created_at.isoformat(),"expires_at":attempt.expires_at.isoformat() if attempt.expires_at else None}

def _checkout_body(url, attempt=None):
    if attempt is None: return {"url":url}
    state=_attempt_data(attempt)
    resumable=state["status"]=="open" and bool(attempt.stripe_session_id)
    return {"url":attempt.stripe_checkout_url if resumable else None,"attempt":state}

@require_GET
def checkout_attempt(request,reference):
    response_headers={"Cache-Control":"no-store"}
    if not request.user.is_authenticated: return JsonResponse({"detail":"authentication_required"},status=401,headers=response_headers)
    attempt=CheckoutAttempt.objects.filter(reference=reference,user=request.user,app=getattr(settings,"DCM_BILLING_APP","")).first()
    if attempt is None: return JsonResponse({"detail":"attempt_not_found"},status=404,headers=response_headers)
    if not attempt.stripe_price_id and attempt_status(attempt)=="open" and request_sync_due(attempt.app):
        sync_purchases()
        attempt.refresh_from_db()
    return JsonResponse(_checkout_body(None,attempt),headers=response_headers)

def _no_store(body, status=200):
    response=JsonResponse(body,status=status); response["Cache-Control"]="no-store"
    return response


@csrf_protect
@require_http_methods(["POST"])
def trial(request):
    if not request.user.is_authenticated: return JsonResponse({"detail":"authentication_required"},status=401)
    try: activate_trial(request.user)
    except TrialError as exc: return _no_store({"detail":exc.code},exc.status)
    return _no_store(trial_state(request.user))


def _purchase_action(request, purchase_id, action):
    if not request.user.is_authenticated: return JsonResponse({"detail":"authentication_required"},status=401)
    try: row=action(request.user,purchase_id)
    except PurchaseActionError as exc: return _no_store({"detail":exc.code},exc.status)
    return _no_store(_purchase_row(row))


@csrf_protect
@require_http_methods(["POST"])
def purchase_cancel(request, purchase_id):
    return _purchase_action(request,purchase_id,cancel)


@csrf_protect
@require_http_methods(["POST"])
def purchase_resume(request, purchase_id):
    return _purchase_action(request,purchase_id,resume)
