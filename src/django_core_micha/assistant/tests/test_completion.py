import asyncio
from unittest.mock import AsyncMock, Mock
import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from django_core_micha.assistant.models import AssistantChat, AssistantTurn
pytestmark=pytest.mark.django_db
@pytest.fixture(autouse=True)
def catalog():
 with override_settings(DCM_ASSISTANT_CATALOGUE=[{"driver":"openai_api","model":"m","efforts":["low","medium"],"billing":"pay_per_use","default":True},{"driver":"anthropic_api","model":"a","efforts":["low"],"billing":"pay_per_use"},{"driver":"claude_cli","model":"c","efforts":["low"],"billing":"subscription"}]): yield
@pytest.fixture
def user(): return get_user_model().objects.create_user(username="new-user",password="pw")
@pytest.fixture
def chat(user): return AssistantChat.objects.create(owner=user,scope="s",selected_driver="openai_api",selected_model="m",selected_effort="low")

@pytest.mark.parametrize("driver,model",[("openai_api","m"),("anthropic_api","a"),("claude_cli","c")])
def test_completion_returns_text_usage_and_sender_and_cli_cleanup(user,driver,model,monkeypatch,tmp_path):
 from django_core_micha.assistant import completion
 seen={}; calls=[]
 class D:
  async def stream(self,**kw): seen.update(kw); yield {"type":"delta","text":"ok"}; yield {"type":"usage","usage":{"input_tokens":2,"output_tokens":1}}
 monkeypatch.setattr(completion,"resolve_credential",lambda u,d:(calls.append((u.pk,d)) or ("secret","deployment"))); monkeypatch.setattr(completion,"_make_driver",lambda *a:D())
 with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path): result=async_to_sync(completion.acomplete)(user,prompt="p",driver=driver,model=model)
 assert result.text=="ok" and result.usage["input_tokens"]==2 and calls==[(user.pk,driver)] and seen["user"]==user
 if driver=="claude_cli": assert not (tmp_path/seen["chat"].pk).exists()
def test_completion_timeout_maps_to_driver_error(user,monkeypatch):
 from django_core_micha.assistant import completion
 from django_core_micha.assistant.drivers.base import DriverError
 class Slow:
  async def stream(self,**kw): await asyncio.sleep(.1); yield {"type":"delta","text":"late"}
 monkeypatch.setattr(completion,"resolve_credential",lambda *a:("key","deployment")); monkeypatch.setattr(completion,"_make_driver",lambda *a:Slow())
 monkeypatch.setattr(completion,"get_limit",lambda name:0.01 if name=="provider_timeout" else 10)
 with override_settings(DCM_ASSISTANT_LIMITS={"provider_timeout":1}):
  with pytest.raises(DriverError) as error: async_to_sync(completion.acomplete)(user,prompt="p",driver="openai_api",model="m")
 assert error.value.code=="timeout"
@pytest.mark.parametrize("mode",["error","timeout"])
def test_cli_session_directory_is_removed_after_error_or_timeout(user,monkeypatch,tmp_path,mode):
 from django_core_micha.assistant import completion
 from django_core_micha.assistant.drivers.base import DriverError
 class Failing:
  async def stream(self,**kw):
   if mode=="timeout": await asyncio.sleep(.1)
   else: raise RuntimeError("provider failure")
   yield {"type":"delta","text":"late"}
 monkeypatch.setattr(completion,"resolve_credential",lambda *a:("oauth","deployment")); monkeypatch.setattr(completion,"_make_driver",lambda *a:Failing())
 monkeypatch.setattr(completion,"get_limit",lambda name:0.01 if name=="provider_timeout" else 10)
 with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path,DCM_ASSISTANT_LIMITS={"provider_timeout":1}):
  directory=tmp_path/"completion-test"; directory.mkdir()
  monkeypatch.setattr(completion.uuid,"uuid4",lambda:"test")
  directory=tmp_path/"completion-test"; directory.mkdir(exist_ok=True)
  with pytest.raises(DriverError): async_to_sync(completion.acomplete)(user,prompt="p",driver="claude_cli",model="c")
  assert not (tmp_path/"completion-test").exists() and not (tmp_path/"completion-test").is_dir()

def test_completion_uses_api_cost_guard_for_calling_user(user,monkeypatch):
 from types import SimpleNamespace as NS
 from django_core_micha.assistant import completion
 from django_core_micha.assistant.drivers import openai_api
 from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
 reserved=[]
 class Responses:
  async def create(self,**kwargs):
   async def events():
    yield NS(type="response.output_text.delta",delta="ok")
    yield NS(type="response.completed",response=NS(usage=NS(input_tokens=1,output_tokens=1),output=[]))
   return events()
 monkeypatch.setattr(completion,"resolve_credential",lambda *a:("key","deployment")); monkeypatch.setattr(completion,"_make_driver",lambda *a:OpenAIDriver(NS(responses=Responses())))
 monkeypatch.setattr(openai_api,"_reserve",lambda uid,model,size,*extra:reserved.append((uid,model)) or object()); monkeypatch.setattr(openai_api,"settle_reservation",lambda **kw:None); monkeypatch.setattr(openai_api,"release_reservation",lambda **kw:None)
 result=async_to_sync(completion.acomplete)(user,prompt="hello",driver="openai_api",model="m")
 assert result.text=="ok" and reserved==[(user.pk,"m")]

@pytest.mark.parametrize("purpose", ["completion", "qda", "translation"])
def test_group_completion_requires_current_consent_and_rechecks_at_provider(user, monkeypatch, purpose):
 from types import SimpleNamespace as NS
 from django_core_micha.assistant import completion, group_chat_selection
 from django_core_micha.assistant.drivers.base import DriverError, disclosure_client
 state = {"consent": True, "grant": True, "calls": 0}
 selected = NS(driver="openai_api", model="m", effort="low", source_id="api", credential="key", row={})
 def resolve(*args, **kwargs):
  if not state["grant"]: raise ValueError("invalid_selection")
  return selected
 class Driver:
  async def stream(self, **kwargs):
   await disclosure_client(object(), None, kwargs["authorize"], None)
   state["calls"] += 1
   yield {"type": "delta", "text": "ok"}
 monkeypatch.setattr(completion, "policy_enabled", lambda: True)
 monkeypatch.setattr(group_chat_selection, "active", lambda: True)
 monkeypatch.setattr(completion, "_managed_completion", resolve)
 monkeypatch.setattr(completion, "_make_driver", lambda *args: Driver())
 def run(check):
  return async_to_sync(completion.acomplete)(user, prompt="synthetic", entry="opaque", project="p",
      policy_revision=1, purpose=purpose, dispatch_check=check)
 with override_settings(DCM_AI_POLICY_GROUP_ONLY=True):
  with pytest.raises(DriverError): run(None)
  assert run(lambda: state["consent"]).text == "ok"
  state["consent"] = False
  with pytest.raises(DriverError): run(lambda: state["consent"])
  state["consent"] = True
  state["grant"] = False
  with pytest.raises(DriverError): run(lambda: state["consent"])
 assert state["calls"] == 1

def test_provider_boundary_rejects_revoked_authority():
 from django_core_micha.assistant.drivers.base import DriverError, disclosure_client
 with pytest.raises(DriverError):
  async_to_sync(disclosure_client)(object(), None, AsyncMock(return_value=False), None)

@pytest.fixture
def group_completion(settings, monkeypatch, user, protected_setup):
 from copy import deepcopy
 from django_core_micha.ai_policy.policy import apply_policy
 from django_core_micha.billing.effective import store_billing_snapshot
 from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
 settings.DCM_AI_POLICY_ENABLED = True
 settings.DCM_AI_POLICY_GROUP_ONLY = True
 settings.DCM_AI_POLICY_APP_ID = settings.DCM_BILLING_APP = 'synthetic-app'
 settings.DCM_AI_POLICY_ENVIRONMENT = 'test'
 settings.DCM_BILLING_PLAN_FEATURES = None
 settings.DCM_AI_USAGE_SETTLEMENT_HOOK = lambda *_: None
 settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda actor, scope: scope == 'project'
 settings.DCM_AI_POLICY_SOURCES = {'api': {'driver': 'openai_api', 'credential_setting': 'SYNTHETIC_KEY'}}
 settings.SYNTHETIC_KEY = 'synthetic-credential'
 settings.DCM_ASSISTANT_CATALOGUE = [{'provider': 'openai', 'family': 'sol', 'efforts': ['low']}]
 settings.DCM_ASSISTANT_MASKING_CONTRACT = 'modes'
 settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, 'synthetic-app', 'test', {
  'completion': WorkloadMasking(ready=True, mode='standard', exclusions_reviewed=True, routes=('openai_api',))})
 monkeypatch.setattr('django_core_micha.ai_policy.resolver.find_spec', lambda _: object())
 family = {'provider': 'openai', 'family': 'sol', 'source_id': 'api', 'model_id': 'm',
           'capabilities': ['chat', 'completion'], 'efforts': ['low']}
 group = {'allowed': {'api': ['m']}, 'standard': {'source_id': 'api', 'model_id': 'm'},
          'masking': {'api': {'route': 'openai_api', 'mode': 'standard'}},
          'claude_subscription': False, 'families': [family], 'verified_execution': []}
 policy = {'app_id': 'synthetic-app', 'environment': 'test', 'revision': 1,
           'allowed': {'api': ['m']}, 'standard': group['standard'], 'default_family': {'provider': 'openai', 'family': 'sol'}, 'families': [family],
           'access': {'contract_version': 1, **{name: deepcopy(group) for name in ('user', 'privileged', 'operator')}}}
 apply_policy(policy)
 monkeypatch.setattr('django_core_micha.ai_policy.group_selection.refresh_policy', lambda: None)
 def store(scope, key, payload, revision=1, revoked=False):
  return store_billing_snapshot(app='synthetic-app', scope_type=scope, scope_key=key,
                                revision=revision, revoked=revoked, payload=payload)
 store('group', 'user', {})
 store('account', str(user.pk), {'group': 'user'})
 return policy, store, protected_setup


def completion_choice(user):
 from django_core_micha.ai_policy.group_selection import group_entries
 from django_core_micha.assistant.catalogue import entries
 rows = group_entries(user, project='project', workload='completion', rows=entries())
 assert len(rows) == 1
 return rows[0]


@pytest.mark.parametrize('purpose', ['completion', 'qda', 'translation'])
def test_group_completion_real_policy_masks_and_rechecks_boundary(group_completion, user, monkeypatch, purpose):
 from django_core_micha.assistant import completion
 from django_core_micha.assistant.disclosure import ProtectedPayload
 from django_core_micha.assistant.drivers.base import DriverError, disclosure_client
 from django_core_micha.assistant.group_chat_selection import public
 policy, store, protection = group_completion
 row = completion_choice(user)
 assert set(public(row)) == {'id', 'policy_revision', 'provider', 'family', 'label', 'route_label', 'efforts'}
 calls, state = [], {'consent': True, 'change': None}
 class Driver:
  async def stream(self, **kwargs):
   if state['change'] == 'consent': state['consent'] = False
   if state['change'] == 'capability':
    from django.conf import settings
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
   if state['change'] == 'membership':
    await __import__('asgiref.sync', fromlist=['sync_to_async']).sync_to_async(store)(
     'account', str(user.pk), {}, revision=2, revoked=True)
   client = Mock()
   await disclosure_client(client, kwargs.get('disclosure'), kwargs['authorize'], None)
   client.with_options.assert_called_once_with(max_retries=0)
   calls.append(kwargs)
   yield {'type': 'delta', 'text': 'ok'}
   yield {'type': 'usage', 'usage': {'input_tokens': 2, 'output_tokens': 1}}
 monkeypatch.setattr(completion, '_make_driver', lambda *_: Driver())
 def run():
  return async_to_sync(completion.acomplete)(user, project='project', entry=row['entry_id'],
   policy_revision=1, effort='low', purpose=purpose, dispatch_check=lambda: state['consent'],
   prompt=ProtectedPayload('test-source', 'release', 'v1', {'date': 'synthetic private date'}))
 assert run().text == 'ok'
 assert 'synthetic private date' not in str(calls[0]['messages'])
 assert calls[0]['source_id'] == 'api'
 for change in ('consent', 'capability', 'membership'):
  state['change'] = change
  with pytest.raises(DriverError): run()
  assert len(calls) == 1
  state['consent'] = True
  if change == 'capability':
   from django.conf import settings
   from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
   settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, 'synthetic-app', 'test', {
    'completion': WorkloadMasking(ready=True, mode='standard', exclusions_reviewed=True, routes=('openai_api',))})


def test_group_completion_rejects_stale_revision_source_subscription_and_project(group_completion, user, monkeypatch):
 from copy import deepcopy
 from django_core_micha.ai_policy.policy import apply_policy
 from django_core_micha.assistant import completion
 from django_core_micha.assistant.drivers.base import DriverError
 policy, store, _ = group_completion
 row = completion_choice(user)
 calls = []
 class Driver:
  async def stream(self, **kwargs):
   calls.append(kwargs)
   yield {'type': 'delta', 'text': 'ok'}
   yield {'type': 'usage', 'usage': {'input_tokens': 2, 'output_tokens': 1}}
 monkeypatch.setattr(completion, '_make_driver', lambda *_: Driver())
 def run(**extra):
  args = dict(project='project', entry=row['entry_id'], policy_revision=1, effort='low',
              prompt='synthetic', dispatch_check=lambda: True)
  args.update(extra)
  return async_to_sync(completion.acomplete)(user, **args)
 for kwargs in ({'source': 'api'}, {'driver': 'claude_cli'}, {'project': 'other'}):
  with pytest.raises(DriverError): run(**kwargs)
 store('account', str(user.pk), {'group': 'user'}, revision=2)
 with pytest.raises(DriverError): run()
 fresh = completion_choice(user)
 assert fresh['entry_id'] != row['entry_id']
 revised = deepcopy(policy)
 revised['revision'] = 2
 apply_policy(revised)
 with pytest.raises(DriverError): run(entry=fresh['entry_id'])
 latest = completion_choice(user)
 assert latest['entry_id'] != fresh['entry_id']
 assert calls == []
 assert run(entry=latest['entry_id'], policy_revision=2).text == 'ok'
 assert len(calls) == 1


@pytest.mark.parametrize('kind', ['openai', 'anthropic'])
def test_api_driver_denies_revoked_completion_before_request(monkeypatch, kind):
 from django_core_micha.assistant.drivers import anthropic_api, base, openai_api
 from django_core_micha.assistant.tests.test_lookup_authorization import Provider
 for module in (base, openai_api):
  monkeypatch.setattr(module, '_reserve', lambda *_: None)
  monkeypatch.setattr(module, 'release_unstarted', lambda *_: None)
 client = Provider()
 driver = openai_api.OpenAIDriver(client) if kind == 'openai' else anthropic_api.AnthropicDriver(client)
 async def collect():
  return [event async for event in driver.stream(model='test', messages=[], tools=[],
    user=Mock(pk=1), chat=None, authorize=AsyncMock(return_value=False))]
 with pytest.raises(base.DriverError, match='access_lost'):
  async_to_sync(collect)()
 assert client.requests == []


@pytest.mark.parametrize('enabled', [False, True])
def test_managed_completion_keeps_billing_denials(group_completion, user, settings, monkeypatch, enabled):
 from django_core_micha.assistant import completion
 from django_core_micha.assistant.drivers.base import DriverError
 from django_core_micha.ai_policy.group_selection import group_entries
 from django_core_micha.assistant.catalogue import entries
 settings.DCM_AI_POLICY_GROUP_ONLY = enabled
 settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: ['chat']
 row = completion_choice(user)
 factory = Mock()
 monkeypatch.setattr(completion, '_make_driver', factory)
 settings.DCM_AI_USAGE_SETTLEMENT_HOOK = None
 with pytest.raises(DriverError, match='accounting_unavailable'):
  async_to_sync(completion.acomplete)(user, project='project', entry=row['entry_id'],
   policy_revision=1, effort='low', prompt='synthetic', dispatch_check=lambda: True)
 factory.assert_not_called()
 settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: None
 assert group_entries(user, project='project', workload='completion', rows=entries()) == []


def test_group_completion_refuses_unsupported_context(group_completion, user):
 from django_core_micha.ai_policy.policy import apply_policy
 from django_core_micha.ai_policy.group_selection import group_entries
 from django_core_micha.assistant.catalogue import entries
 policy, _, _ = group_completion
 assert completion_choice(user)
 policy['revision'] = 2
 policy['access']['user']['masking']['api']['mode'] = 'context'
 apply_policy(policy)
 assert group_entries(user, project='project', workload='completion', rows=entries()) == []


from django_core_micha.assistant.tests.test_protected_provider_disclosure import protected_setup  # noqa: F401
