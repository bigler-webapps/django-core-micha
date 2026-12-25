"""Start a central checkout for a catalogue product."""
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils import timezone, translation
from django.utils.dateparse import parse_datetime

from .central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
from .effective import require_purchase_permission
from .models import CentralPurchase, CheckoutAttempt
from .purchase_catalogue import entry
from .team_service import refuses_team_checkout

CURRENCIES = ("chf", "usd", "eur")
LOCALES = ("de", "en", "fr")  # the central service accepts exactly these
DEFAULT_LOCALE = "de"
SUBSCRIPTIONS = ("personal_monthly", "team_monthly")  # at most one of each kind per account
SELLABLE = (*SUBSCRIPTIONS, "token_package")
RUNNING = CentralPurchase.ENTITLING
PASS_THROUGH = (400, 404, 409, 422)  # business refusals of the central service shown to the user
# The central service reports no end for a checkout session; an unpaid attempt counts as lapsed after this long
# (a hosted payment session lives 24 hours).
OPEN_WINDOW = timedelta(hours=24)


class PurchaseCheckoutError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status
        super().__init__(code)


def new_attempt_reference(locale):
    """An unguessable attempt reference; it carries the selected locale when there is one."""
    token = secrets.token_urlsafe(24)
    return f"v1-{locale}-{token}" if locale is not None else token


def attempt_locale(reference):
    match = re.fullmatch(r"v1-([a-z]{2})-[A-Za-z0-9_-]{32}", reference)
    return match.group(1) if match and match.group(1) in LOCALES else None


def attempt_expiry(attempt):
    return attempt.expires_at or attempt.created_at + OPEN_WINDOW


def attempt_status(attempt):
    """The status of a central attempt: its payment shows as a purchase of the product that arrived after it."""
    if attempt.status != "open":  # a failed or expired attempt never turns into a payment later
        return attempt.status
    if CentralPurchase.objects.filter(user=attempt.user_id, app=attempt.app, product_id=attempt.plan_key,
            status__in=RUNNING, created_at__gte=attempt.created_at).exists():
        return "paid"
    if attempt_expiry(attempt) <= timezone.now():
        return "expired"
    return attempt.status


def _key(currency, reference):
    # The attempt has no currency column; its idempotency key (never read otherwise on this path) carries it.
    return f"{currency}:{reference}"


def _currency_of(attempt):
    return attempt.idempotency_key.partition(":")[0]


def _locale_for(locale):
    """A locale the central service accepts: the requested one, else the active language, else German."""
    if locale in LOCALES:
        return locale
    language = (translation.get_language() or "")[:2].lower()
    return language if language in LOCALES else DEFAULT_LOCALE


def _product(product_id, currency):
    product = entry(product_id) if isinstance(product_id, str) else None
    limit = CheckoutAttempt._meta.get_field("plan_key").max_length
    if (product is None or product["kind"] not in SELLABLE or len(product_id) > limit
            or product["prices"].get(currency) is None):
        raise PurchaseCheckoutError("unknown_product", 400)
    return product


def _open_attempt(user, app, product_id, currency, locale):
    """The user's unpaid attempt of the same product, currency and locale, which the central service still holds."""
    since = timezone.now() - OPEN_WINDOW
    for attempt in CheckoutAttempt.objects.filter(user=user, app=app, plan_key=product_id, status="open",
            stripe_price_id="", created_at__gt=since).order_by("-created_at"):
        if (_currency_of(attempt) == currency and attempt_locale(attempt.reference) == locale
                and attempt_status(attempt) == "open"):
            return attempt
    return None


def _may_be_of_kind(app, product_id, kind):
    """Whether a product is of ``kind``; one that neither the catalogue nor a purchase knows counts as such."""
    product = entry(product_id)
    if product is not None:
        return product["kind"] == kind
    stored = CentralPurchase.objects.filter(app=app, product_id=product_id).values_list("kind", flat=True).first()
    return stored in (None, kind)


def _other_checkouts(user, app, kind, keep, lapsed_too):
    """The user's attempts of a subscription kind, besides ``keep``, whose checkout may still be payable.

    ``lapsed_too`` adds those that lapsed here within a day: the central service may still hold one of them.
    """
    since = timezone.now() - 2 * OPEN_WINDOW
    paid = CentralPurchase.objects.filter(Q(period_start__isnull=False) | Q(refunded_at__isnull=False),
        user=user, app=app)
    attempts = CheckoutAttempt.objects.filter(Q(created_at__gt=since) | Q(expires_at__gt=timezone.now()),
        user=user, app=app, status="open", stripe_price_id="").order_by("-created_at")
    return [attempt for attempt in attempts
            if (keep is None or attempt.pk != keep.pk) and _may_be_of_kind(app, attempt.plan_key, kind)
            and (lapsed_too or attempt_status(attempt) == "open")
            # a checkout that was paid stays "open" here after its subscription is over
            and not paid.filter(product_id=attempt.plan_key, created_at__gte=attempt.created_at).exists()]


def payable_checkouts(user_id, app):
    """The user's started checkouts, of any product, that can still be paid and have not become a purchase.

    Read from the stored state only; a checkout that was paid turns up as a purchase after the next sync.
    """
    attempts = CheckoutAttempt.objects.filter(user_id=user_id, app=app, status="open", stripe_price_id="")
    return [attempt for attempt in attempts
            if attempt_status(attempt) == "open"
            and not CentralPurchase.objects.filter(user_id=user_id, app=app, product_id=attempt.plan_key,
                                                   created_at__gte=attempt.created_at).exists()]


def _turns_out_paid(client, attempt):
    """End one checkout centrally; True when it was paid. Raises while its end is not confirmed."""
    try:
        status = client.expire_checkout(attempt.reference)
    except CentralRefused as exc:
        if exc.status == 404:  # the central service holds nothing under this reference
            return False
        raise PurchaseCheckoutError("payments_unavailable", 502) from None
    except CentralUnavailable:
        raise PurchaseCheckoutError("payments_unavailable", 502) from None
    if status not in ("expired", "complete"):
        raise PurchaseCheckoutError("payments_unavailable", 502)
    return status == "complete"


def _end_other_checkouts(user, app, kind, keep):
    """Before a subscription checkout: no other one of its kind may stay payable.

    Decided from the central answers and the state after a fresh sync. An attempt is marked ``expired`` only when
    both confirm its end; until then a repeat of this request ends it again. True when such a sync ran.
    """
    from .purchase_sync import sync_for_repeat
    purchases = CentralPurchase.objects.filter(user=user, app=app, kind=kind)
    # With ``keep`` a stored pending purchase is that checkout's own; without it, it is one still to be ended.
    unexplained = keep is None and purchases.filter(status="pending").exists()
    others = _other_checkouts(user, app, kind, keep, lapsed_too=unexplained)
    if not others and not unexplained:
        return False
    client = CentralPaymentClient(app)
    paid = any([_turns_out_paid(client, attempt) for attempt in others])  # a list: every one of them is ended
    synced = sync_for_repeat(app, user)
    if paid or purchases.filter(status__in=RUNNING).exists():
        raise PurchaseCheckoutError("already_subscribed", 409)
    if not synced or (keep is None and purchases.filter(status="pending").exists()):
        raise PurchaseCheckoutError("payments_unavailable", 502)
    for attempt in others:
        attempt.status = "expired"
        attempt.save(update_fields=("status", "updated_at"))
    return True


def _send(user, app, attempt, product_id, currency, locale):
    """Send the attempt's request; the same reference again returns the same checkout session."""
    try:
        return CentralPaymentClient(app).create_checkout({"purchase_ref": attempt.reference,
            "product_id": product_id, "account_ref": str(user.pk), "currency": currency, "locale": locale,
            "return_context": "app"})
    except CentralUnavailable:
        raise PurchaseCheckoutError("payments_unavailable", 502) from None


def _store(attempt, result):
    """Keep the session of a central answer; ``expires_at`` may be null, a present but invalid value is an error."""
    provider_ref, url, expires = (result.get(key) for key in ("provider_ref", "url", "expires_at"))
    expires_at = None
    if expires is not None:
        try:
            expires_at = parse_datetime(expires) if isinstance(expires, str) else None
        except ValueError:
            expires_at = None
        if expires_at is None or timezone.is_naive(expires_at):
            raise PurchaseCheckoutError("payments_unavailable", 502)
    if (not isinstance(provider_ref, str) or not provider_ref or len(provider_ref) > 255
            or not isinstance(url, str) or not url
            or (attempt.stripe_session_id and attempt.stripe_session_id != provider_ref)):
        raise PurchaseCheckoutError("payments_unavailable", 502)
    attempt.stripe_session_id = provider_ref
    attempt.stripe_checkout_url = url
    attempt.expires_at = expires_at
    attempt.save(update_fields=("stripe_session_id", "stripe_checkout_url", "expires_at", "updated_at"))
    return attempt


def _refused(attempt, exc, status):
    """The error of a refusal; only a business refusal ends the attempt, never the app's own credential or rate limit."""
    if exc.status not in PASS_THROUGH:
        return PurchaseCheckoutError("payments_unavailable", 502)
    attempt.status = status
    attempt.save(update_fields=("status", "updated_at"))
    return PurchaseCheckoutError(exc.code, exc.status)


def start_checkout(user, product_id, currency, locale=None):
    """Return the ``CheckoutAttempt`` of a started checkout or raise ``PurchaseCheckoutError``."""
    if currency not in CURRENCIES:
        raise PurchaseCheckoutError("invalid_currency", 400)
    product = _product(product_id, currency)
    app = getattr(settings, "DCM_BILLING_APP", "")
    try:
        require_purchase_permission(app=app, user=user)
    except PermissionDenied:
        raise PurchaseCheckoutError("purchase_not_allowed", 403) from None
    # Decided before any repeat or central call: a payer or member of a team never starts a team checkout.
    if product["kind"] == "team_monthly" and refuses_team_checkout(user):
        raise PurchaseCheckoutError("already_in_team", 409)
    locale = _locale_for(locale)
    subscription = product["kind"] in SUBSCRIPTIONS
    purchases = CentralPurchase.objects.filter(user=user, app=app, kind=product["kind"])
    if subscription and purchases.filter(status__in=RUNNING).exists():
        raise PurchaseCheckoutError("already_subscribed", 409)  # a running subscription is never bought twice
    # A checkout that was started and not finished is repeated with its own reference: the central service holds
    # the purchase as pending until its session ends and refuses a second reference meanwhile.
    open_attempt = _open_attempt(user, app, product_id, currency, locale)
    synced = False
    if subscription:  # one in another currency, language or product is ended before this one goes on
        synced = _end_other_checkouts(user, app, product["kind"], keep=open_attempt)
    if open_attempt is not None:
        try:
            return _store(open_attempt, _send(user, app, open_attempt, product_id, currency, locale))
        except CentralRefused as exc:
            if exc.status not in PASS_THROUGH:  # nothing about the session is known; the reference is kept
                raise _refused(open_attempt, exc, "expired") from None
            # The session is over: buy anew after a fresh state.
            from .purchase_sync import sync_for_repeat
            if synced or sync_for_repeat(app, user):  # a second sync right away would be over the limit
                if subscription and purchases.filter(status__in=RUNNING).exists():
                    raise PurchaseCheckoutError("already_subscribed", 409) from None  # paid: the attempt reads so
                if subscription and purchases.filter(status="pending").exists():  # its end is not confirmed
                    raise PurchaseCheckoutError("payments_unavailable", 502) from None
                _refused(open_attempt, exc, "expired")
            elif subscription:
                # The stored state may be old (a just-paid session): no new checkout, the attempt stays open.
                raise PurchaseCheckoutError("payments_unavailable", 502) from None
            # A package is bought anew either way; without a sync the old attempt stays open, so polling it syncs.
    reference = new_attempt_reference(locale)
    attempt = CheckoutAttempt.objects.create(reference=reference, user=user, app=app, plan_key=product_id,
        context="app", idempotency_key=_key(currency, reference), stripe_price_id="")
    try:
        result = _send(user, app, attempt, product_id, currency, locale)
    except CentralRefused as exc:
        raise _refused(attempt, exc, "failed") from None
    return _store(attempt, result)
