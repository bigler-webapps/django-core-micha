# Texts of the notices about a change of the account: password, address, sign-in methods.
# Each notice has a heading and one sentence; the advice depends on the kind of change.
# {project_name} is the app, {provider} the name of a sign-in provider.

NOTICE_TEXTS = {
    "account/email/password_changed": {
        "de": ("Dein Passwort wurde geändert",
               "Hallo. Das Passwort deines Kontos bei {project_name} wurde geändert."),
        "fr": ("Ton mot de passe a été modifié",
               "Bonjour. Le mot de passe de ton compte chez {project_name} a été modifié."),
        "en": ("Your password was changed",
               "Hello. The password of your account at {project_name} was changed."),
    },
    "account/email/password_set": {
        "de": ("Für dein Konto wurde ein Passwort festgelegt",
               "Hallo. Für dein Konto bei {project_name} wurde ein Passwort festgelegt."),
        "fr": ("Un mot de passe a été défini pour ton compte",
               "Bonjour. Un mot de passe a été défini pour ton compte chez {project_name}."),
        "en": ("A password was set for your account",
               "Hello. A password was set for your account at {project_name}."),
    },
    "account/email/password_reset": {
        "de": ("Dein Passwort wurde zurückgesetzt",
               "Hallo. Das Passwort deines Kontos bei {project_name} wurde zurückgesetzt."),
        "fr": ("Ton mot de passe a été réinitialisé",
               "Bonjour. Le mot de passe de ton compte chez {project_name} a été réinitialisé."),
        "en": ("Your password was reset",
               "Hello. The password of your account at {project_name} was reset."),
    },
    "account/email/email_changed": {
        "de": ("Deine E-Mail-Adresse wurde geändert",
               "Hallo. Dein Konto bei {project_name} hat eine neue E-Mail-Adresse."),
        "fr": ("Ton adresse e-mail a été modifiée",
               "Bonjour. Ton compte chez {project_name} a une nouvelle adresse e-mail."),
        "en": ("Your e-mail address was changed",
               "Hello. Your account at {project_name} has a new e-mail address."),
    },
    "account/email/email_deleted": {
        "de": ("Eine E-Mail-Adresse wurde entfernt",
               "Hallo. Von deinem Konto bei {project_name} wurde eine E-Mail-Adresse entfernt."),
        "fr": ("Une adresse e-mail a été supprimée",
               "Bonjour. Une adresse e-mail a été supprimée de ton compte chez {project_name}."),
        "en": ("An e-mail address was removed",
               "Hello. An e-mail address was removed from your account at {project_name}."),
    },
    "socialaccount/email/account_connected": {
        "de": ("{provider} wurde verbunden",
               "Hallo. Dein Konto bei {project_name} ist jetzt mit {provider} verbunden."),
        "fr": ("{provider} a été connecté",
               "Bonjour. Ton compte chez {project_name} est maintenant connecté à {provider}."),
        "en": ("{provider} was connected",
               "Hello. Your account at {project_name} is now connected to {provider}."),
    },
    "socialaccount/email/account_disconnected": {
        "de": ("{provider} wurde getrennt",
               "Hallo. Dein Konto bei {project_name} ist nicht mehr mit {provider} verbunden."),
        "fr": ("{provider} a été déconnecté",
               "Bonjour. Ton compte chez {project_name} n'est plus connecté à {provider}."),
        "en": ("{provider} was disconnected",
               "Hello. Your account at {project_name} is no longer connected to {provider}."),
    },
    "mfa/email/totp_activated": {
        "de": ("Die Authenticator-App wurde eingeschaltet",
               "Hallo. Für dein Konto bei {project_name} wurde eine Authenticator-App eingeschaltet."),
        "fr": ("L'application d'authentification a été activée",
               "Bonjour. Une application d'authentification a été activée pour ton compte chez {project_name}."),
        "en": ("The authenticator app was switched on",
               "Hello. An authenticator app was switched on for your account at {project_name}."),
    },
    "mfa/email/totp_deactivated": {
        "de": ("Die Authenticator-App wurde ausgeschaltet",
               "Hallo. Für dein Konto bei {project_name} wurde die Authenticator-App ausgeschaltet."),
        "fr": ("L'application d'authentification a été désactivée",
               "Bonjour. L'application d'authentification de ton compte chez {project_name} a été désactivée."),
        "en": ("The authenticator app was switched off",
               "Hello. The authenticator app of your account at {project_name} was switched off."),
    },
    "mfa/email/webauthn_added": {
        "de": ("Ein Passkey wurde hinzugefügt",
               "Hallo. Zu deinem Konto bei {project_name} wurde ein Passkey hinzugefügt."),
        "fr": ("Une clé d'accès (passkey) a été ajoutée",
               "Bonjour. Une clé d'accès (passkey) a été ajoutée à ton compte chez {project_name}."),
        "en": ("A passkey was added",
               "Hello. A passkey was added to your account at {project_name}."),
    },
    "mfa/email/webauthn_removed": {
        "de": ("Ein Passkey wurde entfernt",
               "Hallo. Von deinem Konto bei {project_name} wurde ein Passkey entfernt."),
        "fr": ("Une clé d'accès (passkey) a été supprimée",
               "Bonjour. Une clé d'accès (passkey) a été supprimée de ton compte chez {project_name}."),
        "en": ("A passkey was removed",
               "Hello. A passkey was removed from your account at {project_name}."),
    },
    "mfa/email/recovery_codes_generated": {
        "de": ("Neue Wiederherstellungscodes wurden erstellt",
               "Hallo. Für dein Konto bei {project_name} wurden neue Wiederherstellungscodes erstellt."),
        "fr": ("De nouveaux codes de secours ont été créés",
               "Bonjour. De nouveaux codes de secours ont été créés pour ton compte chez {project_name}."),
        "en": ("New recovery codes were created",
               "Hello. New recovery codes were created for your account at {project_name}."),
    },
}

# A changed or removed address is reported to the old address, so a new password
# would not help there: only the support can.
ADDRESS_NOTICES = ("account/email/email_changed", "account/email/email_deleted")

ADVICE = {
    "password": {
        "de": "Warst du das nicht? Setze auf der Anmeldeseite sofort ein neues Passwort und melde dich beim Support von {project_name}.",
        "fr": "Ce n'était pas toi ? Définis tout de suite un nouveau mot de passe sur la page de connexion et contacte le support de {project_name}.",
        "en": "Was this not you? Set a new password on the sign-in page right away and contact the support of {project_name}.",
    },
    "address": {
        "de": "Warst du das nicht? Melde dich sofort beim Support von {project_name}.",
        "fr": "Ce n'était pas toi ? Contacte tout de suite le support de {project_name}.",
        "en": "Was this not you? Contact the support of {project_name} right away.",
    },
}

ROW_LABELS = {
    "de": {"old": "Bisher", "new": "Neu", "removed": "Entfernt", "when": "Wann"},
    "fr": {"old": "Avant", "new": "Nouvelle", "removed": "Supprimée", "when": "Quand"},
    "en": {"old": "Before", "new": "New", "removed": "Removed", "when": "When"},
}
