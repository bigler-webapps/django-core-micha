from django.core.management.base import BaseCommand, CommandError

from django_core_micha.billing.config import load_billing_config
from django_core_micha.billing.models import PublishedPriceIdentity
from django_core_micha.billing.published_prices import price_reference, term_for


class Command(BaseCommand):
    help = "Read-only activation gate: the accepted published catalogue validates and every price has its identity."

    def handle(self, *args, **options):
        try:
            if load_billing_config(include_published_plans=False).currency is not None:
                raise CommandError("billing.yaml does not select the published catalogue")
            config = load_billing_config()
        except (ValueError, FileNotFoundError) as exc:
            raise CommandError(f"billing configuration or accepted catalogue is invalid: {exc}") from exc
        if not config.plans:
            raise CommandError("no accepted catalogue snapshot")
        problems, prices = [], 0
        for plan in config.plans:
            for currency, amount in plan.prices.items():
                prices += 1
                term = term_for(plan)
                identity = PublishedPriceIdentity.objects.filter(
                    catalogue__app=config.app, catalogue__revision=plan.offer_revision,
                    offer_key=plan.key, term=term, currency=currency).first()
                expected = price_reference(config.app, plan.key, term, currency, plan.offer_revision, amount)
                if not identity or (identity.amount_minor, identity.price_ref) != (amount, expected):
                    problems.append(f"{plan.key}/{term}/{currency}")
        if problems:
            raise CommandError("missing or mismatched price identities: " + ", ".join(problems))
        self.stdout.write(f"catalogue ok: offers={len(config.plans)} prices={prices}")
