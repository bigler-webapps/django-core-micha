from django.core.management.base import BaseCommand, CommandError

from django_core_micha.billing.central_sync import pull_and_apply


class Command(BaseCommand):
    help = "Catch up verified central payment deliveries."

    def handle(self, *args, **options):
        try:
            counts = pull_and_apply()
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(" ".join(f"{key}={value}" for key, value in counts.items()))
