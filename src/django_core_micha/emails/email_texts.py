# Texts of the account mails: confirm registration, invitation, new password, sign-in recovery.
from django.conf import settings
from django.utils.translation.trans_real import parse_accept_lang_header


SUPPORTED_LANGUAGES = ("de", "fr", "en")


def get_project_name() -> str:
    """
    Project-Name aus Settings holen.
    Fallback: MFA_WEBAUTHN_RP_NAME oder 'Our service'.
    """
    return (
        getattr(settings, "PROJECT_NAME", None)
        or getattr(settings, "MFA_WEBAUTHN_RP_NAME", None)
        or "Our service"
    )


def get_preferred_language(user) -> str:
    """
    Sprache des Users bestimmen.
    Prüft user.profile.language, Fallback auf Settings.
    """
    lang = None
    profile = getattr(user, "profile", None)
    if profile and getattr(profile, "language", None):
        lang = profile.language

    if not lang:
        # Fallback: Settings-Language
        lang = getattr(settings, "LANGUAGE_CODE", "en")[:2]

    if lang not in SUPPORTED_LANGUAGES:
        lang = "en"
    return lang


def get_request_language(request) -> str | None:
    """The language the page asks for (``Accept-Language``), if the mails exist in it."""
    header = request.META.get("HTTP_ACCEPT_LANGUAGE", "")
    for tag, priority in parse_accept_lang_header(header):
        language = tag.split("-")[0].lower()
        if priority > 0 and language in SUPPORTED_LANGUAGES:
            return language
    return None


def get_pending_registration_language(language=None) -> str:
    """For an account that has no language yet: the given one if known, else
    settings.LANGUAGE_CODE, else English."""
    if language not in SUPPORTED_LANGUAGES:
        language = (getattr(settings, "LANGUAGE_CODE", "en") or "en")[:2].lower()
    return language if language in SUPPORTED_LANGUAGES else "en"


def get_invite_link_ttl_days() -> int:
    return getattr(settings, "INVITE_LINK_TIMEOUT_DAYS", 30)


def get_greeting_name(user) -> str:
    """
    Bevorzugt vollständiger Name, sonst E-Mail.
    """
    if hasattr(user, "get_full_name"):
        full_name = user.get_full_name().strip()
        if full_name:
            return full_name

    if getattr(user, "first_name", None) or getattr(user, "last_name", None):
        return f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()

    return getattr(user, "email", "") or "there"


ACCOUNT_FOOTER = {
    "en": "This e-mail belongs to your account at {project_name}.",
    "de": "Diese E-Mail gehört zu deinem Konto bei {project_name}.",
    "fr": "Cet e-mail concerne ton compte chez {project_name}.",
}


def _text(subject, heading, intro, button, note, preview):
    return {
        "subject": subject, "heading": heading, "intro": intro,
        "button": button, "note": note, "preview": preview,
    }


ACCOUNT_TEXTS = {
    "registration": {
        "en": _text(
            "Confirm your registration for {project_name}",
            "Confirm your registration",
            "Hello. Use this link to confirm your registration and choose a password.",
            "Confirm registration",
            "The link is valid for 24 hours. If you did not request this, you can ignore this e-mail.",
            "The link is valid for 24 hours.",
        ),
        "de": _text(
            "Registrierung bei {project_name} bestätigen",
            "Registrierung bestätigen",
            "Hallo. Über diesen Link bestätigst du deine Registrierung und wählst ein Passwort.",
            "Registrierung bestätigen",
            "Der Link ist 24 Stunden gültig. Wenn du das nicht angefordert hast, kannst du diese E-Mail ignorieren.",
            "Der Link ist 24 Stunden gültig.",
        ),
        "fr": _text(
            "Confirme ton inscription chez {project_name}",
            "Confirmer l'inscription",
            "Bonjour. Avec ce lien, tu confirmes ton inscription et tu choisis un mot de passe.",
            "Confirmer l'inscription",
            "Le lien est valable 24 heures. Si tu n'as pas fait cette demande, tu peux ignorer cet e-mail.",
            "Le lien est valable 24 heures.",
        ),
    },
    "invite": {
        "en": _text(
            "Invitation to {project_name}",
            "You are invited",
            "Hello {name}. Use this link to choose a password and sign in for the first time.",
            "Choose password",
            "The link is valid for {ttl_days} days. If you did not expect this e-mail, you can ignore it.",
            "The link is valid for {ttl_days} days.",
        ),
        "de": _text(
            "Einladung zu {project_name}",
            "Du bist eingeladen",
            "Hallo {name}. Über diesen Link wählst du ein Passwort und meldest dich zum ersten Mal an.",
            "Passwort wählen",
            "Der Link ist {ttl_days} Tage gültig. Wenn du diese E-Mail nicht erwartet hast, kannst du sie ignorieren.",
            "Der Link ist {ttl_days} Tage gültig.",
        ),
        "fr": _text(
            "Invitation à {project_name}",
            "Tu es invité(e)",
            "Bonjour {name}. Avec ce lien, tu choisis un mot de passe et tu te connectes pour la première fois.",
            "Choisir un mot de passe",
            "Le lien est valable {ttl_days} jours. Si tu n'attendais pas cet e-mail, tu peux l'ignorer.",
            "Le lien est valable {ttl_days} jours.",
        ),
    },
    "reset": {
        "en": _text(
            "New password for {project_name}",
            "Choose a new password",
            "Hello {name}. Use this link to choose a new password.",
            "Choose password",
            "If you did not request this, you can ignore this e-mail.",
            "The link opens the page for it.",
        ),
        "de": _text(
            "Neues Passwort für {project_name}",
            "Neues Passwort wählen",
            "Hallo {name}. Über diesen Link wählst du ein neues Passwort.",
            "Passwort wählen",
            "Wenn du das nicht angefordert hast, kannst du diese E-Mail ignorieren.",
            "Der Link öffnet die Seite dafür.",
        ),
        "fr": _text(
            "Nouveau mot de passe pour {project_name}",
            "Choisir un nouveau mot de passe",
            "Bonjour {name}. Avec ce lien, tu choisis un nouveau mot de passe.",
            "Choisir un mot de passe",
            "Si tu n'as pas fait cette demande, tu peux ignorer cet e-mail.",
            "Le lien ouvre la page prévue pour cela.",
        ),
    },
    "recovery": {
        "en": _text(
            "Recover your sign-in at {project_name}",
            "Recover your sign-in",
            "Hello {name}. Your request has been approved. Use this link to sign in with your usual password "
            "and review your security settings.",
            "Sign in",
            "The link works only once. If you did not request this, contact support immediately.",
            "Your request has been approved.",
        ),
        "de": _text(
            "Anmeldung bei {project_name} wiederherstellen",
            "Anmeldung wiederherstellen",
            "Hallo {name}. Deine Anfrage wurde bestätigt. Über diesen Link meldest du dich mit deinem gewohnten "
            "Passwort an und prüfst deine Sicherheitseinstellungen.",
            "Anmelden",
            "Der Link funktioniert nur einmal. Wenn du das nicht angefordert hast, melde dich sofort beim Support.",
            "Deine Anfrage wurde bestätigt.",
        ),
        "fr": _text(
            "Rétablis ta connexion chez {project_name}",
            "Rétablir la connexion",
            "Bonjour {name}. Ta demande a été approuvée. Avec ce lien, tu te connectes avec ton mot de passe "
            "habituel et tu vérifies tes paramètres de sécurité.",
            "Se connecter",
            "Le lien ne fonctionne qu'une fois. Si tu n'as pas fait cette demande, contacte immédiatement le support.",
            "Ta demande a été approuvée.",
        ),
    },
    # Sent after the account is gone: no name, no link, nothing that needs the account.
    "deleted": {
        "en": _text(
            "Your account at {project_name} has been deleted",
            "Account deleted",
            "Hello. Your account has been deleted, with your sign-in, your connections and your settings. "
            "This cannot be undone.",
            "",
            "If you did not do this, contact the support of {project_name} right away. You can open a new "
            "account later, as far as {project_name} allows it.",
            "Your account has been deleted.",
        ),
        "de": _text(
            "Dein Konto bei {project_name} wurde gelöscht",
            "Konto gelöscht",
            "Hallo. Dein Konto wurde gelöscht, samt Anmeldung, Verknüpfungen und Einstellungen. "
            "Das lässt sich nicht rückgängig machen.",
            "",
            "Wenn du das nicht selbst getan hast, melde dich sofort beim Support von {project_name}. "
            "Ein neues Konto kannst du später wieder eröffnen, soweit {project_name} das erlaubt.",
            "Dein Konto wurde gelöscht.",
        ),
        "fr": _text(
            "Ton compte chez {project_name} a été supprimé",
            "Compte supprimé",
            "Bonjour. Ton compte a été supprimé, avec ta connexion, tes liaisons et tes réglages. "
            "Cette action est irréversible.",
            "",
            "Si ce n'est pas toi, contacte tout de suite le support de {project_name}. Tu pourras ouvrir un "
            "nouveau compte plus tard, dans la mesure où {project_name} le permet.",
            "Ton compte a été supprimé.",
        ),
    },
    # The one-time code for deleting the account: no name, no link.
    "deletion_code": {
        "en": _text(
            "Your code for deleting your account at {project_name}",
            "Delete your account",
            "Hello. Your code for deleting your account is {code}.",
            "",
            "The code is valid for 10 minutes, and only where you asked for it. If you did not ask for it, "
            "do not pass it on: sign out on your devices, check the addresses of your account and contact "
            "the support of {project_name}.",
            "Your code is valid for 10 minutes.",
        ),
        "de": _text(
            "Dein Code zum Löschen deines Kontos bei {project_name}",
            "Konto löschen",
            "Hallo. Dein Code zum Löschen deines Kontos lautet {code}.",
            "",
            "Der Code ist 10 Minuten gültig, und nur dort, wo du ihn angefordert hast. Wenn du ihn nicht "
            "angefordert hast, gib ihn nicht weiter: melde dich auf deinen Geräten ab, prüfe die Adressen "
            "deines Kontos und melde dich beim Support von {project_name}.",
            "Dein Code ist 10 Minuten gültig.",
        ),
        "fr": _text(
            "Ton code pour supprimer ton compte chez {project_name}",
            "Supprimer le compte",
            "Bonjour. Ton code pour supprimer ton compte est {code}.",
            "",
            "Le code est valable 10 minutes, et seulement là où tu l'as demandé. Si tu ne l'as pas demandé, "
            "ne le transmets pas : déconnecte-toi de tes appareils, vérifie les adresses de ton compte et "
            "contacte le support de {project_name}.",
            "Ton code est valable 10 minutes.",
        ),
    },
    # The one-time code that confirms a change of the account: no name, no link.
    "reauthentication_code": {
        "en": _text(
            "Your confirmation code for {project_name}",
            "Confirm your change",
            "Hello. Your confirmation code for {project_name} is {code}.",
            "",
            "The code is valid for 10 minutes. If you did not ask for it, do not pass it on: sign out on "
            "your devices, change your password and contact the support of {project_name}.",
            "Your code is valid for 10 minutes.",
        ),
        "de": _text(
            "Dein Bestätigungscode für {project_name}",
            "Änderung bestätigen",
            "Hallo. Dein Bestätigungscode für {project_name} lautet {code}.",
            "",
            "Der Code ist 10 Minuten gültig. Wenn du ihn nicht angefordert hast, gib ihn nicht weiter: melde "
            "dich auf deinen Geräten ab, ändere dein Passwort und melde dich beim Support von {project_name}.",
            "Dein Code ist 10 Minuten gültig.",
        ),
        "fr": _text(
            "Ton code de confirmation pour {project_name}",
            "Confirmer la modification",
            "Bonjour. Ton code de confirmation pour {project_name} est {code}.",
            "",
            "Le code est valable 10 minutes. Si tu ne l'as pas demandé, ne le transmets pas : déconnecte-toi "
            "de tes appareils, change ton mot de passe et contacte le support de {project_name}.",
            "Ton code est valable 10 minutes.",
        ),
    },
}

# The line at the end of a mail; the mail about a deleted account must not say that it
# "belongs to your account".
FOOTER_OF_KIND = {
    "deleted": {
        "en": "You receive this e-mail because your account at {project_name} was deleted.",
        "de": "Du erhältst diese E-Mail, weil dein Konto bei {project_name} gelöscht wurde.",
        "fr": "Tu reçois cet e-mail parce que ton compte chez {project_name} a été supprimé.",
    },
}


def _subjects(kind):
    return {lang: text["subject"] for lang, text in ACCOUNT_TEXTS[kind].items()}


def _bodies(kind):
    """Plain text: greeting and purpose, the link on its own line, advice, account line."""
    return {
        lang: f"{text['intro']}\n\n{{url}}\n\n{text['note']}\n\n{ACCOUNT_FOOTER[lang]}\n"
        for lang, text in ACCOUNT_TEXTS[kind].items()
    }


PENDING_REGISTRATION_SUBJECT = _subjects("registration")
PENDING_REGISTRATION_BODY = _bodies("registration")
INVITE_SUBJECT = _subjects("invite")
INVITE_BODY = _bodies("invite")
RESET_SUBJECT = _subjects("reset")
RESET_BODY = _bodies("reset")
RECOVERY_SUBJECT = _subjects("recovery")
RECOVERY_BODY = _bodies("recovery")
DELETED_SUBJECT = _subjects("deleted")
DELETED_BODY = {
    lang: f"{text['intro']}\n\n{text['note']}\n\n{FOOTER_OF_KIND['deleted'][lang]}\n"
    for lang, text in ACCOUNT_TEXTS["deleted"].items()
}
DELETION_CODE_SUBJECT = _subjects("deletion_code")
DELETION_CODE_BODY = {
    lang: f"{text['intro']}\n\n{text['note']}\n\n{ACCOUNT_FOOTER[lang]}\n"
    for lang, text in ACCOUNT_TEXTS["deletion_code"].items()
}
REAUTHENTICATION_CODE_SUBJECT = _subjects("reauthentication_code")
REAUTHENTICATION_CODE_BODY = {
    lang: f"{text['intro']}\n\n{text['note']}\n\n{ACCOUNT_FOOTER[lang]}\n"
    for lang, text in ACCOUNT_TEXTS["reauthentication_code"].items()
}


def account_context(url, user=None) -> dict:
    return {
        "url": url,
        "project_name": get_project_name(),
        "name": get_greeting_name(user) if user is not None else "",
        "ttl_days": get_invite_link_ttl_days(),
    }


def _render(subjects, bodies, lang, context):
    subject = subjects.get(lang, subjects["en"])
    body = bodies.get(lang, bodies["en"])
    return subject.format(**context), body.format(**context)


def render_pending_registration_email(email, url, language=None):
    """S13: render the confirm-registration email.

    No user object yet — language defaults to settings.LANGUAGE_CODE or 'en'.
    """
    lang = get_pending_registration_language(language)
    return _render(PENDING_REGISTRATION_SUBJECT, PENDING_REGISTRATION_BODY, lang, account_context(url))


def render_invite_email(user, url, language=None):
    lang = language or get_preferred_language(user)
    return _render(INVITE_SUBJECT, INVITE_BODY, lang, account_context(url, user))


def render_reset_email(user, url, language=None):
    lang = language or get_preferred_language(user)
    return _render(RESET_SUBJECT, RESET_BODY, lang, account_context(url, user))


def render_recovery_email(user, url, language=None):
    lang = language or get_preferred_language(user)
    return _render(RECOVERY_SUBJECT, RECOVERY_BODY, lang, account_context(url, user))


def render_deletion_code_email(code, language=None):
    """The mail with the one-time code for deleting the account."""
    lang = get_pending_registration_language(language)
    return _render(DELETION_CODE_SUBJECT, DELETION_CODE_BODY, lang, {**account_context(""), "code": code})


def render_reauthentication_code_email(code, language=None):
    """The mail with the one-time code that confirms a change of the account."""
    lang = get_pending_registration_language(language)
    return _render(
        REAUTHENTICATION_CODE_SUBJECT, REAUTHENTICATION_CODE_BODY, lang, {**account_context(""), "code": code}
    )


def render_deleted_email(language=None):
    """The mail after an account was deleted: there is no user object any more."""
    lang = get_pending_registration_language(language)
    return _render(DELETED_SUBJECT, DELETED_BODY, lang, account_context(""))
