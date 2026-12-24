"""The `DCM_OFFLINE_SAVING` setting (DCM-PWA-1).

`None` (never set) keeps the app's own worker, `True` delivers the offline worker,
`False` delivers the worker that removes what was saved. The setting is set to
`False` to switch off, never removed: an unset setting delivers the plain worker,
which does not remove anything from a device that already saved the app. Any other
value (for example the string "false" read from the environment) counts as `False`
and is reported by the system check `dcm_offline.E001`: a mistyped switch-off must
never leave saving on.
"""

from __future__ import annotations

from django.conf import settings

SETTING_NAME = "DCM_OFFLINE_SAVING"


def setting_problem() -> str | None:
    """Return a message when the setting holds something other than None, True or False."""
    value = getattr(settings, SETTING_NAME, None)
    if value is None or isinstance(value, bool):
        return None
    return (
        f"{SETTING_NAME} must be None, True or False, not {type(value).__name__}; "
        "it is treated as False (saving off)."
    )


def offline_saving() -> bool | None:
    """The setting as `None`, `True` or `False`; an invalid value counts as `False`."""
    if setting_problem():
        return False
    return getattr(settings, SETTING_NAME, None)
