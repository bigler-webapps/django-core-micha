import asyncio
import pytest
from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import masking_selected
from django_core_micha.assistant.masking_detector import MaskingError
from django_core_micha.assistant.masking_selected import mask_selected

PROFILE = MaskingProfile('context', 1, 1, {'email': False}, True)

class Detector:
    def __init__(self, terms=(), failure=False, cross=False, span_type='email'):
        self.calls, self.terms, self.failure, self.cross = [], terms, failure, cross
        self.span_type = span_type
    async def detect(self, text, types):
        self.calls.append(text)
        if self.failure:
            raise RuntimeError()
        spans = []
        for term in self.terms:
            start = text.find(term)
            if start >= 0:
                spans.append({'start': start, 'end': start + len(term), 'type': self.span_type})
        if self.cross and '\n' in text:
            i = text.index('\n')
            spans.append({'start': i - 1, 'end': i + 2, 'type': 'email'})
        return {'schema': 1, 'spans': spans}

def every_string(value):
    """Rules that select every string of a root string, a list or a flat object as free text."""
    if isinstance(value, str):
        return {(): 'free_text'}
    if isinstance(value, list):
        return {('*',): 'free_text'}
    return {(key,): 'free_text' for key in value}

def run(value, detector, rules=None, profile=PROFILE):
    return asyncio.run(mask_selected(value, profile, rules=every_string(value) if rules is None else rules,
                                     detector=detector))

def test_batch_maps_unicode_values_and_never_sends_keys():
    d = Detector(('secretkey', 'Éva', 'Bob'))
    result, _ = run({'secretkey': 'before Éva after', 'other': 'Bob lives'}, d)
    # Keys are structure: they are neither masked nor sent to the detector.
    assert result == {'secretkey': 'before [MASKED] after', 'other': '[MASKED] lives'}
    assert d.calls == ['before Éva after\nBob lives']

@pytest.mark.parametrize('value', [
    ['Anna Muster', 'Bob Beispiel', 'ok'],
    {'first': 'Anna Muster', 'second': 'Bob Beispiel', 'third': 'ok'},
])
def test_adjacent_names_match_individual_detection(value, monkeypatch):
    monkeypatch.setattr(masking_selected.secrets, 'token_hex', lambda _: 'fixed')
    profile = MaskingProfile('context', 1, 1, {'person_name': True}, True)
    terms = ('Anna Muster', 'Bob Beispiel')
    def mask(item, detector):
        return asyncio.run(mask_selected(item, profile, rules=every_string(item), detector=detector))[0]

    detector = Detector(terms, span_type='person_name')
    result = mask(value, detector)
    assert len(detector.calls) == 1
    individual = lambda item: mask(item, Detector(terms, span_type='person_name'))
    expected = ({key: individual(item) for key, item in value.items()}
                if isinstance(value, dict) else [individual(item) for item in value])
    assert result == expected
    assert all(name not in str(result) for name in terms)

def test_separator_span_clipped():
    d = Detector(cross=True)
    assert run(['abc', 'def'], d)[0] == ['ab[MASKED]', '[MASKED]ef']

def test_chunking_and_budget(monkeypatch):
    from django_core_micha.assistant import masking
    monkeypatch.setattr(masking, 'DETECTOR_CHUNK_CHARS', 200)
    monkeypatch.setattr(masking, 'DETECTOR_TOTAL_TIMEOUT', 1)
    d = Detector(('target',))
    result, _ = run(['x' * 195 + 'target', 'y' * 220], d)
    assert result[0].endswith('[MASKED]') and len(d.calls) > 1
    times = iter([0, 0, 2])
    monkeypatch.setattr(masking, 'monotonic', lambda: next(times))
    with pytest.raises(MaskingError, match='masking_unavailable'):
        run(['x' * 200, 'y' * 200], Detector())

def test_failure_is_closed_and_single_request_unchanged():
    with pytest.raises(MaskingError, match='masking_unavailable'):
        run(['one', 'two'], Detector(failure=True))
    d = Detector()
    assert run('single', d)[0] == 'single'
    assert d.calls == ['single']

def test_uuid_exclusion():
    value = '550e8400-e29b-41d4-a716-446655440000'
    d = Detector()
    assert run([value, 'id ' + value], d)[0] == [value, 'id ' + value]
    assert d.calls == ['id ' + value]

def test_uuid_still_receives_pattern_masking():
    value = '550e8400-e29b-41da-4111-111111111111'
    profile = MaskingProfile('context', 1, 1, {'card_number': False}, True)
    detector = Detector()
    result, _ = run(value, detector, profile=profile)
    assert result == '550e8400-e29b-41da-[MASKED]'
    assert detector.calls == []

def test_aggregate_bounds_fail_before_detector():
    parts = ['a' * 8192, 'b' * 8192]
    assert all(len(part) <= 16384 and len(part.encode('utf-8')) <= 65536 for part in parts)
    detector = Detector()
    with pytest.raises(MaskingError, match='masking_unavailable'):
        run(parts, detector)
    assert detector.calls == []

def test_four_byte_character_boundary(monkeypatch):
    # The UTF-8 byte bound coincides with the character bound.
    async def detect_once(client, text, types):
        return (await client.detect(text, types))['spans']
    monkeypatch.setattr(masking_selected, '_detect_spans', detect_once)
    parts = ['😀' * 8192, '😀' * 8191]
    detector = Detector()
    assert run(parts, detector)[0] == parts
    assert len(detector.calls) == 1
    assert len(detector.calls[0]) == 16384
    assert len(detector.calls[0].encode('utf-8')) == 65533

    detector = Detector()
    with pytest.raises(MaskingError, match='masking_unavailable'):
        run([parts[0], parts[1] + '😀'], detector)
    assert detector.calls == []
