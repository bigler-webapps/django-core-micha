import asyncio
import json
from types import SimpleNamespace
import pytest
from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import mcp_service, masking
from django_core_micha.assistant.hooks import ToolSpec, _validate_tool_registry

PROFILE = MaskingProfile('context', 1, 1, {'email': False}, True)
class Detector:
    calls = []
    async def detect(self, text, types):
        self.calls.append(text)
        import re
        spans = [{'start': m.start(), 'end': m.end(), 'type': 'email'} for m in re.finditer('private', text)]
        return {'schema': 1, 'spans': spans}
class Disclosure:
    active = False
    async def prepare(self, value): return value

def tool(paths=()):
    return ToolSpec('tool', 'label', 'description', {}, lambda: None, static_text=paths, effect='read')

@pytest.fixture
def setup(settings, monkeypatch):
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {'category': {}}
    monkeypatch.setattr(mcp_service.disclosure_module, '_profile', lambda _: (SimpleNamespace(fields={}), PROFILE))
    monkeypatch.setattr(masking, 'MaskingDetector', Detector)
    Detector.calls = []

def run(value, spec=None):
    return asyncio.run(mcp_service._mask_egress(value, Disclosure(), spec))

def test_json_and_non_json(setup):
    assert json.loads(run('{"key": "private"}')) == {'key': '[MASKED]'}
    assert run('private text') == '[MASKED] text'

def test_tool_paths_are_scoped(setup):
    value = '{"text": "private", "other": "private"}'
    result = json.loads(run(value, tool((('text',),))))
    assert result == {'text': 'private', 'other': '[MASKED]'}
    assert Detector.calls == ['other\nprivate']
    assert json.loads(run(value, tool())) == {'text': '[MASKED]', 'other': '[MASKED]'}

def test_duplicate_json_keys_are_masked_as_plain_text(setup):
    value = '{"outer": {"item": "private", "item": 2}}'
    assert run(value) == '{"outer": {"item": "[MASKED]", "item": 2}}'
    assert Detector.calls == [value]

def test_configured_field_type_takes_precedence(setup, monkeypatch):
    monkeypatch.setattr(mcp_service.disclosure_module, '_profile',
                        lambda _: (SimpleNamespace(fields={('text',): 'email'}), PROFILE))
    assert json.loads(run('{"text": "ordinary"}', tool((('text',),)))) == {'text': '[MASKED]'}

def test_invoke_uses_only_selected_tool_paths(setup, monkeypatch):
    selected = tool((('text',),))
    other = tool((('other',),))
    connection = SimpleNamespace(project_id='project', pk=1, group_ids=[], object_grants={}, effects=['read'])
    monkeypatch.setattr(mcp_service, '_connection_and_user', lambda *_: (connection, object()))
    monkeypatch.setattr(mcp_service, '_current_action',
                        lambda _c, _u, name: {'tool': selected if name == 'selected' else other, 'group_ids': []})
    monkeypatch.setattr(mcp_service, '_action_context', lambda *_: object())
    monkeypatch.setattr(mcp_service, 'DisclosureSession', lambda *_: Disclosure())
    async def invoke(*args, **kwargs):
        return {'text': 'private', 'other': 'private'}, []
    monkeypatch.setattr(mcp_service, 'invoke_tool', invoke)
    content, _ = asyncio.run(mcp_service.invoke_mcp_action(1, 1, 'selected', {}))
    assert json.loads(content) == {'text': 'private', 'other': '[MASKED]'}

@pytest.mark.parametrize('paths', ['text', [('text', '')], ['text'], [()]])
def test_invalid_paths_rejected(paths):
    with pytest.raises(ValueError, match='invalid_tool_registry'):
        _validate_tool_registry([tool(paths)])


def test_documentation_examples_use_real_api():
    import re
    from pathlib import Path
    from django.test import override_settings
    text = (Path(__file__).resolve().parents[1] / 'docs/design/assistant-masking.md').read_text(encoding='utf-8')
    section = text.split('## Standard and Context modes', 1)[1].split('\n## ', 1)[0]
    examples = re.findall(r'```python\n(# doc-example\n.*?)```', section, re.S)
    assert examples
    for example in examples:
        namespace = {}
        # The examples assign to django.conf.settings: keep them from leaking into other tests.
        with override_settings():
            exec(example, namespace)
        assert namespace['report']['ready'] is True
