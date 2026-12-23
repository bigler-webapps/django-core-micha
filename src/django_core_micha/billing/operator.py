import re
from collections import defaultdict
from functools import wraps
from datetime import datetime, timezone as utc_timezone

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Count, Sum, Q
from django.http import JsonResponse
from django.utils import timezone

from django_core_micha.ai_policy.paid_declaration import ai_paid
from django_core_micha.auth.permissions import can_view_users_admin
from .models import AICostRecord, BillingTeam, BillingTeamMember, CentralPurchase, TokenEntry, TrialActivation
from .services import entitled, free_group_user_ids, models_q_expiry, subscription_access, team_access_ends


def _response(data, status=200):
    response=JsonResponse(data,status=status)
    response["Cache-Control"]="no-store"
    return response


def _guard(request):
    if not request.user.is_authenticated: return _response({"detail":"authentication_required"},401)
    if not can_view_users_admin(request.user,request=request): return _response({"detail":"forbidden"},403)
    return None


def _operator(*methods):
    """Operator guard FIRST (401/403 for every method), then the method check (405)."""
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            denied=_guard(request)
            if denied: return denied
            if request.method not in methods:
                response=_response({"detail":"method_not_allowed"},405); response["Allow"]=", ".join(methods); return response
            return view(request,*args,**kwargs)
        return wrapped
    return decorate


def _month(value):
    month=value or datetime.now(utc_timezone.utc).strftime("%Y-%m")
    if len(month)!=7 or not re.fullmatch(r"\d{4}-\d{2}",month): return None
    try:
        start=datetime.strptime(month,"%Y-%m").replace(tzinfo=utc_timezone.utc)
        return month,start,datetime(start.year+int(start.month==12),start.month%12+1,1,tzinfo=utc_timezone.utc)
    except (ValueError,OverflowError): return None  # includes 9999-12, whose next month does not exist


def _access(app, now, user_ids=None):
    """Per person the running ``(ends_at, source, product_id)`` rows and the ends of past access.

    The rule and the order of the sources are those of ``services.access_state``, read with a fixed number of
    queries. Without ``user_ids`` only the running sources of everybody are read, no past ones.
    """
    subscriptions=CentralPurchase.objects.filter(app=app,kind="personal_monthly").order_by("pk")  # a tie of equal ends resolves the same way on every run
    teams=BillingTeam.objects.filter(entitled(now,"purchase__"),dissolved_at__isnull=True,purchase__app=app)
    members=BillingTeamMember.objects.filter(team__in=teams).order_by("pk")
    teams=teams.order_by("pk")
    trials=TrialActivation.objects.filter(app=app).order_by("pk")
    if user_ids is None:
        subscriptions=subscriptions.filter(entitled(now))
        trials=trials.filter(ends_at__gt=now)
    else:
        subscriptions=subscriptions.filter(user_id__in=user_ids)
        teams=teams.filter(payer_id__in=user_ids)
        members=members.filter(user_id__in=user_ids)
        trials=trials.filter(user_id__in=user_ids)
    running=defaultdict(list); ends=defaultdict(list)
    for row in subscriptions:
        runs_until,stopped_at=subscription_access(row,now)
        if runs_until: running[row.user_id].append((runs_until,"subscription",row.product_id))
        elif stopped_at: ends[row.user_id].append(stopped_at)
    for user_id,product_id,end in teams.values_list("payer_id","purchase__product_id","purchase__period_end"):
        running[user_id].append((end,"team",product_id))
    for user_id,product_id,end in members.values_list("user_id","team__purchase__product_id","team__purchase__period_end"):
        running[user_id].append((end,"team",product_id))
    for user_id,product_id,end in trials.values_list("user_id","product_id","ends_at"):
        if end>now: running[user_id].append((end,"trial",product_id))
        else: ends[user_id].append(end)
    if user_ids is not None:  # past access of former team members and payers
        for user_id,end in team_access_ends(user_ids,app):
            ends[user_id].append(end)
    return running,ends


def _winner(rows):
    """The source with the latest end; the first one listed wins a tie."""
    return max(rows,key=lambda row:row[0])


@_operator("GET")
def overview(request):
    parsed=_month(request.GET.get("month"))
    if not parsed: return _response({"detail":"invalid_month"},400)
    month,start,end=parsed; now=timezone.now(); app=getattr(settings,"DCM_BILLING_APP","")
    if ai_paid():
        running,_=_access(app,now); free=free_group_user_ids()  # operators and privileged users: access without a purchase
        free_count=len(free)
    else:  # everybody is free: counted, no purchase or person read
        running,free,free_count={},set(),get_user_model().objects.filter(is_active=True).count()
    by_source={"subscription":defaultdict(int),"team":0,"trial":0,"free":free_count}
    for user_id,rows in running.items():
        if user_id in free: continue
        _end,source,product_id=_winner(rows)
        if source=="subscription": by_source["subscription"][product_id]+=1
        else: by_source[source]+=1
    by_source["subscription"]=dict(by_source["subscription"])
    ledger=TokenEntry.objects.filter(created_at__gte=start,created_at__lt=end).filter(Q(app=app)|Q(app=""))  # grants and purchases carry no app value; entries tagged with another app are not ours
    token_totals={r["kind"]:r["value"] or 0 for r in ledger.values("kind").annotate(value=Sum("amount"))}
    expired=-(ledger.filter(kind="expiry").exclude(reference__startswith="withdrawal:").aggregate(v=Sum("amount"))["v"] or 0)
    ai=AICostRecord.objects.filter(app=app,created_at__gte=start,created_at__lt=end)
    ai_total=ai.aggregate(calls=Count("id"),cost=Sum("cost_usd_micros"),seconds=Sum("audio_seconds"))
    by_model=[{"provider":r["provider"],"model":r["model"],"calls":r["calls"],"usd_micros":r["cost"] or 0,"input_tokens":r["inp"] or 0,"output_tokens":r["out"] or 0,"cache_tokens":r["cache"] or 0,
        **({"audio_seconds":str(r["seconds"] or 0)} if r["duration"] else {}), **({"unit":"audio_second"} if r["duration"] == r["calls"] else {})}
        for r in ai.values("provider","model").annotate(calls=Count("id"),cost=Sum("cost_usd_micros"),inp=Sum("input_tokens"),out=Sum("output_tokens"),cache=Sum("cache_tokens"),seconds=Sum("audio_seconds"),duration=Count("id",filter=Q(unit="audio_second"))).order_by("-cost","provider","model")]
    by_purpose=[{"purpose":r["purpose"],"unit":r["unit"],"calls":r["calls"],
        "audio_seconds":str(r["seconds"] or 0),"usd_micros":r["cost"] or 0}
        for r in ai.values("purpose","unit").annotate(calls=Count("id"),seconds=Sum("audio_seconds"),cost=Sum("cost_usd_micros")).order_by("purpose","unit")]
    ai_total["audio_seconds"]=str(ai_total["seconds"] or 0)
    used=-token_totals.get("debit",0); cost=ai_total["cost"] or 0
    per_token=(2*cost+used)//(2*used) if used else None
    return _response({"app":app,"month":month,"accounts":{"active":free_count+sum(1 for user_id in running if user_id not in free),"by_source":by_source},"tokens":{"granted":token_totals.get("grant",0)+token_totals.get("purchase",0),"used":used,"expired":expired},"ai_cost":{"calls":ai_total["calls"] or 0,"usd_micros":cost,"audio_seconds":ai_total["audio_seconds"],"by_model":by_model,"by_purpose":by_purpose,"usd_micros_per_used_token":per_token}})


@_operator("GET")
def accounts(request):
    q=request.GET.get("q","")
    if len(q)>100: return _response({"detail":"invalid_query"},400)
    try:
        page=int(request.GET.get("page","1")); page_size=int(request.GET.get("page_size","25"))
        if page<1 or page>10000 or page_size<1 or page_size>100: raise ValueError
    except (TypeError,ValueError): return _response({"detail":"invalid_page"},400)
    User=get_user_model(); users=User.objects.all()
    if q: users=users.filter(Q(email__icontains=q)|Q(first_name__icontains=q)|Q(last_name__icontains=q)|Q(username__icontains=q))
    count=users.count(); rows=list(users.order_by("email","pk")[(page-1)*page_size:page*page_size]); ids=[u.pk for u in rows]
    if not ids: return _response({"count":count,"page":page,"page_size":page_size,"results":[]})
    now=timezone.now()
    running,ends=_access(getattr(settings,"DCM_BILLING_APP",""),now,ids)
    paid=ai_paid(); free=free_group_user_ids(ids) if paid else set(ids)
    balances=defaultdict(int)
    for x in TokenEntry.objects.filter(account__user_id__in=ids,kind__in=("grant","purchase","adjustment"),remaining__gt=0).filter(models_q_expiry(now)).values("account__user_id").annotate(total=Sum("remaining")): balances[x["account__user_id"]]=x["total"] or 0
    results=[]
    for user in rows:
        if user.pk in free:
            state={"status":"active","source":"free","ends_at":None}; plan=term=None
            if not paid and user.pk in running:  # a free app still shows who is being charged
                term,_source,plan=_winner(running[user.pk])
        elif user.pk in running:
            term,source,plan=_winner(running[user.pk]); state={"status":"active","source":source,"ends_at":term.isoformat()}
        else:
            ended=max(ends.get(user.pk,()),default=None)
            state={"status":"read_only","source":None,"ends_at":ended.isoformat() if ended else None}; plan=term=None
        results.append({"user_id":user.pk,"email":user.email,"name":user.get_full_name() or "","access":state,"plan_key":plan,"term_ends_at":term.isoformat() if term else None,"token_balance":balances[user.pk]})
    return _response({"count":count,"page":page,"page_size":page_size,"results":results})
