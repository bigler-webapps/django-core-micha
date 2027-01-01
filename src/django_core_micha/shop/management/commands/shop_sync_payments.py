from django.core.management.base import BaseCommand, CommandError

from django_core_micha.shop.sync import sync_payments


class Command(BaseCommand):
    help = "Bring the payments of the shop's orders up to date and run the reactions still due (every 5 minutes)."

    def handle(self, *args, **options):
        counts = sync_payments()
        self.stdout.write(str(counts))
        # An unavailable central service is retried by the next run; the rest needs an operator.
        if counts["invalid"] or counts["failed"] or counts["refused"] or counts["reactions_failed"]:
            raise CommandError("shop payment synchronisation incomplete")
