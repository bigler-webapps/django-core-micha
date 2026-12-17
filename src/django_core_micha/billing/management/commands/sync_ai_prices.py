from django.core.management.base import BaseCommand, CommandError

from django_core_micha.ai_policy.transport import CostPolicyMissing

from ...central_token_prices import sync


class Command(BaseCommand):
    help = "Import the enrolled app's central USD token tariffs."

    def handle(self, *args, **options):
        try:
            snapshot = sync()
        except CostPolicyMissing:
            # Nothing was written; the last stored snapshot stays in force.
            self.stdout.write("No central AI cost policy is published for this app yet.")
            return
        except Exception:
            # Transport exceptions can contain enrollment credentials or URLs.
            raise CommandError("Central AI token prices could not be imported.") from None
        self.stdout.write(f"Central AI token prices imported (policy revision {snapshot.revision}).")
