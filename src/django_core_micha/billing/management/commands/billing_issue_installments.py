from datetime import timezone as utc

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from django_core_micha.billing.installments import issue_due_installments
from django_core_micha.billing.models import Subscription, TeamPaidTerm
from django_core_micha.billing.team_grants import grant_due


class Command(BaseCommand):
    help = "Issue due installments for paid subscription terms."

    def add_arguments(self, parser):
        parser.add_argument("--now", help="ISO timestamp, for a controlled catch-up run")

    def handle(self, *args, **options):
        value = options.get("now")
        now = parse_datetime(value) if value else timezone.now()
        if now is None:
            raise CommandError("invalid now timestamp")
        if timezone.is_naive(now):
            now = now.replace(tzinfo=utc.utc)
        subscriptions = Subscription.objects.filter(status__in=("active", "trialing", "past_due"),
            current_period_start__lte=now, current_period_end__gt=now)
        count = 0
        for sub in subscriptions.iterator():
            count += len(issue_due_installments(sub, now))
        terms = TeamPaidTerm.objects.filter(starts_at__lte=now)
        for term in terms.iterator():
            count += len(grant_due(term, now))
        self.stdout.write(str(count))
