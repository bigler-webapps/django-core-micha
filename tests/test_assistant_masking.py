import asyncio
import pytest
from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant.masking import mask_value, MaskingError


def run(value, profile, **kwargs):
    return asyncio.run(mask_value(value, profile, **kwargs))


def baseline():
    return MaskingProfile("baseline", 1, 1, {k: False for k in ("birth_date", "iban", "bank_account_number", "card_number")}, False)


def test_typed_nested_aliases_and_operational_values():
    value = {"rows": [{"date": "secret date", "bank_iban": "synthetic", "booking_date": "2026-01-01", "amount": 45}],
             "metadata": {"name": "title"}, "bank_name": "bank", "birthdate_id": "id"}
    masked, mapping = run(value, baseline(), fields={("rows", "*", "date"): "birth_date"})
    assert masked["rows"][0] == {"date": "[MASKED]", "bank_iban": "[MASKED]", "booking_date": "2026-01-01", "amount": 45}
    assert masked["metadata"]["name"] == "title" and masked["bank_name"] == "bank" and masked["birthdate_id"] == "id"
    assert not mapping
    for alias in ("birthday", "birthday_date", "dateOfBirth", "Geburtstag", "Geburtsdatum"):
        assert run({alias: {"nested": "sensitive"}}, baseline())[0][alias] == "[MASKED]"


def test_lexical_and_explicit_override():
    masked, _ = run({"text": "birthday: 01.02.2000; date 01.02.2000", "iban": "keep"}, baseline(), fields={("iban",): "currency"})
    assert "birthday: 01.02.2000" not in masked["text"] and "date 01.02.2000" in masked["text"]
    assert masked["iban"] == "keep"


def test_detector_restoration_overlaps_and_failure():
    profile = MaskingProfile("context", 2, 1, {"person_name": True, "address": False}, True)
    class Detector:
        async def detect(self, text, types):
            return {"schema": 1, "spans": [{"start": 0, "end": 3, "type": "person_name"}]}
    masked, mapping = run("Eva lives here", profile, detector=Detector())
    assert len(mapping) == 1 and mapping[masked.split()[0]] == "Eva"
    class Overlap:
        async def detect(self, text, types):
            return {"schema": 1, "spans": [{"start": 0, "end": 3, "type": "person_name"}, {"start": 2, "end": 5, "type": "address"}]}
    masked, mapping = run("Eva lives here", profile, detector=Overlap())
    assert masked.startswith("[MASKED]") and not mapping
    class Bad:
        async def detect(self, text, types): raise RuntimeError("sensitive")
    with pytest.raises(MaskingError, match="masking_unavailable"):
        run("Eva", profile, detector=Bad())


def test_card_dynamic_keys_and_collision():
    masked, _ = run({"Visa 4111 1111 1111 1111": "safe", "text": "Visa 4111 1111 1111 1111"}, baseline())
    assert "4111" not in str(masked)
    assert masked["text"] == "Visa [MASKED]"
    assert "4111 1111 1111 1112" in run("4111 1111 1111 1112", baseline())[0]
    with pytest.raises(MaskingError):
        run({"4111 1111 1111 1111": 1, "5555 5555 5555 4444": 2}, baseline())


def test_context_key_names_are_not_restorable():
    profile = MaskingProfile("context", 1, 1, {"person_name": True}, True)
    class Detector:
        async def detect(self, text, types):
            start = text.find("Synthetic Person")
            spans = [{"start": start, "end": start + len("Synthetic Person"), "type": "person_name"}] if start >= 0 else []
            return {"schema": 1, "spans": spans}
    masked, names = run({"Synthetic Person": "safe"}, profile, detector=Detector())
    assert masked == {"[MASKED]": "safe"} and names == {}


def test_same_fields_distinguish_individual_and_organisation_payees():
    profile = MaskingProfile("context", 1, 1, {"person_name": False, "address": False, "iban": False}, True)
    class Detector:
        async def detect(self, text, types):
            return {"schema": 1, "spans": []}

    row = {"beneficiary_name": "Synthetic Name", "beneficiary_address": "Synthetic Square", "bank_iban": "opaque"}
    personal = {("beneficiary_name",): "person_name", ("beneficiary_address",): "address"}
    individual, _ = run(row, profile, fields=personal, detector=Detector())
    organisation, _ = run(row, profile, detector=Detector())
    assert individual == dict.fromkeys(row, "[MASKED]")
    assert organisation == {**row, "bank_iban": "[MASKED]"}


def test_invalid_structured_values_and_operational_scalars_fail_closed():
    with pytest.raises(MaskingError):
        run({"amount": {"raw": "secret"}}, baseline(), fields={("amount",): "amount"})
    with pytest.raises(MaskingError):
        run({"data": float("nan")}, baseline())


def test_detector_transport_validation(settings, monkeypatch):
    import json
    from django_core_micha.assistant import masking_detector as module
    settings.DCM_ASSISTANT_MASKING_DETECTOR_URL = "http://localhost:1234"
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL = "synthetic"
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def geturl(self): return "http://localhost:1234/v1/detect"
        def read(self, limit): return self.data
    class Opener:
        def open(self, request, timeout):
            assert request.full_url == "http://localhost:1234/v1/detect" and request.get_method() == "POST"
            assert request.get_header("Authorization") == "Bearer synthetic"
            assert json.loads(request.data) == {"schema": 1, "text": "safe", "types": ["person_name"]}
            return response
    response = Response()
    monkeypatch.setattr(module.urllib.request, "build_opener", lambda *args: Opener())
    detector = module.MaskingDetector()
    response.data = json.dumps({"schema": 1, "spans": []}).encode()
    assert detector._detect("safe", ["person_name"])["spans"] == []
    for data in (b"{}", b"not json", b"x" * 131073,
                 b'{"schema":1,"spans":[{"start":0,"end":99,"type":"person_name"}]}'):
        response.data = data
        with pytest.raises(MaskingError): detector._detect("safe", ["person_name"])
    response.data = b'{"schema":1,"spans":[]}'
    response.status = 302
    with pytest.raises(MaskingError): detector._detect("safe", ["person_name"])
    response.status = 500
    with pytest.raises(MaskingError): detector._detect("safe", ["person_name"])
    response.status = 200
    for text, types in (("", ["person_name"]), ("x" * 16385, ["person_name"]),
                        ("safe", ["unsupported"]), ("safe", ["person_name", "person_name"])):
        with pytest.raises(MaskingError): detector._detect(text, types)
    settings.DCM_ASSISTANT_MASKING_DETECTOR_TIMEOUT = float("nan")
    with pytest.raises(MaskingError): detector._detect("safe", ["person_name"])
