"""Whether people pay for AI is the app's own declaration, ``DCM_AI_PAID``; the catalogue does not decide it.

A paid app: a person of the group ``user`` pays every call with tokens and has what they bought. A free app:
everybody has all declared features and full access up to the group's monthly cap, and nothing is on offer.
"""
from django.conf import settings


def ai_paid():
    """Unset is free. A value that is not a bool fails the system check and counts as paid: nothing is given away."""
    return getattr(settings, "DCM_AI_PAID", False) is not False
