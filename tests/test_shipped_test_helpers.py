"""DCM-BILL-38: an app imports the shipped test helpers without this repository's ``tests``."""
import json
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings

import django_core_micha

PACKAGE = Path(django_core_micha.__file__).parent

IMPORT_ALL = """
import importlib, json, sys

class NoRepositoryTests:
    def find_spec(self, name, path=None, target=None):
        if name == "tests" or name.startswith("tests."):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)

sys.meta_path.insert(0, NoRepositoryTests())

import django
from django.conf import settings

apps, middleware, helpers = json.loads(sys.argv[1])
settings.configure(INSTALLED_APPS=apps, MIDDLEWARE=middleware, SECRET_KEY="x", USE_TZ=True)
django.setup()
for name in helpers:
    importlib.import_module(name)
"""


def test_shipped_helpers_import_without_the_repository_tests(tmp_path):
    helpers = sorted(
        ".".join(("django_core_micha", *path.relative_to(PACKAGE).with_suffix("").parts))
        for path in PACKAGE.glob("**/tests/*.py")
        if not path.name.startswith(("test_", "conftest", "__init__"))
    )
    assert "django_core_micha.billing.tests.central_fakes" in helpers
    apps = [app for app in settings.INSTALLED_APPS if not app.startswith("tests.")]

    result = subprocess.run(
        [sys.executable, "-c", IMPORT_ALL, json.dumps([apps, settings.MIDDLEWARE, helpers])],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(PACKAGE.parent)},
        capture_output=True, text=True, timeout=120,
    )

    assert result.returncode == 0, result.stderr
