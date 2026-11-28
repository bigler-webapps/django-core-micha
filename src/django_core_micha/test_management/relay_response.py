"""Validate responses received from an isolated relay process."""

import base64

from .http_relay import MAX_BYTES


def validate_response(response):
    if not isinstance(response, dict) or set(response) != {"status", "headers", "body"}:
        raise ValueError("invalid relay response")
    status, headers = response["status"], response["headers"]
    if type(status) is not int or not 100 <= status <= 599 or not isinstance(headers, list):
        raise ValueError("invalid relay response")
    for item in headers:
        if not isinstance(item, list) or len(item) != 2 or not all(isinstance(value, str) for value in item):
            raise ValueError("invalid relay headers")
    data = base64.b64decode(response["body"], validate=True)
    if len(data) > MAX_BYTES:
        raise ValueError("relay response too large")
    return data
