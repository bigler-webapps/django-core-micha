"""Test settings of an app that installs only ``django_core_micha.shop``, without the subscription module.

Used by src/django_core_micha/shop/tests/test_shop_setup.py in a process of its own.
"""

from tests.settings import *  # noqa: F401,F403

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django_core_micha.shop",
]
# Its own test database: the parent run holds the default one.
DATABASES = {**DATABASES, "default": {**DATABASES["default"], "TEST": {"NAME": "test_dcm_shop_only"}}}  # noqa: F405
MIDDLEWARE = []
ROOT_URLCONF = "django_core_micha.shop.urls"
ENV_TYPE = "test"
DCM_SHOP_TEST_TRANSPORT = True
BCO_PAYMENTS_ENVIRONMENT = "test"
PUBLIC_ORIGIN = "https://shop.example.test"
