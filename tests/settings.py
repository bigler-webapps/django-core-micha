import os

SECRET_KEY = "test-secret-not-for-production"

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django_core_micha.auth",
    "django_core_micha.auditlog",
    "django_core_micha.invitations",
    "django_core_micha.notifications",
    "django_core_micha.messaging",
    "django_core_micha.assistant",
    "django_core_micha.ai_policy",
    "django_core_micha.billing",
    "django_core_micha.receipts",
    "django_core_micha.terms",
    "django_core_micha.privacy",
    "django_core_micha.activity",
    "django_core_micha.offline",
    "django_core_micha.test_management",
    "django_core_micha.onboarding",
    "django_core_micha.shop",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.microsoft",
    "allauth.headless",
    "tests.testapp",
]

# Social sign-in through the headless API (tests/test_social_signup.py). The
# app credentials are placeholders: no test talks to a provider.
HEADLESS_CLIENTS = ["browser"]
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "APP": {"client_id": "test-google-client", "secret": "test-google-secret", "key": ""},
        "SCOPE": ["profile", "email"],
        "EMAIL_AUTHENTICATION": True,
    },
    "microsoft": {
        "APP": {"client_id": "test-microsoft-client", "secret": "test-microsoft-secret", "key": ""},
        "SCOPE": ["User.Read"],
    },
}

# As ``settings_base`` configures them: the headless passkey routes exist only then
# (tests/test_account_deletion_confirmation.py).
MFA_SUPPORTED_TYPES = ["webauthn", "totp", "recovery_codes"]
MFA_PASSKEY_LOGIN_ENABLED = True

MIDDLEWARE = [
    "allauth.account.middleware.AccountMiddleware",
]

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_USER_MODEL_USERNAME_FIELD = None

AUDITLOG_RETENTION_DAYS = 730

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ.get("DCM_TEST_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DCM_TEST_DB_PORT", "55432"),
        "NAME": os.environ.get("DCM_TEST_DB_NAME", "dcm_test"),
        "USER": os.environ.get("DCM_TEST_DB_USER", "dcm_test"),
        "PASSWORD": os.environ.get("DCM_TEST_DB_PASSWORD", "dcm_test"),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True

# The app's reactions of the shop module (tests/shop_reactions.py records them).
DCM_SHOP_REACTIONS = "tests.shop_reactions.reactions"

# Deliberately distinct test rings: messaging registration rejects shared rings.
MESSAGING_KEYRINGS = {
    "test-app": ["m6QODq43eUafIhXbCCHyjPDONKy3Q3JUM9Y9E0kxPdk="],
    "other-app": ["Oir41I0GSn0fZpsjVLToz3WaBDtYJ4wJoYaKJpFfgQ0="],
}

# Override for test environment — no Redis available in CI
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}
