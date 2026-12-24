"""The nightly command of the activity counting (DCM-ACT-2, F11 and F12).

Fixes the numbers of objects the app says have ended, stores the day and month
sums of closed periods, and deletes the rows that carry a person once they are
older than the retention window (three months at most). Safe to run twice and
after missed nights; see `activity/visit_forgetting.py`. List it in the app's
`SCHEDULED_COMMANDS`.
"""

from django.core.management.base import BaseCommand, CommandError

from django_core_micha.activity.visit_forgetting import forget_visits


class Command(BaseCommand):
    help = "Store the activity sums, fix ended objects and delete visit rows older than the retention."

    def handle(self, *args, **options):
        stats, failed = forget_visits()
        self.stdout.write(
            self.style.SUCCESS(
                "Activity visits: "
                f"{stats['days_summed']} day sums, {stats['months_summed']} month sums, "
                f"{stats['objects_fixed']} objects fixed, "
                f"{stats['days_forgotten']} days forgotten ({stats['rows_deleted']} rows deleted)."
            )
        )
        if failed:
            raise CommandError(f"Forgetting failed for: {', '.join(failed)}. See the log.")
