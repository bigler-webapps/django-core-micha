"""Apply input protection to serialized context except declared static values."""
import json
import secrets

from .disclosure import ProtectedPayload
from .drivers.base import DriverError


async def mask_context(disclosure, context, static_paths, input_spec):
    try:
        if not static_paths:
            text = context if isinstance(context, str) else json.dumps(context, ensure_ascii=False)
            return await disclosure.prepare(ProtectedPayload(
                input_spec.category, input_spec.release_id, input_spec.source_version, text))

        paths = set(static_paths)
        originals = {}
        # Tokens are removed before detection and never exposed to the provider.
        def substitute(value, path=()):
            if path in paths:
                token = "DCM_STATIC_" + secrets.token_hex(32)
                originals[token] = value
                return token
            if isinstance(value, dict):
                return {key: substitute(item, path + (key,)) for key, item in value.items()}
            if isinstance(value, list):
                return [substitute(item, path + (index,)) for index, item in enumerate(value)]
            return value

        substituted = substitute(context)
        if isinstance(substituted, str):
            text = substituted
            encoded = {token: value for token, value in originals.items()}
        else:
            text = json.dumps(substituted, ensure_ascii=False)
            encoded = {json.dumps(token): json.dumps(value, ensure_ascii=False)
                       for token, value in originals.items()}
        # Reject even an extraordinarily unlikely collision rather than exempt other text.
        if any(text.count(token) != 1 for token in encoded):
            raise ValueError
        parts = []
        while encoded:
            token = min(encoded, key=text.index)
            before, text = text.split(token, 1)
            parts.append(await disclosure.prepare(ProtectedPayload(
                input_spec.category, input_spec.release_id, input_spec.source_version, before)))
            parts.append(encoded.pop(token))
        parts.append(await disclosure.prepare(ProtectedPayload(
            input_spec.category, input_spec.release_id, input_spec.source_version, text)))
        return "".join(parts)
    except Exception:
        raise DriverError("protected_content_unavailable") from None
