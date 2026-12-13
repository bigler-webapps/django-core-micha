"""Trusted application selection of the assistant masking contract."""
from django.conf import settings

LEGACY = "legacy"
FIELD_SELECTION = "field_selection"
MODES = "modes"


def selection_contract(value):
    return value in (FIELD_SELECTION, MODES)


def masking_contract():
    value = getattr(settings, "DCM_ASSISTANT_MASKING_CONTRACT", LEGACY)
    if value not in (LEGACY, FIELD_SELECTION, MODES):
        raise ValueError("invalid_masking_contract")
    return value
