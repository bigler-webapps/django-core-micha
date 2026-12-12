"""Trusted application selection of the assistant masking contract."""
from django.conf import settings

LEGACY = "legacy"
FIELD_SELECTION = "field_selection"


def masking_contract():
    value = getattr(settings, "DCM_ASSISTANT_MASKING_CONTRACT", LEGACY)
    if value not in (LEGACY, FIELD_SELECTION):
        raise ValueError("invalid_masking_contract")
    return value
