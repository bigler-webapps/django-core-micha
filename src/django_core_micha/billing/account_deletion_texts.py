"""Texts of billing in the person's own account deletion (de, en, fr; any other language gets English).

Written without a form of address, so one text fits every tone. ``{date}``, ``{tokens}`` are filled in
by ``account_deletion.py`` from the state of the moment of asking.
"""

FALLBACK = "en"

MATTERS = {
    "active_subscription": {
        "de": ("Abonnement beenden",
               "Ein Abonnement läuft noch. Es muss zuerst gekündigt werden, sonst würde weiter abgebucht.",
               "Zum Abonnement"),
        "en": ("End the subscription",
               "A subscription is still running. It has to be cancelled first, or it would go on being charged.",
               "Go to the subscription"),
        "fr": ("Résilier l'abonnement",
               "Un abonnement est en cours. Il doit d'abord être résilié, sinon il continuerait d'être prélevé.",
               "Aller à l'abonnement"),
    },
    "unfinished_payment": {
        "de": ("Zahlung abschliessen",
               "Ein Kauf ist noch nicht abgeschlossen. Er muss zuerst bezahlt oder beendet sein. "
               "Eine begonnene, nicht bezahlte Kasse verfällt innerhalb eines Tages von selbst.",
               "Zum Abonnement"),
        "en": ("Finish the payment",
               "A purchase is not finished yet. It has to be paid or ended first. "
               "A checkout that was started and not paid lapses on its own within a day.",
               "Go to the subscription"),
        "fr": ("Terminer le paiement",
               "Un achat n'est pas encore terminé. Il doit d'abord être payé ou clos. "
               "Un paiement commencé mais non réglé expire de lui-même en moins d'un jour.",
               "Aller à l'abonnement"),
    },
}

DELETED = {
    "cancelled_subscription": {
        "de": "Das gekündigte Abonnement wäre bis {date} gelaufen; der Rest der bezahlten Zeit verfällt, ohne Rückzahlung.",
        "en": "The cancelled subscription would have run until {date}; the rest of the paid time lapses, without money back.",
        "fr": "L'abonnement résilié aurait couru jusqu'au {date} ; le reste de la période payée expire, sans remboursement.",
    },
    "seats": {
        "de": "Die Personen mit einem Platz im Abonnement verlieren ihn sofort.",
        "en": "The people with a seat in the subscription lose it at once.",
        "fr": "Les personnes qui ont une place dans l'abonnement la perdent immédiatement.",
    },
    "tokens": {
        "de": "{tokens} gekaufte Tokens verfallen, ohne Rückzahlung.",
        "en": "{tokens} bought tokens lapse, without money back.",
        "fr": "{tokens} jetons achetés expirent, sans remboursement.",
    },
    "own_seat": {
        "de": "Der eigene Platz im Abonnement einer anderen Person endet.",
        "en": "The own seat in the subscription of somebody else ends.",
        "fr": "La propre place dans l'abonnement d'une autre personne prend fin.",
    },
}

KEPT = {
    "invoices": {
        "de": "Rechnungen und Zahlungsbelege beim Zahlungsdienst bleiben bestehen, wie es die Buchführung verlangt.",
        "en": "Invoices and payment records at the payment service stay, as bookkeeping requires.",
        "fr": "Les factures et les justificatifs de paiement chez le service de paiement sont conservés, comme l'exige la comptabilité.",
    },
}


def text(table, key, language, **values):
    texts = table[key]
    return texts.get(language, texts[FALLBACK]).format(**values)


def matter_texts(code, language):
    texts = MATTERS[code]
    return texts.get(language, texts[FALLBACK])
