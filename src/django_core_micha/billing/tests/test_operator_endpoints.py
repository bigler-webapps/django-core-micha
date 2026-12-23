import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory, override_settings
from django.utils import timezone

from django_core_micha.billing import operator
from django_core_micha.billing.models import AICostRecord, TokenAccount, TokenEntry, TrialActivation
from django_core_micha.billing.services import access_state, token_balance
from django_core_micha.billing.team_service import leave
from django_core_micha.billing.tests.purchase_support import stored_purchase, stored_team, travel

pytestmark=pytest.mark.django_db

APP="billing-test"
ROW_KEYS={"user_id","email","name","access","plan_key","term_ends_at","token_balance"}

@pytest.fixture(autouse=True)
def security_settings():
    with override_settings(DCM_AI_PAID=True,DCM_BILLING_APP=APP,SECURITY_DEFAULT_LEVEL="basic",SECURITY_LEVELS=("basic","strong"),INVITE_MIN_ROLE_LEVEL=2,AUTH_POLICY_WRITE_MIN_ROLE_LEVEL=3,INVITE_ADMIN_ROLES=(),ROLE_DEFINITIONS={"user":{"level":1}},DEFAULT_ROLE_CODE="user"):
        yield

def user(email, **kwargs): return get_user_model().objects.create_user(username=email,email=email,**kwargs)
def request(method,path,u,query=None):
    fn=getattr(RequestFactory(),method)
    if query: path += "?"+query
    req=fn(path); req.user=u; req.session={"auth_level":"strong"}; return req
def body(response): return json.loads(response.content)
def sub(u,key="basic",end=None,app=APP):
    return stored_purchase(u,f"sub-{u.pk}-{key}",app=app,product_id=key,end=end or timezone.now()+timedelta(days=10))
def trial(u,end=None):
    return TrialActivation.objects.create(user=u,app=APP,product_id="trial",ends_at=end or timezone.now()+timedelta(days=7),tokens=0)

def test_all_operator_routes_guard_anonymous_and_regular_users():
    anon=type("Anonymous",(),{"is_authenticated":False})()
    normal=user("normal@example.test"); admin=user("operator@example.test",is_staff=True,is_superuser=True)
    for view in (operator.overview,operator.accounts):
        assert view(request("get","/operator/",anon)).status_code==401
        response=view(request("get","/operator/",normal))
        assert response.status_code==403 and response["Cache-Control"]=="no-store"
    assert operator.overview(request("get","/",admin)).status_code==200

def test_overview_month_aggregates_scoped_rows_and_excludes_withdrawal_expiry():
    now=timezone.now(); start=now.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    a=user("sub@example.test"); b=user("team@example.test"); c=user("trial@example.test")
    sub(a,"basic"); trial(c)
    stored_team(user("owner@example.test"),b,app=APP,purchase_id="secret-team")
    account=TokenAccount.objects.create(user=a)
    for kind,amount,ref in (("grant",20,"g"),("purchase",5,"p"),("debit",-5,"d"),("expiry",-3,"e"),("expiry",-4,"withdrawal:x")):
        TokenEntry.objects.create(account=account,kind=kind,amount=amount,remaining=amount if kind in ("grant","purchase") else None,reference=ref,app=("" if kind in ("grant","purchase","expiry") else APP),created_at=now)  # as the real code writes them: only debits carry the app
    for model,cost in (("m1",100),("m2",50)):
        AICostRecord.objects.create(provider="p",model=model,cost_usd_micros=cost,purpose="x",app=APP,created_at=now)
    AICostRecord.objects.create(provider="foreign",model="other",cost_usd_micros=900,purpose="x",app="other-app",created_at=now)
    response=operator.overview(request("get","/",user("operator2@example.test",is_staff=True,is_superuser=True),query=f"month={start:%Y-%m}"))
    assert response.status_code==200
    data=body(response)
    assert set(data)=={"app","month","accounts","tokens","ai_cost"}
    for removed in ("subscriptions","team","token_packages"): assert removed not in data
    assert data["accounts"]=={"active":5,"by_source":{"subscription":{"basic":1},"team":2,"trial":1,"free":1}}  # the payer and the member; the operator works without a purchase
    assert data["tokens"]=={"granted":25,"used":5,"expired":3}
    assert data["ai_cost"]["usd_micros"]==150 and data["ai_cost"]["usd_micros_per_used_token"]==30
    assert [x["model"] for x in data["ai_cost"]["by_model"]]==["m1","m2"]
    assert "secret-team" not in response.content.decode().lower()

def test_a_free_app_counts_every_active_account_as_free(settings):
    settings.DCM_AI_PAID=False
    admin=user("op-free@example.test",is_staff=True,is_superuser=True)
    subscriber=user("free-sub@example.test"); bought=sub(subscriber); user("free-gone@example.test",is_active=False)
    accounts=body(operator.overview(request("get","/",admin)))["accounts"]
    assert accounts=={"active":2,"by_source":{"subscription":{},"team":0,"trial":0,"free":2}}  # the running subscription is no source of access
    rows=body(operator.accounts(request("get","/",admin,query="q=free-sub")))["results"]
    assert rows[0]["access"]=={"status":"active","source":"free","ends_at":None}
    assert (rows[0]["plan_key"],rows[0]["term_ends_at"])==("basic",bought.period_end.isoformat())  # still being charged

@pytest.mark.parametrize("query",[{"month":"2025-13"},{"month":"2025-1"},{"month":"9999-12"}])
def test_overview_rejects_invalid_month(query):
    admin=user("op-month@example.test",is_staff=True,is_superuser=True)
    assert operator.overview(request("get","/",admin,query=f"month={query['month']}")).status_code==400

def test_account_list_search_pagination_parity_and_fixed_query_count(django_assert_num_queries):
    admin=user("op-list@example.test",is_staff=True,is_superuser=True)
    people=[user(f"person{i:02}@example.test",first_name=f"First{i}") for i in range(25)]
    sub(people[0]); trial(people[1]); stored_team(people[2],people[3],app=APP)
    responses=[]
    for size in (3,25):
        # user count, user page, subscriptions, paid teams, team members, trials, ended team access, token balances,
        # operators, privileged users
        with django_assert_num_queries(10):
            responses.append(operator.accounts(request("get","/",admin,query=f"page_size={size}")))
    first=body(responses[0]); full=body(responses[1])
    assert first["count"]==26 and first["page_size"]==3 and full["count"]==26
    for row in full["results"]:
        person=next(x for x in people+[admin] if x.pk==row["user_id"]); state=access_state(person)
        assert set(row)==ROW_KEYS and "free_access" not in row
        assert row["access"]=={"status":state.status,"source":state.source,"ends_at":state.ends_at.isoformat() if state.ends_at else None}
        assert row["token_balance"]==token_balance(person)
    assert body(operator.accounts(request("get","/",admin,query="q=FIRST24")))['count']==1
    assert body(operator.accounts(request("get","/",admin,query="q=person01%40EXAMPLE.TEST")))['count']==1
    assert body(operator.accounts(request("get","/",admin,query="page=bad")))['detail']=="invalid_page"
    assert body(operator.accounts(request("get","/",admin,query="page_size=101")))['detail']=="invalid_page"
    assert body(operator.accounts(request("get","/",admin,query="q="+"x"*101)))['detail']=="invalid_query"

def test_guard_runs_before_the_method_check_and_page_is_bounded():
    anon=type("Anonymous",(),{"is_authenticated":False})(); normal=user("m405@example.test"); admin=user("op405@example.test",is_staff=True,is_superuser=True)
    for method in ("put","patch"):
        assert operator.accounts(request(method,"/operator/accounts/",anon)).status_code==401
        assert operator.accounts(request(method,"/operator/accounts/",normal)).status_code==403
    resp=operator.accounts(request("put","/operator/accounts/",admin)); assert resp.status_code==405 and resp["Cache-Control"]=="no-store"
    assert body(operator.accounts(request("get","/",admin,query="page=10001")))["detail"]=="invalid_page"


def test_overview_ignores_ended_subscriptions_and_other_app_ledger_rows():
    now=timezone.now(); start=now.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    admin=user("ov-op@example.test",is_staff=True,is_superuser=True); person=user("ov-person@example.test")
    sub(person,end=now-timedelta(days=3))  # past the renewal grace
    account=TokenAccount.objects.create(user=person)
    TokenEntry.objects.create(account=account,kind="debit",amount=-5,app=APP,reference="d1",created_at=now)
    TokenEntry.objects.create(account=account,kind="debit",amount=-99,app="other-app",reference="d2",created_at=now)
    TokenEntry.objects.create(account=account,kind="grant",amount=7,remaining=7,reference="g1",created_at=now)
    data=body(operator.overview(request("get","/",admin,query=f"month={start:%Y-%m}")))
    assert data["accounts"]=={"active":1,"by_source":{"subscription":{},"team":0,"trial":0,"free":1}}  # only the operator
    assert data["tokens"]["used"]==5 and data["tokens"]["granted"]==7


def test_account_list_rows_match_access_state_for_every_kind_of_person():
    now=timezone.now(); admin=user("kinds-op@example.test",is_staff=True,is_superuser=True)
    expired=user("kinds-expired@example.test",first_name="Ex",last_name="Pired"); sub(expired,end=now-timedelta(days=3))
    member=user("kinds-member@example.test"); stored_team(admin,member,app=APP)
    lapsed=user("kinds-lapsed@example.test"); trial(lapsed,end=now-timedelta(hours=1))
    trying=user("kinds-trial@example.test"); trial(trying)
    paying=user("kinds-paying@example.test"); get_user_model().objects.filter(pk=paying.pk).update(username="uniqueuser77"); sub(paying,"pro")
    rows={r["user_id"]:r for r in body(operator.accounts(request("get","/",admin,query="page_size=100")))["results"]}
    for person in (expired,member,lapsed,trying,paying):
        state=access_state(person); row=rows[person.pk]
        assert row["access"]=={"status":state.status,"source":state.source,"ends_at":state.ends_at.isoformat() if state.ends_at else None}
    assert rows[paying.pk]["plan_key"]=="pro" and rows[paying.pk]["term_ends_at"]
    assert rows[member.pk]["plan_key"]=="team" and rows[trying.pk]["plan_key"]=="trial"
    assert rows[expired.pk]["plan_key"] is None and rows[lapsed.pk]["plan_key"] is None
    assert all("free_access" not in row for row in rows.values())
    assert body(operator.accounts(request("get","/",admin,query="q=pired")))["count"]==1
    assert body(operator.accounts(request("get","/",admin,query="q=UNIQUEUSER77")))["count"]==1


def test_account_list_shows_a_former_member_the_end_of_the_team_access(monkeypatch):
    admin=user("former-op@example.test",is_staff=True,is_superuser=True); member=user("former@example.test")
    stored_team(user("former-payer@example.test"),member,app=APP)
    moment=travel(monkeypatch,timedelta(days=1)); leave(member)
    rows={r["user_id"]:r for r in body(operator.accounts(request("get","/",admin)))["results"]}
    assert rows[member.pk]["access"]=={"status":"read_only","source":None,"ends_at":moment.isoformat()}
    assert rows[member.pk]["plan_key"] is None and rows[member.pk]["term_ends_at"] is None


def test_routes_are_wired_to_the_operator_views():
    from django_core_micha.billing import urls
    routes={p.name:(str(p.pattern),p.callback) for p in urls.urlpatterns}
    assert routes["billing-operator-overview"]==("operator/overview/",operator.overview)
    assert routes["billing-operator-accounts"]==("operator/accounts/",operator.accounts)
    assert "billing-operator-free-access" not in routes


def test_pagination_returns_the_requested_page_and_an_empty_one_beyond_the_end():
    admin=user("page-op@example.test",is_staff=True,is_superuser=True)
    for i in range(5): user(f"page{i}@example.test")
    q=lambda s: body(operator.accounts(request("get","/",admin,query=s)))
    one,two,three=q("page_size=2&page=1"),q("page_size=2&page=2"),q("page_size=2&page=3")
    ids=lambda d:[r["user_id"] for r in d["results"]]
    assert len(ids(one))==2 and len(ids(two))==2 and len(ids(three))==2 and not (set(ids(one))&set(ids(two))) and not (set(ids(two))&set(ids(three)))
    assert one["count"]==6 and q("page_size=2&page=4")["results"]==[] and q("page_size=2&page=4")["count"]==6
    assert {r["email"] for r in one["results"]+two["results"]+three["results"]}=={"page-op@example.test", *(f"page{i}@example.test" for i in range(5))}
    assert not (set(ids(one)) & set(ids(three)))
    expected=list(get_user_model().objects.order_by("email", "pk").values_list("pk", flat=True))
    assert ids(one)+ids(two)+ids(three)==expected


def test_no_stripe_id_reference_or_payload_in_any_operator_response():
    now=timezone.now(); admin=user("priv-op@example.test",is_staff=True,is_superuser=True); person=user("priv-person@example.test")
    stored_purchase(person,"sub_SECRETSTRIPEID",app=APP,product_id="basic",end=now+timedelta(days=5))
    account=TokenAccount.objects.create(user=person); TokenEntry.objects.create(account=account,kind="grant",amount=3,remaining=3,reference="stripe:LEDGER-REF-9",created_at=now)
    stored_team(admin,person,app=APP,purchase_id="pi_SECRETREF")
    responses=[operator.overview(request("get","/",admin)),operator.accounts(request("get","/",admin))]
    text=" ".join(r.content.decode() for r in responses).lower()
    for word in ("secretstripeid","ledger-ref","secretref","stripe","sk_","whsec","payload"):
        assert word not in text


def test_overview_has_constant_queries_model_fields_and_null_cost_without_usage(django_assert_max_num_queries):
    now=timezone.now(); admin=user("ovq-op@example.test",is_staff=True,is_superuser=True)
    for i in range(8):
        person=user(f"ovq{i}@example.test"); sub(person,"plan%d"%(i%3),app="")
        AICostRecord.objects.create(provider="p",model=f"m{i%2}",cost_usd_micros=10,input_tokens=3,output_tokens=2,cache_tokens=1,purpose="x",app="",created_at=now)
    with override_settings(DCM_BILLING_APP=""):
        with django_assert_max_num_queries(20):
            data=body(operator.overview(request("get","/",admin)))
    assert data["ai_cost"]["usd_micros_per_used_token"] is None and data["accounts"]["active"]==9  # eight subscribers and the operator
    first=data["ai_cost"]["by_model"][0]
    assert set(first)=={"provider","model","calls","usd_micros","input_tokens","output_tokens","cache_tokens"} and first["calls"]==4 and first["usd_micros"]==40 and first["input_tokens"]==12
    assert data["accounts"]["by_source"]["subscription"]=={"plan0":3,"plan1":3,"plan2":2}
