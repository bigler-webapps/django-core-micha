"""The closed list of refusals of the dictation route and the HTTP status each one answers with."""

STATUS = {
    "dictation_unavailable": 503,
    "unsupported_audio": 415,
    "audio_too_long": 413,
    "audio_too_large": 413,
    "no_speech": 422,
    "dictation_failed": 502,
    "dictation_timeout": 504,
    "throttled": 429,
    "archived": 409,
    # codes of ``ai_guard`` and its billing hook, unchanged
    "monthly_cap_reached": 402,
    "insufficient_tokens": 402,
    "quota_exceeded": 402,
    "not_served": 503,
    "model_not_released": 503,
    "unpriced_route": 503,
    "project_owner_unavailable": 503,
    "accounting_unavailable": 503,
}


class DictationError(Exception):
    """A refusal; ``code`` is a key of ``STATUS`` (the route answers any other as ``dictation_failed``).

    It never carries a recording, a text or a provider answer.
    """

    def __init__(self, code):
        super().__init__(code)
        self.code = code
