import pytest

from django_core_micha.extraction.service import extract_document
from tests.test_extraction import _openai_client, _request


@pytest.mark.parametrize("option", ["managed_selection", "receipt_disclosure"])
def test_removed_options_fail_loudly_before_any_provider_call(option):
    client = _openai_client()
    with pytest.raises(TypeError, match=option):
        extract_document(_request(), provider="openai", api_key="key", model="model", user_id=None,
                         client=client, **{option: object()})
    assert client.responses.calls == []
