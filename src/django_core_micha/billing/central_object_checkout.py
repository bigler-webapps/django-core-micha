"""Reserve project checkout attempts before contacting central payments."""
import hashlib
import json
import secrets

from django.db import transaction
from django.utils.dateparse import parse_datetime

from .central_payments import CentralPaymentClient, CentralUnavailable
from .config import central_payment_settings, load_checkout_contexts
from .effective import require_purchase_permission
from .models import ObjectBillingSubject, ObjectCheckoutAttempt
from .object_checkout import ObjectCheckoutConflict
from .published_checkout import resolve_published_checkout


def start_central_object_checkout(*, user, object_key, plan_key, idempotency_key,
                                  term, currency, offer_revision, locale, return_context, cfg):
    previous = ObjectCheckoutAttempt.objects.filter(subject__app=cfg.app, subject__object_key=object_key,
        payer=user, idempotency_key=idempotency_key, status="open").first()
    plan, price = resolve_published_checkout(cfg, {"plan_key": plan_key, "term": term,
        "currency": currency, "offer_revision": offer_revision},
        retry_price_ref=previous.stripe_price_id if previous else None)
    if plan.kind != "object_subscription":
        raise LookupError("unknown_plan")
    if locale not in (None, "de", "en", "fr"):
        raise ValueError("invalid_locale")
    contexts, _ = load_checkout_contexts()
    if return_context != "default" and return_context not in contexts:
        raise ValueError("unknown_context")
    selection = json.dumps([price.price_ref, locale, return_context], separators=(",", ":"))
    digest = hashlib.sha256(selection.encode()).hexdigest()[:24]
    with transaction.atomic(durable=True):
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        require_purchase_permission(app=cfg.app, user=user)
        subject, _ = ObjectBillingSubject.objects.get_or_create(app=cfg.app, object_key=object_key)
        subject = ObjectBillingSubject.objects.select_for_update().get(pk=subject.pk)
        attempt = subject.attempts.filter(payer=user, idempotency_key=idempotency_key).first()
        if attempt:
            if attempt.plan_key != plan_key or attempt.stripe_price_id != price.price_ref or not attempt.reference.startswith(digest + "-"):
                raise ObjectCheckoutConflict("idempotency_key_reused")
            if attempt.status != "open":
                raise ObjectCheckoutConflict("attempt_not_open")
        else:
            if subject.subscriptions.filter(blocks_purchase=True).exists() or subject.attempts.filter(status__in=("open", "processing", "paid")).exists():
                raise ObjectCheckoutConflict("object_purchase_blocked")
            attempt = ObjectCheckoutAttempt.objects.create(subject=subject, payer=user,
                reference=digest + "-" + secrets.token_urlsafe(24), plan_key=plan_key,
                idempotency_key=idempotency_key, stripe_price_id=price.price_ref)
    _, _, environment = central_payment_settings()
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        require_purchase_permission(app=cfg.app, user=user)
        subject = ObjectBillingSubject.objects.select_for_update().get(pk=subject.pk)
        attempt = subject.attempts.get(pk=attempt.pk)
        if attempt.status != "open":
            raise ObjectCheckoutConflict("attempt_not_open")
        if attempt.stripe_session_id:
            return attempt
        payload = {"purchase_ref": attempt.reference, "app": cfg.app, "environment": environment,
            "payer_ref": str(user.pk), "beneficiary": {"type": "project", "id": object_key},
            "offer_key": price.offer_key, "term": price.term, "currency": price.currency,
            "offer_revision": price.catalogue.revision, "price_ref": price.price_ref,
            "amount_minor": price.amount_minor, "locale": locale, "return_context": return_context}
        session = CentralPaymentClient(cfg.app).create_checkout(payload)
        ref, url, expiry = session.get("provider_ref"), session.get("url"), session.get("expires_at")
        expires_at = parse_datetime(expiry) if isinstance(expiry, str) else None
        if not isinstance(ref, str) or not ref or not isinstance(url, str) or not url or (expiry and expires_at is None):
            raise CentralUnavailable("invalid checkout response")
        attempt.stripe_session_id, attempt.stripe_checkout_url, attempt.expires_at = ref, url, expires_at
        attempt.save(update_fields=("stripe_session_id", "stripe_checkout_url", "expires_at", "updated_at"))
    return attempt
