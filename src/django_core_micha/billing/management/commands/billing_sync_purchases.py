from django.core.management.base import BaseCommand, CommandError

from django_core_micha.billing.purchase_sync import sync_features, sync_purchases


class Command(BaseCommand):
    help = "Apply the current state of the central purchases and send the declared features."

    def handle(self, *args, **options):
        try:
            counts = sync_purchases()
        finally:
            features_sent = sync_features()  # independent of the purchase run
        self.stdout.write(str({**counts, "features_sent": features_sent}))
        # An unavailable central service is retried by the next run; a refusal, a failed or invalid item or a
        # feature declaration that did not arrive needs an operator.
        if counts["refused"] or counts["failed"] or counts["invalid"] or not features_sent:
            raise CommandError("purchase synchronisation incomplete")
