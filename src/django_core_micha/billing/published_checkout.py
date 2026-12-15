"""Resolve published checkout requests to a verified immutable price."""
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import Contract, PublishedCatalogue, PublishedPriceIdentity, Subscription
from .published_prices import price_reference, term_for


class PublishedCheckoutError(ValueError):
    pass


def _derived_key(user, app, price_ref, locale, context):
    import hashlib
    import json
    from .models import CheckoutAttempt
    generation = CheckoutAttempt.objects.filter(user=user, app=app, stripe_price_id=price_ref).exclude(status="open").count()
    selection = [str(user.pk), app, price_ref, locale, context, generation]
    return hashlib.sha256(json.dumps(selection, separators=(",", ":")).encode()).hexdigest()


def resolve_published_checkout(cfg, data, *, retry_price_ref=None):
    revision = data.get("offer_revision")
    if type(revision) is not int or revision < 1:
        raise PublishedCheckoutError("invalid_offer_revision")
    key, term, currency = data.get("plan_key"), data.get("term"), data.get("currency")
    if retry_price_ref:
        from .offer_catalogue import validate_offer_snapshot
        identity = PublishedPriceIdentity.objects.filter(catalogue__app=cfg.app,
            catalogue__revision=revision, offer_key=key, term=term, currency=currency,
            price_ref=retry_price_ref).select_related("catalogue").first()
        if identity:
            plan = next((p for p in validate_offer_snapshot(identity.catalogue.content,
                identity.catalogue.scope, revision) if p.key == key and term_for(p) == term), None)
            if plan and identity.amount_minor == plan.prices.get(currency) and identity.price_ref == price_reference(
                    cfg.app, key, term, currency, revision, identity.amount_minor):
                return plan, identity
    plan = next((p for p in cfg.plans if p.key == key and term_for(p) == term), None)
    if plan is None or not plan.available:
        raise PublishedCheckoutError("unknown_offer")
    scope = "offers" if plan.kind in ("subscription", "object_subscription", "team_subscription") else "packages"
    latest = PublishedCatalogue.objects.filter(app=cfg.app, scope=scope).order_by("-revision").first()
    if not latest or revision != latest.revision or revision != plan.offer_revision:
        raise PublishedCheckoutError("stale_offer_revision")
    if not isinstance(currency, str) or currency not in plan.prices:
        raise PublishedCheckoutError("currency_unavailable")
    identity = PublishedPriceIdentity.objects.filter(catalogue=latest, offer_key=key,
        term=term, currency=currency).first()
    if identity is None:
        raise PublishedCheckoutError("published_price_unavailable")
    ref = price_reference(cfg.app, key, term, currency, revision, plan.prices[currency])
    if identity.amount_minor != plan.prices[currency] or identity.price_ref != ref:
        raise PublishedCheckoutError("published_price_unavailable")
    return plan, identity


def retry_price_for_personal(cfg, data, user, locale, context, idempotency_key, *, team_context=None):
    """Find an existing selection without accepting a stale new checkout."""
    from .models import CheckoutAttempt

    if type(data.get("offer_revision")) is not int:
        return None
    identity = PublishedPriceIdentity.objects.filter(catalogue__app=cfg.app,
        catalogue__revision=data.get("offer_revision"), offer_key=data.get("plan_key"),
        term=data.get("term"), currency=data.get("currency")).first()
    if not identity:
        return None
    selection = context
    from .team_billing import TeamContext
    from .offer_catalogue import validate_offer_snapshot
    plans = validate_offer_snapshot(identity.catalogue.content, identity.catalogue.scope, identity.catalogue.revision)
    recurring_team = any(p.key == identity.offer_key and term_for(p) == identity.term and p.kind == "team_subscription" for p in plans)
    if recurring_team and isinstance(team_context, TeamContext):
        from .config import central_payment_settings
        selection = f"{context}:{team_context.team}:{central_payment_settings()[2]}"
    key = idempotency_key or _derived_key(user, cfg.app, identity.price_ref, locale, selection)
    attempt = CheckoutAttempt.objects.filter(user=user, app=cfg.app, idempotency_key=key,
        status="open", stripe_price_id=identity.price_ref).first()
    return attempt.stripe_price_id if attempt else None


def check_personal_subscription(cfg, plan, user):
    """Block a second personal subscription while a paid period remains."""
    if plan.kind != "subscription":
        return
    subscriptions = Subscription.objects.filter(
        user=user, status__in=("active", "trialing", "past_due"),
        current_period_end__gt=timezone.now(),
    )
    foreign = Contract.objects.filter(kind="subscription").exclude(app=cfg.app).values("stripe_object_id")
    local = Contract.objects.filter(kind="subscription", app=cfg.app).values("stripe_object_id")
    if subscriptions.filter(Q(stripe_subscription_id__in=local) | ~Q(stripe_subscription_id__in=foreign)).exists():
        raise PublishedCheckoutError("personal_subscription_active")


def personal_checkout(cfg, plan, price, user, locale, *, context="default", idempotency_key=None,
                      team_context=None):
    """Reserve an attempt before calling BCO; keep uncertain attempts retryable."""
    from django.contrib.auth import get_user_model
    from django.db import transaction
    from django.utils.dateparse import parse_datetime
    from .central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
    from .config import central_payment_settings
    from .effective import require_purchase_permission
    from .models import CheckoutAttempt
    from .views import _attempt_locale, _new_attempt_reference

    _, _, environment = central_payment_settings()
    client = CentralPaymentClient(cfg.app)
    team = None
    if plan.kind == "team_subscription" or (plan.kind == "team_package" and (team_context is not None or getattr(settings, "DCM_BILLING_TEAM_CONTEXT", None))):
        from .team_billing import check_actor, MeteringError
        try:
            check_actor(user, team_context, administer=True)
        except MeteringError as exc:
            raise CentralRefused(str(exc), 403) from exc
        team = team_context.team
        if plan.kind == "team_subscription":
            if team_context.can_purchase is not True:
                raise CentralRefused("team_purchase_required", 403)
            if not environment or team_context.environment != environment:
                raise CentralRefused("team_environment_mismatch", 403)
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        require_purchase_permission(app=cfg.app, user=user)
        if plan.kind == "team_subscription":
            from .models import TeamBinding
            binding = TeamBinding.objects.select_for_update().filter(app=cfg.app, team=team, current=True).first()
            if binding and (binding.revoked or (team_context.package_id, team_context.revision) != (binding.package_id, binding.revision)):
                raise CentralRefused("team_revoked" if binding.revoked else "team_stale", 403)
            if not binding and (team_context.package_id is not None or team_context.revision is not None):
                raise CentralRefused("team_stale", 403)
        selection = f"{context}:{team}:{environment}" if team else context
        key = idempotency_key or _derived_key(user, cfg.app, price.price_ref, locale, selection)
        check_personal_subscription(cfg, plan, user)
        attempt = CheckoutAttempt.objects.filter(user=user, app=cfg.app, idempotency_key=key).first()
        if attempt and (attempt.team_uuid != team or (team and attempt.team_environment != environment)
                        or attempt.plan_key != plan.key or attempt.stripe_price_id != price.price_ref
                        or attempt.context != context or _attempt_locale(attempt.reference) != locale):
            raise CentralRefused("idempotency_key_reused", 409)
        if not attempt:
            if plan.kind == "subscription":
                refs = PublishedPriceIdentity.objects.filter(
                    catalogue__app=cfg.app, term__in=("month", "year")).values("price_ref")
                earlier_attempts = CheckoutAttempt.objects.select_for_update().filter(
                    user=user, app=cfg.app, stripe_price_id__in=refs, status="open", team_uuid__isnull=True)
                for earlier in earlier_attempts:
                    if not earlier.stripe_session_id:
                        raise CentralUnavailable("unresolved checkout attempt")
                    try:
                        client.expire_checkout(earlier.reference)
                    except (CentralUnavailable, CentralRefused):
                        raise CentralUnavailable("could not expire previous checkout")
                    earlier.status = "expired"
                    earlier.save(update_fields=("status", "updated_at"))
            attempt = CheckoutAttempt.objects.create(reference=_new_attempt_reference(locale), user=user,
                app=cfg.app, plan_key=plan.key, context=context, idempotency_key=key,
                stripe_price_id=price.price_ref, team_uuid=team, team_environment=environment if team else None)
        if plan.kind == "team_subscription":
            from .team_terms import TeamClaimConflict, reserve_team_claim
            try:
                reserve_team_claim(attempt)
            except TeamClaimConflict as exc:
                raise CentralRefused(str(exc), 409) from exc
    failure = None
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        require_purchase_permission(app=cfg.app, user=user)
        attempt = CheckoutAttempt.objects.select_for_update().get(pk=attempt.pk)
        if attempt.status != "open":
            raise CentralRefused("attempt_not_open", 409)
        if attempt.stripe_session_id:
            return attempt
        payload = {"purchase_ref": attempt.reference, "app": cfg.app, "environment": environment,
            "payer_ref": str(user.pk), "beneficiary": {"type": "team" if plan.kind in ("team_package", "team_subscription") else "personal", "id": str(team or user.pk)},
            "offer_key": price.offer_key, "term": price.term, "currency": price.currency,
            "offer_revision": price.catalogue.revision, "price_ref": price.price_ref,
            "amount_minor": price.amount_minor, "locale": locale, "return_context": context}
        try:
            session = client.create_checkout(payload)
            ref, url = session.get("provider_ref"), session.get("url")
            if not isinstance(ref, str) or not ref or not isinstance(url, str) or not url:
                raise CentralUnavailable("invalid checkout response")
            expiry = session.get("expires_at")
            expires_at = parse_datetime(expiry) if isinstance(expiry, str) else None
            if expiry and expires_at is None:
                raise CentralUnavailable("invalid checkout expiry")
            attempt.stripe_session_id = ref
            attempt.stripe_checkout_url = url
            attempt.expires_at = expires_at
            attempt.save(update_fields=("stripe_session_id", "stripe_checkout_url", "expires_at", "updated_at"))
        except (CentralUnavailable, CentralRefused) as exc:
            if isinstance(exc, CentralRefused) and plan.kind == "team_subscription":
                from .team_terms import release_team_claim
                attempt.status = "failed"
                attempt.save(update_fields=("status", "updated_at"))
                release_team_claim(attempt)
            failure = exc
    if failure:
        raise failure
    return attempt
