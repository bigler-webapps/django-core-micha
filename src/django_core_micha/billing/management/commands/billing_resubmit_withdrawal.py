"""Resubmit one refused withdrawal with an operator-supplied calculation."""
import json

from django.core.management.base import BaseCommand, CommandError

from django_core_micha.billing.central_withdrawal import resubmit_refused
from django_core_micha.billing.models import Declaration


class Command(BaseCommand):
    help = "Resubmit a refused central withdrawal with corrected calculation JSON."

    def add_arguments(self, parser):
        parser.add_argument("reference")
        parser.add_argument("calculation", help="Corrected calculation as a JSON object")

    def handle(self, *args, **options):
        try:
            calculation = json.loads(options["calculation"])
            resubmit_refused(options["reference"], calculation)
        except (ValueError, Declaration.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("Withdrawal resubmission recorded.")
