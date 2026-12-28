"""The stable notification-preference seam."""
from dataclasses import dataclass

from .models import (
    NotificationCategoryChannelPreference,
    NotificationChannelDefault,
    NotificationPreference,
)


def _resolve_channel_enabled(category, channel, *, get_override, get_default, get_legacy) -> bool:
    """The one place of the five precedence tiers (see ``is_channel_enabled``).

    The getters return the stored value or None and are called only when a higher tier
    did not decide, so a caller that reads from the database pays only for what it needs.
    """
    category_override = get_override()
    if category_override is not None:
        return bool(category_override)

    if (category, channel) in _DECLARED_ON:
        return True

    channel_default = get_default()
    if channel_default is not None:
        return bool(channel_default)

    if channel in {"email", "push"}:
        legacy_preference = get_legacy()
        if legacy_preference is not None:
            return bool(legacy_preference)

    if channel not in {"email", "push"}:
        return True
    return False


class PreferenceSnapshot:
    """One person's stored choices, read with three queries for any number of pairs."""

    def __init__(self, user):
        self._overrides = {
            (category, channel): enabled
            for category, channel, enabled in NotificationCategoryChannelPreference.objects.filter(
                user=user
            ).values_list("category", "channel", "enabled")
        }
        self._defaults = dict(
            NotificationChannelDefault.objects.filter(user=user).values_list("channel", "enabled")
        )
        self._legacy = (
            NotificationPreference.objects.filter(user=user)
            .values("email_opt_in", "push_opt_in")
            .first()
        )

    def override(self, category, channel):
        """The person's own choice for the pair, or None."""
        return self._overrides.get((category, channel))

    def is_enabled(self, category, channel) -> bool:
        return _resolve_channel_enabled(
            category,
            channel,
            get_override=lambda: self.override(category, channel),
            get_default=lambda: self._defaults.get(channel),
            get_legacy=lambda: None if self._legacy is None else self._legacy[f"{channel}_opt_in"],
        )


def is_channel_enabled(user, category, channel) -> bool:
    """Resolve a channel's enabled state through five precedence tiers.

    1. A per-(category, channel) ``NotificationCategoryChannelPreference`` override, if set:
       the person's own choice for this pair always wins.
    2. A pair the host application declared as on (``declare_channel_default``). This
       also holds for existing accounts whose legacy opt-in is False.
    3. A per-channel ``NotificationChannelDefault``, if the user (or a future preferences UI)
       has explicitly set one via ``NotificationChannelDefault.set_channel_default``.
    4. For email/push: the LIVE legacy ``NotificationPreference.email_opt_in``/``push_opt_in``
       boolean, if a preference row exists. This is deliberately live (not seeded once) so that
       the still-active ``NotificationPreferenceView`` endpoint keeps working for any user who
       has not yet been given an explicit channel default (i.e. everyone, until a preferences UI
       starts calling tier 3) — there is no one-time data migration seeding tier 3 from tier 4
       precisely to avoid freezing a stale snapshot ahead of future live legacy toggles.
    5. The hardcoded built-in default: email/push default False (opt-in), all other channels
       (chip/todo/popup) default True.
    """

    return _resolve_channel_enabled(
        category,
        channel,
        get_override=lambda: NotificationCategoryChannelPreference.objects.filter(
            user=user, category=category, channel=channel
        ).values_list("enabled", flat=True).first(),
        get_default=lambda: NotificationChannelDefault.objects.filter(
            user=user, channel=channel
        ).values_list("enabled", flat=True).first(),
        get_legacy=lambda: NotificationPreference.objects.filter(user=user).values_list(
            f"{channel}_opt_in", flat=True
        ).first(),
    )


_CHANNELS = {"email", "push", "chip", "todo", "popup"}
_EDITABLE_CHANNEL_PAIRS: dict[tuple[str, str], str] = {}


def _validate_pair(category: str, channel: str) -> None:
    if not isinstance(category, str) or not category or len(category) > 32:
        raise ValueError("Invalid category.")
    if channel not in _CHANNELS:
        raise ValueError("Invalid channel.")


def register_editable_channel_pair(category: str, channel: str, label_key: str) -> None:
    """Declare a pair offered by the host application, with its translation key."""
    _validate_pair(category, channel)
    if not isinstance(label_key, str) or not label_key:
        raise ValueError("A label key is required.")
    _EDITABLE_CHANNEL_PAIRS[(category, channel)] = label_key


def iter_editable_channel_pairs() -> dict[tuple[str, str], str]:
    """Return the declared pairs; no declarations means no editable pairs."""
    return dict(_EDITABLE_CHANNEL_PAIRS)


@dataclass(frozen=True)
class MailFooter:
    """Why a person gets the e-mails of a category, and where to switch them off."""

    settings_url: str
    reason_key: str | None = None


_DECLARED_ON: set[tuple[str, str]] = set()
_MAIL_FOOTERS: dict[str, MailFooter] = {}
_IMPORTANT_LEVEL: list[str] = []


def register_mail_footer(category: str, *, settings_url: str, reason_key: str | None = None) -> None:
    """Name the reason and the settings page shown under the e-mails of a category."""
    _validate_pair(category, "email")
    if not isinstance(settings_url, str) or not settings_url:
        raise ValueError("A settings URL is required.")
    _MAIL_FOOTERS[category] = MailFooter(settings_url=settings_url, reason_key=reason_key)


def get_mail_footer(category) -> MailFooter | None:
    return _MAIL_FOOTERS.get(category)


def declare_channel_default(
    category: str, channel: str, *, settings_url: str | None = None, reason_key: str | None = None,
) -> None:
    """Declare a pair as on unless the person switches it off.

    An e-mail pair must name the settings page, because every such mail says how to
    switch it off.
    """
    _validate_pair(category, channel)
    if channel == "email":
        register_mail_footer(category, settings_url=settings_url, reason_key=reason_key)
    _DECLARED_ON.add((category, channel))


def register_important_level(category: str) -> None:
    """Name the level that the daily run lists first and also sends by push."""
    _validate_pair(category, "email")
    _IMPORTANT_LEVEL[:] = [category]


def get_important_level() -> str | None:
    return _IMPORTANT_LEVEL[0] if _IMPORTANT_LEVEL else None


def is_digest_email_enabled(user) -> bool:
    """Resolve the personal preference for todo digest email, not eligibility.

    Callers must separately apply their recipient and transactional mail policies.
    """
    return is_channel_enabled(user, "todo", "email")
