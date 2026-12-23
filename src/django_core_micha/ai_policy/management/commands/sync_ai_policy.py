import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from ...app_config import bco_configured, local_file
from ...app_config_sync import sync_app_config
from ...usage_report import report_usage

# Under an hour, so that with the loop's own delay a call is reported at the latest one hour after it.
REPORT_SECONDS = 55 * 60
FETCH_SECONDS = 60


class Command(BaseCommand):
    help = "Fetch the app's AI configuration from BCO and keep the last good copy (or validate the local state file)."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true",
                            help="Refresh every minute while running and report the AI costs to BCO hourly.")

    def handle(self, *args, watch, **options):
        if not bco_configured() and not local_file():
            raise CommandError("The AI configuration is not enabled.")
        reported_at = None
        while True:
            try:
                sync_app_config()
            except Exception:
                if not watch:
                    raise CommandError("The AI configuration could not be refreshed.") from None
                self.stderr.write("AI configuration refresh unavailable.")
            finally:
                close_old_connections()
            if not watch:
                return
            if reported_at is None or time.monotonic() - reported_at >= REPORT_SECONDS:
                reported_at = time.monotonic()
                report_usage()
                close_old_connections()
            time.sleep(FETCH_SECONDS)
