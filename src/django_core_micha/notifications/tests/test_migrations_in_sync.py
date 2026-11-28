import io

import pytest
from django.core.management import call_command


APP_LABEL = "django_core_micha_notifications"


@pytest.mark.django_db
def test_notifications_models_match_migrations():
    """A model change without a migration (or a differently named index) makes every
    consumer app's ``makemigrations --check`` demand a migration of dcm's own app."""
    out = io.StringIO()
    try:
        call_command("makemigrations", APP_LABEL, check=True, dry_run=True, verbosity=1, stdout=out)
    except SystemExit as exc:
        raise AssertionError(f"notifications models drifted from migrations:\n{out.getvalue()}") from exc
    assert "No changes detected" in out.getvalue()
