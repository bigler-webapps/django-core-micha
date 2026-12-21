import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from ...app_config import bco_configured, local_file
from ...app_config_sync import sync_app_config


class Command(BaseCommand):
    help = "Fetch the app's AI configuration from BCO and keep the last good copy (or validate the local state file)."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Refresh every ten seconds while running.")

    def handle(self, *args, watch, **options):
        if not bco_configured() and not local_file():
            raise CommandError("The AI configuration is not enabled.")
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
            time.sleep(10)
