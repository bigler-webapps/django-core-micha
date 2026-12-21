"""Test settings of an app that installs only ``django_core_micha.ai_policy`` (no billing, no assistant).

Run with: pytest --ds=tests.settings_ai_policy_only tests/test_ai_guard_without_billing.py
"""

from tests.settings import *  # noqa: F401,F403

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django_core_micha.ai_policy",
]
# Its own test database: the parent run (tests/test_ai_policy_only_install.py) holds the default one.
DATABASES = {**DATABASES, "default": {**DATABASES["default"], "TEST": {"NAME": "test_dcm_ai_policy_only"}}}  # noqa: F405
MIDDLEWARE = []
ROOT_URLCONF = "tests.urls_ai_policy"
