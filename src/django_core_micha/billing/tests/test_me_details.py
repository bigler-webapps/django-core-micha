import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing.models import BillingTeamMember, TokenAccount, TokenEntry
from django_core_micha.billing.tests.central_fakes import declare_features, seed_entries, subscription_entry
from django_core_micha.billing.tests.purchase_support import (
    TEAM_CATALOGUE, setup_central, stored_purchase, stored_team,
)
from django_core_micha.billing.tests.team_support import join, paid_team, person
from django_core_micha.billing.views import me

pytestmark=pytest.mark.django_db

APP="synthetic"
ME_KEYS={"access","tokens","usage_state","balance","purchases","trial","catalogue","price_card","price_card_audio"}
REMOVED_KEYS=("plans","subscription","team","team_subscription","seat","contract","contracts","team_state","can_portal","can_cancel")

@pytest.fixture(autouse=True)
def billing_app(settings): settings.DCM_BILLING_APP=APP; settings.DCM_AI_PAID=True

def user(email,**kwargs): return get_user_model().objects.create_user(username=email,email=email,**kwargs)
def get(u):
    req=RequestFactory().get("/me/"); req.user=u; req.session={"auth_level":"strong"}
    return json.loads(me(req).content)
def assert_no_removed_keys(data):
    for key in REMOVED_KEYS: assert key not in data
    assert "pool" not in data["tokens"]

def test_subscription_details_and_token_grants_are_private_and_sorted():
    u=user("me@example.test"); now=timezone.now()
    stored_purchase(u,"own-purchase",app=APP,end=now+timedelta(days=3))
    account=TokenAccount.objects.create(user=u)
    TokenEntry.objects.create(account=account,kind="grant",amount=10,remaining=4,expires_at=now+timedelta(days=1),reference="private-ledger-reference",purpose="plan:basic")
    TokenEntry.objects.create(account=account,kind="purchase",amount=8,remaining=8,expires_at=now+timedelta(days=2),reference="private-package-reference",purpose="purchase purpose")
    TokenEntry.objects.create(account=account,kind="grant",amount=9,remaining=0)
    TokenEntry.objects.create(account=account,kind="grant",amount=7,remaining=7,expires_at=now-timedelta(seconds=1))
    data=get(u); serialized=json.dumps(data).lower()
    assert_no_removed_keys(data)
    assert data["access"]["source"]=="subscription"
    assert [(row["id"],row["product_id"],row["status"]) for row in data["purchases"]]==[("own-purchase","personal","active")]
    assert [x["source"] for x in data["tokens"]["grants"]]==["plan","package"]
    grants=data["tokens"]["grants"]
    assert [x["origin"] for x in grants]==["plan","package"]
    assert (grants[0]["amount"],grants[0]["remaining"])==(10,4) and (grants[1]["amount"],grants[1]["remaining"])==(8,8)
    assert grants[0]["expires_at"].startswith((now+timedelta(days=1)).strftime("%Y-%m-%d")) and grants[1]["expires_at"].startswith((now+timedelta(days=2)).strftime("%Y-%m-%d"))
    assert all("id" not in x and "reference" not in x for x in data["tokens"]["grants"])
    assert all("purpose" not in x for x in grants)
    assert not any(word in serialized for word in ("stripe","payload","private-ledger-reference","private-package-reference","purchase purpose","plan:basic","sk_","whsec"))


def test_origin_mapping_covers_plan_trial_credit_and_package():
    from django_core_micha.billing.views import _grant_origin
    assert _grant_origin(TokenEntry(kind="grant",purpose="plan:basic"))=="plan"
    assert _grant_origin(TokenEntry(kind="grant",purpose="plan:team"))=="plan"
    assert _grant_origin(TokenEntry(kind="purchase",purpose="anything"))=="package"
    assert _grant_origin(TokenEntry(kind="grant",purpose="trial"))=="trial"
    assert _grant_origin(TokenEntry(kind="grant",purpose="operator credit"))=="credit"
    assert _grant_origin(TokenEntry(kind="grant",purpose=""))=="credit"


def test_grant_origins_and_response_keys():
    u=user("origins@example.test")
    stored_purchase(u,"origin-purchase",app=APP)
    account=TokenAccount.objects.create(user=u)
    rows=[("grant","plan:basic","plan"),("grant","trial","trial"),("grant","operator credit","credit"),("grant","","credit"),("purchase","","package")]
    for i,(kind,purpose,_) in enumerate(rows):
        TokenEntry.objects.create(account=account,kind=kind,amount=5,remaining=3,purpose=purpose,reference=f"secret-entry-ref-{i}")
    data=get(u)
    assert set(data)==ME_KEYS
    assert_no_removed_keys(data)
    assert set(data["tokens"])=={"balance","grants"}
    assert set(data["access"])=={"status","source","ends_at"}
    assert data["tokens"]["balance"]==15
    assert [g["source"] for g in data["tokens"]["grants"]]==["plan"]*4+["package"]
    assert [g["origin"] for g in data["tokens"]["grants"]]==["plan","trial","credit","credit","package"]
    assert all(set(g)=={"source","origin","amount","remaining","expires_at"} for g in data["tokens"]["grants"])
    encoded=json.dumps(data)
    assert "secret-entry-ref-" not in encoded and "purpose" not in encoded and "plan:basic" not in encoded


def test_team_pool_stays_out_of_the_personal_tokens_of_payer_and_member(monkeypatch,settings,tmp_path):
    central=setup_central(monkeypatch,settings,tmp_path,catalogue=TEAM_CATALOGUE)
    owner=person("pool-owner"); holder=person("pool-holder")
    team=paid_team(central,owner); join(team,holder)
    assert TokenEntry.objects.filter(account__team=team).update(reference="private-pool-reference",purpose="private-pool-purpose")==1
    personal,_=TokenAccount.objects.get_or_create(user=owner)
    TokenEntry.objects.create(account=personal,kind="grant",amount=4,remaining=2,purpose="trial")
    payer_data=get(owner); holder_data=get(holder)
    assert payer_data["tokens"]["balance"]==2 and payer_data["tokens"]["grants"]==[{"source":"plan","origin":"trial","amount":4,"remaining":2,"expires_at":None}]
    assert holder_data["tokens"]["grants"]==[] and holder_data["tokens"]["balance"]==0
    for data in (payer_data,holder_data):
        assert data["access"]["source"]=="team"
        assert_no_removed_keys(data)
    assert "private-pool-reference" not in json.dumps(payer_data) and "private-pool-purpose" not in json.dumps(holder_data)
    # the member reads nothing of the payer's purchase or identity
    assert holder_data["purchases"]==[]
    assert owner.username not in json.dumps(holder_data) and (owner.email or owner.username) not in json.dumps(holder_data)


def test_catalogue_carries_max_members_for_the_team_offer_only(monkeypatch,settings,tmp_path):
    with_cap=[{**row,"max_members":5} if row["id"]=="personal" else row for row in TEAM_CATALOGUE]  # a cap on a non-team entry is not exposed
    setup_central(monkeypatch,settings,tmp_path,catalogue=with_cap)
    catalogue={row["id"]:row for row in get(user("catalogue@example.test"))["catalogue"]}
    assert catalogue["team"]["max_members"]==3
    for product_id in ("personal","tokens-200","trial"): assert catalogue[product_id]["max_members"] is None


def test_payer_query_count_stays_constant_with_more_members_and_grants():
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    owner=user("query-owner@example.test")
    team=stored_team(owner,app=APP)
    personal=TokenAccount.objects.create(user=owner)
    def add(start,stop):
        for i in range(start,stop):
            BillingTeamMember.objects.create(team=team,user=user(f"query-member-{i}@example.test"))
            TokenEntry.objects.create(account=personal,kind="grant",amount=2,remaining=2,purpose="plan:basic")
    add(0,2)
    with CaptureQueriesContext(connection) as few: get(owner)
    add(2,12)
    with CaptureQueriesContext(connection) as many: get(owner)
    assert len(few)>0
    assert len(many)==len(few)


def test_me_response_has_effective_block_without_limits(settings):
    u = user("managed@example.test")
    declare_features(settings, "chat")
    seed_entries(subscription_entry("personal", features=["chat"]))
    stored_purchase(u, "managed-purchase", app=APP)
    data = get(u)
    assert set(data) == ME_KEYS | {"effective"}
    effective = data["effective"]
    assert effective["group"] == "user" and effective["features"] == ["chat"]
    assert effective["monthly_tokens"] is None and effective["purchase_allowed"] is True
