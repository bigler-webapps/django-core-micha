from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.dateparse import parse_datetime
from django.utils import timezone as django_timezone

from django_core_micha.billing.models import ObjectCheckoutAttempt, StripeEvent
from django_core_micha.billing.stripe_service import _dict, complete_withdrawal_from_refund, process_stripe_event, withdrawal_refund_purchase


def _stripe():
    from django_core_micha.billing.stripe_service import _stripe as stripe_client
    return stripe_client()


class Command(BaseCommand):
    help = "Reconcile app subscriptions and recent Stripe events."

    def add_arguments(self, parser):
        parser.add_argument("--since", help="ISO timestamp; defaults to seven days ago (UTC).")

    def handle(self, *args, **options):
        from django.conf import settings
        app = getattr(settings, "DCM_BILLING_APP", "")
        from django_core_micha.billing.config import central_payments_enabled
        if central_payments_enabled():  # apps without a billing config keep the legacy reconciliation
            from django_core_micha.billing.central_reconcile import reconcile_central
            self.stdout.write(str(reconcile_central()))
            return
        try:
            stripe = _stripe()
            since = parse_datetime(options["since"]) if options["since"] else django_timezone.now() - timedelta(days=7)
            if since is None:
                raise ValueError("invalid since timestamp")
            if since.tzinfo is None:
                since = since.replace(tzinfo=timezone.utc)
            count = 0
            from django_core_micha.billing.object_checkout import reconcile_object_attempt
            attempts = ObjectCheckoutAttempt.objects.filter(subject__app=app, status__in=("open", "processing"))
            object_errors = 0
            for attempt_id in attempts.values_list("id", flat=True).iterator():
                try:
                    if reconcile_object_attempt(attempt_id):
                        count += 1
                except Exception:
                    object_errors += 1
            for sub in stripe.Subscription.list(limit=100).auto_paging_iter():
                data = _dict(sub)
                if (data.get("metadata") or {}).get("app") != app:
                    continue
                event = {"type": "customer.subscription.updated", "data": {"object": data}}
                with transaction.atomic():
                    process_stripe_event(event)
                    from django_core_micha.billing.models import Subscription
                    from django_core_micha.billing.installments import issue_due_installments
                    local = Subscription.objects.filter(stripe_subscription_id=data.get("id")).first()
                    if local:
                        issue_due_installments(local)
                count += 1
            for event in stripe.Event.list(created={"gte": int(since.timestamp())}, limit=100).auto_paging_iter():
                data = _dict(event)
                event_id = data.get("id")
                if not event_id:
                    continue
                row, created = StripeEvent.objects.get_or_create(event_id=event_id,
                    defaults={"type": data.get("type", "unknown"), "status": "received"})
                if not created and row.status in ("processed", "ignored"):
                    continue
                try:
                    with transaction.atomic():
                        status = process_stripe_event(data)
                        StripeEvent.objects.filter(pk=row.pk).update(status=status, processed_at=django_timezone.now(), error_text="")
                except Exception as exc:
                    StripeEvent.objects.filter(pk=row.pk).update(status="failed", error_text=type(exc).__name__)
                    raise
                count += 1
            for refund in stripe.Refund.list(created={"gte": int(since.timestamp())}, limit=100).auto_paging_iter():
                data = _dict(refund)
                if withdrawal_refund_purchase(data) is None:
                    continue
                with transaction.atomic():
                    if complete_withdrawal_from_refund(data):
                        count += 1
            self.stdout.write(str(count))
            if object_errors:
                raise CommandError(f"object checkout reconciliation failed for {object_errors} attempt(s)")
        except CommandError:
            raise
        except Exception as exc:
            raise CommandError(f"billing reconciliation failed ({type(exc).__name__})") from None
