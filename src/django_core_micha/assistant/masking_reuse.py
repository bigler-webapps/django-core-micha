"""Detector results kept in the shared cache, so that a searched text is not searched again.

An entry holds the positions and types found, under a keyed fingerprint of exactly the searched text and types.
It never holds the text or a part of it, and it grants nothing: the release checks run as without it. A missing,
altered or unreachable entry only means that the text is searched.
"""
import json
import logging

from django.core.cache import cache
from django.utils.crypto import constant_time_compare, salted_hmac

logger = logging.getLogger(__name__)

# Raise this to declare every kept result void: after a new detector model or a new core rule.
RESULT_GENERATION = 1
RESULT_TTL = 7 * 24 * 60 * 60


def _mac(purpose, value):
    """Keyed with the app's ``SECRET_KEY``: a short text cannot be guessed from its fingerprint."""
    return salted_hmac(f"django_core_micha.assistant.masking.{purpose}", value, algorithm="sha256").hexdigest()


class KeptResults:
    """The kept results for one search.

    After a failed cache call the cache is left alone for the rest of the search, so that a stalled cache does not
    cost its timeout once per part.
    """

    def __init__(self, types):
        self._types = sorted(types)
        self._reachable = True

    def _key(self, text):
        return "dcm:masking-spans:" + _mac("text", json.dumps([RESULT_GENERATION, self._types, text]))

    async def load(self, text):
        """The kept result in the detector's response shape, or ``None``. The caller validates it against the text."""
        if not self._reachable:
            return None
        key = self._key(text)
        try:
            entry = await cache.aget(key)
        except Exception as error:
            self._give_up(error)
            return None
        if entry is None:
            return None
        try:
            spans, mac = json.loads(entry)
            if not constant_time_compare(mac, _mac("entry", json.dumps([key, spans]))):
                return None
            return {"schema": 1, "spans": [{"start": start, "end": end, "type": kind} for start, end, kind in spans]}
        except Exception:
            return None

    async def save(self, text, spans):
        if not self._reachable:
            return
        key = self._key(text)
        entry = json.dumps([spans, _mac("entry", json.dumps([key, spans]))])
        try:
            await cache.aset(key, entry, RESULT_TTL)
        except Exception as error:
            self._give_up(error)

    def _give_up(self, error):
        self._reachable = False
        # The class only: an exception message could repeat what was sent to the cache.
        logger.warning("Masking result cache unavailable error=%s", type(error).__name__)
