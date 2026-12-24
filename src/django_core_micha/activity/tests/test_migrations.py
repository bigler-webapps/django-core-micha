"""The migrations of the activity app describe its models exactly (DCM-ACT-2)."""

from io import StringIO

import pytest
from django.core.management import call_command

pytestmark = pytest.mark.django_db


def test_the_migrations_match_the_models():
    out = StringIO()
    try:
        call_command("makemigrations", "django_core_micha_activity", "--check", "--dry-run", stdout=out, stderr=out)
    except SystemExit:
        pytest.fail(f"The activity models and migrations differ:\n{out.getvalue()}")
