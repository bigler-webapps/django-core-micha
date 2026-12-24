"""Delete device actions and target changes older than the retention window (DCM-PWA-1, F09).

Add it to `SCHEDULED_COMMANDS`. Running it twice changes nothing the second time.
Only counts are printed, never a person, an id or a target.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from django_core_micha.offline.models import RETENTION_DAYS, DeviceAction, TargetChange


class Command(BaseCommand):
    help = f"Delete DeviceAction and TargetChange rows older than {RETENTION_DAYS} days."

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=RETENTION_DAYS)
        actions, _ = DeviceAction.objects.filter(created_at__lt=cutoff).delete()
        changes, _ = TargetChange.objects.filter(changed_at__lt=cutoff).delete()
        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {actions} device actions and {changes} target changes older than {RETENTION_DAYS} days."
            )
        )
