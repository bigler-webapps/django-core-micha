import asyncio
import pytest
from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant.masking import MaskingError, mask_value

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

def run(value, detector, fields=None):
    return asyncio.run(mask_value(value, PROFILE, detector=detector, fields=fields))

def test_batch_maps_key_and_unicode_values():
    d = Detector(('secretkey', 'Éva', 'Bob'))
    result, _ = run({'secretkey': 'before Éva after', 'other': 'Bob lives'}, d)
    assert result == {'[MASKED]': 'before [MASKED] after', 'other': '[MASKED] lives'}
    assert len(d.calls) == 1

@pytest.mark.parametrize('value', [
    ['Anna Muster', 'Bob Beispiel', 'ok'],
    {'first': 'Anna Muster', 'second': 'Bob Beispiel', 'third': 'ok'},
])
def test_adjacent_names_match_individual_detection(value, monkeypatch):
    monkeypatch.setattr('django_core_micha.assistant.masking.secrets.token_hex', lambda _: 'fixed')
    profile = MaskingProfile('context', 1, 1, {'person_name': True}, True)
    terms = ('Anna Muster', 'Bob Beispiel')
    def mask(item, detector):
        return asyncio.run(mask_value(item, profile, detector=detector))[0]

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

def test_chunking_and_budget(settings, monkeypatch):
    from django_core_micha.assistant import masking
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    settings.DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT = 1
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
    result, _ = asyncio.run(mask_value(value, profile, detector=detector))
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
    monkeypatch.setattr('django_core_micha.assistant.masking._detect_spans', detect_once)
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
