"""Regression coverage for MCP discovery, consent, transport and live grants."""
import base64
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from rest_framework.test import APIClient

from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.models import MCPAccessToken, MCPAuthorizationCode, MCPConnection
from .mcp_test_support import (
    CONSENT_URL, RESOURCE, authorize_and_issue_token, catalogue, oauth_request,
)
from .test_mcp_actions import issue, mcp_request

pytestmark = pytest.mark.django_db(transaction=True)


def test_root_discovery_and_bearer_challenge(mcp_setup, settings):
    client = APIClient()
    assert client.get('/.well-known/oauth-authorization-server/api/', secure=True).json()['authorization_endpoint'] == CONSENT_URL
    assert client.get('/.well-known/oauth-protected-resource/api/mcp/', secure=True).json()['resource'] == RESOURCE
    assert client.get('/.well-known/oauth-protected-resource/other/', secure=True).status_code == 404
    assert client.get('/api/.well-known/oauth-authorization-server/', secure=True).status_code == 404
    response = client.post('/api/mcp/', {}, format='json', secure=True)
    assert response['WWW-Authenticate'] == 'Bearer resource_metadata="https://staging.example.test/.well-known/oauth-protected-resource/api/mcp/"'
    for bad in ('', 'http://staging.example.test/consent/', 'https://other.example.test/consent/', 'https://staging.example.test:444/consent/'):
        settings.DCM_ASSISTANT_MCP_CONSENT_URL = bad
        assert client.get('/.well-known/oauth-authorization-server/api/', secure=True).status_code == 503


@pytest.mark.parametrize('method,path', [
    ('get', '/.well-known/oauth-authorization-server/api/'),
    ('get', '/.well-known/oauth-protected-resource/api/mcp/'),
    ('post', '/api/mcp/'), ('get', '/api/mcp/authorize/'),
    ('post', '/api/mcp/authorize/'), ('post', '/api/mcp/token/'),
    ('get', '/api/mcp/connections/'),
    ('post', '/api/mcp/connections/00000000-0000-0000-0000-000000000001/revoke/'),
])
def test_every_endpoint_rejects_http(mcp_setup, method, path):
    assert getattr(APIClient(), method)(path).status_code == 426


def test_form_approval_and_denial_redirect_directly(mcp_setup):
    from django.middleware.csrf import _get_new_csrf_string
    signed_in_client = APIClient(enforce_csrf_checks=True)
    signed_in_client.force_login(mcp_setup["user"])
    params = {**oauth_request(), 'project_id': 'project-a', 'group_ids': ['records', 'restricted'], 'approved': 'true'}
    assert signed_in_client.post('/api/mcp/authorize/', urlencode(params, doseq=True),
                                 content_type='application/x-www-form-urlencoded', secure=True,
                                 HTTP_REFERER='https://testserver/').status_code == 403
    csrf = _get_new_csrf_string()
    signed_in_client.cookies['csrftoken'] = csrf
    signed_in_client.defaults['HTTP_X_CSRFTOKEN'] = csrf
    signed_in_client.defaults['HTTP_REFERER'] = 'https://testserver/'
    response = signed_in_client.post('/api/mcp/authorize/', urlencode(params, doseq=True),
                                     content_type='application/x-www-form-urlencoded', secure=True)
    assert response.status_code == 302
    assert set(parse_qs(urlsplit(response['Location']).query)) == {'code', 'state'}
    assert MCPConnection.objects.get().group_ids == ['records', 'restricted']
    params['approved'] = 'false'
    denied = signed_in_client.post('/api/mcp/authorize/', urlencode(params, doseq=True),
                                   content_type='application/x-www-form-urlencoded', secure=True)
    assert parse_qs(urlsplit(denied['Location']).query)['error'] == ['access_denied']
    params['approved'] = 'yes'
    assert signed_in_client.post('/api/mcp/authorize/', urlencode(params, doseq=True),
                                  content_type='application/x-www-form-urlencoded', secure=True).status_code == 400


def test_initialize_and_digest_only_storage(mcp_setup):
    approval, issued, _ = authorize_and_issue_token(mcp_setup['user'], group_ids=['records'])
    code = parse_qs(urlsplit(approval['Location']).query)['code'][0]
    token = issued['token']
    from django_core_micha.assistant.mcp_actions import digest_credential
    for raw, stored in ((code, MCPAuthorizationCode.objects.get().code_digest),
                        (token, issued['token_row'].token_digest)):
        assert stored == digest_credential(raw)
        assert stored not in (raw, raw.encode().hex(), base64.b64encode(raw.encode()).decode(),
                              base64.urlsafe_b64encode(raw.encode()).decode())
    for model in (MCPConnection, MCPAuthorizationCode, MCPAccessToken):
        for row in model.objects.values():
            assert code not in str(row)
            assert token not in str(row)
    response = mcp_request(token, 'initialize', {'protocolVersion': '2025-03-26', 'clientInfo': {'name': 'test', 'version': '1'}, 'capabilities': {}})
    result = response.json()['result']
    assert result['protocolVersion'] == '2025-03-26'
    assert result['capabilities']['tools'] == {'listChanged': False}
    assert result['serverInfo']['name'] == 'django-core-micha'


def test_projection_and_existing_schema_change_require_new_consent(mcp_setup, settings):
    issued = issue(mcp_setup)
    tool = mcp_request(issued['token'], 'tools/list').json()['result']['tools'][0]
    assert (tool['title'], tool['description'], tool['inputSchema']) == ('Read Record', 'Reads app records', {'type': 'object'})
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec(t.name, t.label, t.description, {'type': 'object', 'properties': {'new': {'type': 'string'}}}, t.handler, effect=t.effect)
        if t.name == 'read_record' else t for t in settings.DCM_ASSISTANT_TOOL_REGISTRY
    ]
    assert mcp_request(issued['token'], 'tools/list').json()['result']['tools'] == []
    assert mcp_request(issued['token'], 'tools/call', {'name': 'read_record', 'arguments': {}}).json()['result']['isError']


def test_partial_group_revocation_during_execution_is_refused(mcp_setup, settings):
    def shared_catalogue(chat, user):
        groups = catalogue(chat, user)
        groups[1]['members'][0]['tools'].append('read_record')
        return groups
    settings.DCM_ASSISTANT_GROUP_CATALOGUE = shared_catalogue
    issued = issue(mcp_setup, ('records', 'restricted'))
    def revoke_group(*_args):
        MCPConnection.objects.filter(pk=issued['connection'].pk).update(group_ids=['records'])
        return 'should not escape', []
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec(t.name, t.label, t.description, t.input_schema, revoke_group if t.name == 'read_record' else t.handler, effect=t.effect)
        for t in settings.DCM_ASSISTANT_TOOL_REGISTRY
    ]
    response = mcp_request(issued['token'], 'tools/call', {'name': 'read_record', 'arguments': {'group_id': 'restricted'}})
    assert response.json()['result']['isError'] is True
    assert b'should not escape' not in response.content


def test_partial_group_revocation_before_handler_is_refused(mcp_setup, settings, monkeypatch):
    from django_core_micha.assistant import mcp_service
    def shared_catalogue(chat, user):
        groups = catalogue(chat, user)
        groups[1]['members'][0]['tools'].append('read_record')
        return groups
    settings.DCM_ASSISTANT_GROUP_CATALOGUE = shared_catalogue
    issued = issue(mcp_setup, ('records', 'restricted'))
    original = mcp_service._current_action
    calls = []
    def remove_after_validation(connection, user, name):
        action = original(connection, user, name)
        calls.append(1)
        if len(calls) == 1:
            MCPConnection.objects.filter(pk=connection.pk).update(group_ids=['records'])
        return action
    monkeypatch.setattr(mcp_service, '_current_action', remove_after_validation)
    response = mcp_request(issued['token'], 'tools/call', {'name': 'read_record', 'arguments': {'group_id': 'restricted'}})
    assert response.json()['result']['isError'] is True
    assert mcp_setup['calls'] == []
