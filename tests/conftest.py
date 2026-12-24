import os

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tests.settings")


@pytest.fixture
def social_api(settings):
    """Settings and routes of an app that signs in with Google and Microsoft
    through allauth's headless API, as ``settings_base`` configures them."""
    from django.core.cache import cache

    cache.clear()
    settings.ROOT_URLCONF = "tests.urls_social"
    settings.MIDDLEWARE = [
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "allauth.account.middleware.AccountMiddleware",
    ]
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.cache"
    settings.SECURITY_LEVELS = ("anon", "recovery", "basic", "strong")
    settings.SECURITY_DEFAULT_LEVEL = "basic"
    settings.AUTHENTICATION_BACKENDS = [
        "django.contrib.auth.backends.ModelBackend",
        "allauth.account.auth_backends.AuthenticationBackend",
    ]
    # The classic pages of the library (closed signup, 3rd-party signup) render.
    settings.TEMPLATES = [
        {
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "DIRS": [],
            "APP_DIRS": True,
            "OPTIONS": {
                "context_processors": [
                    "django.template.context_processors.debug",
                    "django.template.context_processors.request",
                    "django.contrib.auth.context_processors.auth",
                    "django.contrib.messages.context_processors.messages",
                ],
            },
        },
    ]
    settings.ACCOUNT_ADAPTER = "django_core_micha.auth.adapters.CoreAccountAdapter"
    settings.SOCIALACCOUNT_ADAPTER = "django_core_micha.auth.adapters.InvitationOnlySocialAdapter"
    settings.ACCOUNT_SIGNUP_FIELDS = ["email*"]
    settings.ACCOUNT_UNIQUE_EMAIL = True
    settings.ACCOUNT_EMAIL_VERIFICATION = "optional"
    settings.SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
    settings.SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
    settings.SOCIALACCOUNT_AUTO_SIGNUP = True
    settings.SOCIALACCOUNT_QUERY_EMAIL = True
    settings.SOCIALACCOUNT_EMAIL_REQUIRED = True
    settings.SOCIALACCOUNT_LOGIN_ON_GET = False
    return settings


def pytest_addoption(parser):
    parser.addoption("--dcm-disposal-proof-handles", default=None,
                     help="JSON file with two approved disposable instance IDs; enables the Docker proof")


def pytest_sessionstart(session):
    import psycopg
    import pytest
    from django.conf import settings

    db = settings.DATABASES["default"]
    try:
        with psycopg.connect(
            host=db["HOST"], port=db["PORT"], dbname=db["NAME"],
            user=db["USER"], password=db["PASSWORD"], connect_timeout=5,
        ):
            pass
    except psycopg.OperationalError:
        pytest.exit(
            "Test PostgreSQL is unreachable. Start it from the repository root: "
            "docker compose -f compose.test-db.yml up -d",
            returncode=2,
        )
