from django.core.management.base import BaseCommand, CommandError

from ...central_token_prices import sync


class Command(BaseCommand):
    help = "Import the enrolled app's central USD token tariffs."

    def handle(self, *args, **options):
        try:
            snapshot = sync()
        except Exception:
            # Transport exceptions can contain enrollment credentials or URLs.
            raise CommandError("Central AI token prices could not be imported.") from None
        self.stdout.write(f"Central AI token prices imported (policy revision {snapshot.revision}).")
