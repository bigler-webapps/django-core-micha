"""The two built-in masking profiles.

Masking is declared in the core, not delivered by BCO. ``baseline`` masks the structured identifiers;
``context`` includes ``baseline`` and also masks personal context, with person names restorable for
authorised names. Every type maps to its ``restorable`` flag.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class MaskingProfile:
    id: str
    revision: int
    version: int
    types: dict[str, bool]
    requires_detector: bool


BASE = {"birth_date", "iban", "bank_account_number", "card_number"}
CONTEXT = {"person_name", "address", "phone", "email"}

_BASELINE_TYPES = {kind: False for kind in BASE}
_CONTEXT_TYPES = {**_BASELINE_TYPES, **{kind: kind == "person_name" for kind in CONTEXT}}

_PROFILES = {
    "baseline": MaskingProfile("baseline", 1, 1, _BASELINE_TYPES, False),
    "context": MaskingProfile("context", 1, 1, _CONTEXT_TYPES, True),
}


def get_masking_profile(profile_id):
    """The built-in profile with this id, or ``None`` for any other id."""
    profile = _PROFILES.get(profile_id) if isinstance(profile_id, str) else None
    if profile is None:
        return None
    return MaskingProfile(profile.id, profile.revision, profile.version, dict(profile.types),
                          profile.requires_detector)
