"""One-call dispatch behind ``ai_policy.ai_guard``: reserve before the provider call, settle or release after."""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from typing import Any

from .cost_guard import estimate_input_tokens
from .drivers import anthropic_driver, openai_driver
from .drivers._common import usage_from_response
from .errors import DocumentExtractionError, ExtractionDenied, REQUEST_FAILED
from .types import ExtractionRequest, ExtractionResult

log = logging.getLogger(__name__)

REMOVED_OPTIONS = {"managed_selection": "DCM-BILL-27", "receipt_disclosure": "DCM-BILL-27",
                   "source_id": "DCM-BILL-32"}


def _definitively_unbilled(exc: DocumentExtractionError) -> bool:
    if not exc.provider_request_started:
        return True
    status = int(exc.status_code or 0)
    return 400 <= status < 500 and status not in {408, 409, 429}


def _account_gone(guard, user_id: int | None) -> bool:
    """Whether the account was deleted while the call ran: nothing is left to charge or free."""
    try:
        gone = guard.account_gone(user_id)
    except Exception:
        return False
    if gone:
        log.info("Extraction ended after its account was deleted; nothing is charged")
    return gone


def _settle(guard, reference: str, response: Any, *, input_estimate: int, output_estimate: int,
            user_id: int | None = None) -> None:
    """Charge a call that reached the provider: known usage when reported, otherwise the reserved bounds."""
    usage = usage_from_response(response) if response is not None else None
    try:
        if usage is not None and usage.reported:
            guard.settle(reference, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                         cache_read_tokens=usage.cache_read_tokens, cache_write_tokens=usage.cache_write_tokens)
        else:
            guard.settle(reference, input_tokens=input_estimate, output_tokens=output_estimate,
                         usage_estimated=True)
    except Exception as exc:  # the provider answer is never lost to a billing failure
        if not _account_gone(guard, user_id):
            log.error("Extraction settlement failed (%s)", type(exc).__name__)


def _release(guard, reference: str, user_id: int | None = None) -> None:
    try:
        guard.release(reference, reason="provider_not_reached")
    except Exception as exc:
        if not _account_gone(guard, user_id):
            log.error("Extraction release failed (%s)", type(exc).__name__)


def extract_document(
    request: ExtractionRequest,
    *,
    provider: str,
    api_key: str,
    model: str,
    user_id: int | None,
    reference: str = "",
    purpose: str = "extraction",
    client: Any = None,
    team: str | None = None,
    **provider_options: Any,
) -> ExtractionResult:
    """Reserve through ``ai_guard``, run one provider request, then settle (or release) the reservation.

    ``team`` is the app's project reference as ``ai_guard.reserve`` takes it; the result's ``pool_fallback`` says
    that the user's own tokens paid because the team pool could not cover the call.
    A denial raises ``ExtractionDenied`` carrying the guard's code; no provider call is made.
    """
    for removed, work_order in REMOVED_OPTIONS.items():
        if removed in provider_options:
            raise TypeError(f"extract_document() option {removed!r} was removed ({work_order})")
    drivers = {
        "openai": openai_driver.extract,
        "anthropic": anthropic_driver.extract,
    }
    try:
        driver = drivers[provider.lower()]
    except (AttributeError, KeyError) as exc:
        raise DocumentExtractionError(
            REQUEST_FAILED,
            "The configured AI provider is not supported.",
            500,
        ) from exc

    from django.contrib.auth import get_user_model

    from django_core_micha.ai_policy import ai_guard

    reference = str(reference or f"extraction:{uuid.uuid4()}")
    input_estimate = estimate_input_tokens(request)
    output_estimate = max(1, int(request.max_output_tokens))
    user = get_user_model().objects.filter(pk=user_id).first() if user_id is not None else None
    try:
        reservation = ai_guard.reserve(user, reference=reference, purpose=purpose, model=model,
                                       max_input_tokens=input_estimate, max_output_tokens=output_estimate,
                                       team=team)
    except ai_guard.AIUsageDenied as denied:
        raise ExtractionDenied(denied.code) from denied
    if reservation.status != "reserved":
        raise ValueError("ai_guard_reference_reused")  # a second provider call would go unbilled

    try:
        result = driver(
            request,
            api_key=api_key,
            model=model,
            client=client,
            **provider_options,
        )
    except DocumentExtractionError as exc:
        if exc.response is not None:
            _settle(ai_guard, reference, exc.response, input_estimate=input_estimate,
                    output_estimate=output_estimate, user_id=user_id)
        elif _definitively_unbilled(exc):
            _release(ai_guard, reference, user_id)
        else:
            _settle(ai_guard, reference, None, input_estimate=input_estimate,
                    output_estimate=output_estimate, user_id=user_id)
        raise
    except Exception:
        # An adapter failure without a usage object may have happened after the provider billed the call.
        _settle(ai_guard, reference, None, input_estimate=input_estimate,
                output_estimate=output_estimate, user_id=user_id)
        raise
    _settle(ai_guard, reference, result, input_estimate=input_estimate,
            output_estimate=output_estimate, user_id=user_id)
    return replace(result, pool_fallback=True) if reservation.pool_fallback else result
