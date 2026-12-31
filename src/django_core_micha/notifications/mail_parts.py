"""Optional parts of a notification e-mail, and the words and dates they need."""
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.conf import settings


class Struck(str):
    """A fact value that is no longer valid and is shown struck through."""


@dataclass
class MailItem:
    name: str
    context: str = ""
    due: str = ""
    amount: str = ""
    url: str = ""


@dataclass
class MailParts:
    """Every part is optional; each one also appears in the plain-text alternative."""

    heading: str = ""
    greeting: str = ""
    items: list = field(default_factory=list)
    quote: str = ""
    quote_label: str = ""
    action_label: str = ""
    note: str = ""
    reason: str = ""
    settings_url: str = ""
    preview: str = ""
    bad_news: bool = False
    # Account mails must carry their link even when no button can be drawn.
    link_as_text: bool = False


LABELS = {
    "de": {
        "open": "In {project} öffnen", "view": "Ansehen", "off": "E-Mails abschalten",
        "expired": "nicht mehr gültig", "hello": "Hallo", "heading": "Das steht für dich an",
        "reason": "Du bekommst diese E-Mail, weil solche Meldungen für dein Konto eingeschaltet sind.",
        "due": "Fällig am {date}", "one_more": "{name} und 1 weitere Meldung",
        "more": "{name} und {count} weitere Meldungen", "one_reminder": "{name} und 1 weitere Erinnerung",
        "reminders": "{name} und {count} weitere Erinnerungen",
    },
    "en": {
        "open": "Open in {project}", "view": "View", "off": "Turn off e-mails",
        "expired": "no longer valid", "hello": "Hello", "heading": "What is coming up for you",
        "reason": "You receive this e-mail because messages of this kind are switched on for your account.",
        "due": "Due on {date}", "one_more": "{name} and 1 more message",
        "more": "{name} and {count} more messages", "one_reminder": "{name} and 1 more reminder",
        "reminders": "{name} and {count} more reminders",
    },
    "fr": {
        "open": "Ouvrir dans {project}", "view": "Voir", "off": "Désactiver les e-mails",
        "expired": "plus valable", "hello": "Bonjour", "heading": "Ce qui t'attend",
        "reason": "Tu reçois cet e-mail parce que ce type de message est activé pour ton compte.",
        "due": "Échéance le {date}", "one_more": "{name} et 1 autre message",
        "more": "{name} et {count} autres messages", "one_reminder": "{name} et 1 autre rappel",
        "reminders": "{name} et {count} autres rappels",
    },
}

_MONTHS = {
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split(),
    "en": "January February March April May June July August September October November December".split(),
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split(),
}


def labels(language) -> dict:
    return LABELS.get(language, LABELS["de"])


def format_due_date(value, language, kind=None) -> str:
    """Write an ISO date or datetime for the reader; other text is kept as it is.

    With ``kind`` ``"event"`` the date is when something takes place and stands alone;
    any other value means that something is due then.
    """
    if not isinstance(value, str) or not value:
        return ""
    language = language if language in LABELS else "de"
    try:
        if "T" in value:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if moment.tzinfo is not None:
                moment = moment.astimezone(ZoneInfo(getattr(settings, "TODO_ENGINE_TIMEZONE", "UTC")))
        else:
            moment = date.fromisoformat(value)
    except ValueError:
        return value
    written = write_moment(moment, language)
    return written if kind == "event" else labels(language)["due"].format(date=written)


def write_moment(moment, language) -> str:
    """A date or datetime in words, e.g. ``29. Dezember 2026 um 14:05 Uhr``."""
    language = language if language in LABELS else "de"
    day = f"{moment.day}." if language == "de" else str(moment.day)
    written = f"{day} {_MONTHS[language][moment.month - 1]} {moment.year}"
    if isinstance(moment, datetime):
        clock = moment.strftime("%H:%M")
        written += {"de": f" um {clock} Uhr", "en": f" at {clock}", "fr": f" à {clock}"}[language]
    return written


def list_subject(names, language, *, reminders=False) -> str:
    """Name the first item and the number of the others, on one line."""
    words = labels(language)
    # Names are app content, and a line break in a subject makes Django refuse the mail.
    first = " ".join(str(names[0]).split())
    others = len(names) - 1
    if others == 0:
        return first
    if others == 1:
        key = "one_reminder" if reminders else "one_more"
    else:
        key = "reminders" if reminders else "more"
    return words[key].format(name=first, count=others)
