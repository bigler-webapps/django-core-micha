"""Settings that DCM-CHAT-47 removed fail loudly: when one is still set, the system check names it."""
import pytest
from django.test import override_settings

from django_core_micha.ai_policy.checks import removed_settings_check

REMOVED_BY_CHAT_47 = (
    "DCM_ASSISTANT_SHARED_SCOPE",
    "DCM_ASSISTANT_MASKING_CONTRACT",
    "DCM_ASSISTANT_EXECUTION_POLICY",
    "DCM_ASSISTANT_EXECUTION_PRICING",
    "DCM_ASSISTANT_OPERATOR_ROUTE",
    "DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS",
    "DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT",
    "DCM_ASSISTANT_PROTECTED_DERIVED_TEXT",
    "DCM_ASSISTANT_PROTECTED_TOOL_POLICY",
    "DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE",
    "DCM_ASSISTANT_SETTINGS_ADMIN",
)


@pytest.mark.parametrize("name", REMOVED_BY_CHAT_47)
def test_a_removed_setting_that_is_set_is_an_error_naming_it(name):
    with override_settings(**{name: "anything"}):
        errors = removed_settings_check(None)
    assert [error.id for error in errors] == ["dcm_ai_policy.E001"]
    assert name in errors[0].msg and "DCM-CHAT-47" in errors[0].msg


def test_every_removed_setting_set_together_gives_one_error_each():
    with override_settings(**{name: None for name in REMOVED_BY_CHAT_47}):
        errors = removed_settings_check(None)
    assert len(errors) == len(REMOVED_BY_CHAT_47)
    assert all(any(name in error.msg for error in errors) for name in REMOVED_BY_CHAT_47)


def test_nothing_is_reported_when_none_of_them_is_set():
    assert removed_settings_check(None) == []


def test_the_masking_settings_are_not_read_any_more():
    # The detector bounds are constants now: the former settings change nothing, they only fail the check.
    import asyncio

    from django_core_micha.ai_policy.masking import MaskingProfile
    from django_core_micha.assistant import masking
    from django_core_micha.assistant.masking_selected import mask_selected

    class Detector:
        def __init__(self):
            self.sizes = []

        async def detect(self, text, types):
            self.sizes.append(len(text))
            return {"schema": 1, "spans": []}

    profile = MaskingProfile("context", 1, 1, {"email": False}, True)
    text = "abcd " * 565  # 2825 characters: one request each for the 1200-character constant, with the 100-character overlap
    detector = Detector()
    with override_settings(DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS=5, DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT=1):
        masked, _ = asyncio.run(mask_selected(text, profile, rules={(): "free_text"}, detector=detector))
    assert masked == text
    assert detector.sizes == [1200, 1200, 625]
    assert (masking.DETECTOR_CHUNK_CHARS, masking.DETECTOR_TOTAL_TIMEOUT) == (1200, 30)
