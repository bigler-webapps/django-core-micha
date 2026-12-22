import asyncio
import json
from types import SimpleNamespace
import pytest
from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import mcp_service, masking_selected
from django_core_micha.assistant.disclosure import FieldSelection
from django_core_micha.assistant.drivers.base import DriverError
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
    def mode(self): return 'standard'
    async def prepare(self, value): return value
    async def recheck(self): return None

def select(**content):
    """A selection of free-text fields by path name (`text` selects the path ('text',))."""
    return FieldSelection('category', content={(name,): kind for name, kind in content.items()})

def tool(*selections):
    return ToolSpec('tool', 'label', 'description', {}, lambda: None, masking=tuple(selections), effect='read')

@pytest.fixture
def setup(settings, monkeypatch):
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {'category': {}}
    monkeypatch.setattr(mcp_service.disclosure_module, '_profile', lambda _: (SimpleNamespace(fields={}), PROFILE))
    monkeypatch.setattr(masking_selected, 'MaskingDetector', Detector)
    Detector.calls = []

def run(value, spec=None):
    return asyncio.run(mcp_service._mask_egress(value, Disclosure(), spec))

def test_nothing_is_masked_or_detected_without_a_selection(setup):
    assert run('{"key": "private"}') == '{"key": "private"}'
    assert run('private text') == 'private text'
    assert run('{"key": "private"}', tool()) == '{"key": "private"}'
    assert Detector.calls == []

def test_json_and_non_json(setup):
    assert json.loads(run('{"key": "private"}', tool(select(key='free_text')))) == {'key': '[MASKED]'}
    assert run('private text', tool(FieldSelection('category', content={(): 'free_text'}))) == '[MASKED] text'

def test_tool_paths_are_scoped(setup):
    value = '{"text": "private", "other": "private"}'
    result = json.loads(run(value, tool(select(other='free_text'))))
    assert result == {'text': 'private', 'other': '[MASKED]'}
    assert Detector.calls == ['private']
    assert json.loads(run(value, tool())) == {'text': 'private', 'other': 'private'}
    assert Detector.calls == ['private']

def test_static_text_has_no_effect(setup):
    value = '{"text": "private", "other": "private"}'
    legacy = ToolSpec('tool', 'label', 'description', {}, lambda: None, static_text=(('text',),), effect='read')
    assert json.loads(run(value, legacy)) == {'text': 'private', 'other': 'private'}
    # A legacy marker used as a rule kind selects nothing either.
    assert json.loads(run(value, tool(select(text='static_text', other='amount')))) == {'text': 'private', 'other': 'private'}
    assert Detector.calls == []

def test_duplicate_json_keys_are_masked_as_plain_text(setup):
    value = '{"outer": {"item": "private", "item": 2}}'
    # The text is no structure (a duplicate key would lose an entry): only a rule on the whole text selects it.
    assert run(value, tool(FieldSelection('category', content={(): 'free_text'}))) == '{"outer": {"item": "[MASKED]", "item": 2}}'
    assert Detector.calls == [value]
    # A path rule cannot select inside it: refused, never skipped.
    with pytest.raises(DriverError, match='protected_content_unavailable'):
        run(value, tool(select(outer='free_text')))

def test_direct_type_masks_without_the_detector(setup):
    assert json.loads(run('{"text": "ordinary"}', tool(select(text='email')))) == {'text': '[MASKED]'}
    assert Detector.calls == []

def test_invoke_uses_only_selected_tool_paths(setup, monkeypatch):
    selected = tool(select(other='free_text'))
    other = tool(select(text='free_text'))
    connection = SimpleNamespace(project_id='project', pk=1, group_ids=[], object_grants={}, effects=['read'])
    monkeypatch.setattr(mcp_service, '_connection_and_user', lambda *_: (connection, object()))
    monkeypatch.setattr(mcp_service, '_current_action',
                        lambda _c, _u, name: {'tool': selected if name == 'selected' else other, 'group_ids': []})
    monkeypatch.setattr(mcp_service, '_action_context', lambda *_: object())
    monkeypatch.setattr(mcp_service, 'DisclosureSession', lambda *_, **__: Disclosure())
    async def invoke(*args, **kwargs):
        return {'text': 'private', 'other': 'private'}, []
    monkeypatch.setattr(mcp_service, 'invoke_tool', invoke)
    content, _ = asyncio.run(mcp_service.invoke_mcp_action(1, 1, 'selected', {}))
    assert json.loads(content) == {'text': 'private', 'other': '[MASKED]'}

@pytest.mark.parametrize('paths', ['text', [('text', '')], ['text'], [()]])
def test_invalid_paths_rejected(paths):
    with pytest.raises(ValueError, match='invalid_tool_registry'):
        _validate_tool_registry([ToolSpec('tool', 'label', 'description', {}, lambda: None, static_text=paths, effect='read')])


def test_documentation_examples_use_real_api():
    import re
    from pathlib import Path
    from django.test import override_settings
    text = (Path(__file__).resolve().parents[1] / 'docs/design/assistant-masking.md').read_text(encoding='utf-8')
    section = text.split('## Capability and routes', 1)[1].split('\n## ', 1)[0]
    examples = re.findall(r'```python\n(# doc-example\n.*?)```', section, re.S)
    assert len(examples) == 3
    for example in examples:
        namespace = {}
        # The examples assign to django.conf.settings: keep them from leaking into other tests.
        with override_settings():
            exec(example, namespace)
        assert namespace['report']['ready'] is True
