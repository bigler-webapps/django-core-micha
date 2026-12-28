# django_core_micha/settings_base.py

from corsheaders.defaults import default_headers
from django.conf import settings
import environ
import os
import logging

logger = logging.getLogger("backend")

# -------------------------------------------------------------------
# Environment
# -------------------------------------------------------------------

env = environ.Env(
    DEBUG=(bool, False),
)

DEBUG = env("DEBUG", default=False)

# 1) Environment type: local / staging / production / edge / ...
ENV_TYPE = env("ENV_TYPE", default="production").lower()

SECRET_KEY = env("DJANGO_SECRET_KEY", default="local-dev-secret-key")

# 2) Origin server id
ORIGIN_SERVER_ID = os.environ.get("ORIGIN_SERVER_ID")

if not ORIGIN_SERVER_ID:
    if ENV_TYPE == "production":
        ORIGIN_SERVER_ID = "MASTER-UNKNOWN"
    elif ENV_TYPE == "staging":
        ORIGIN_SERVER_ID = "STAGING-UNKNOWN"
    else:
        ORIGIN_SERVER_ID = "DEV-LOCAL"

# 3) Bequeme Flags
IS_PRODUCTION = ENV_TYPE == "production"
IS_STAGING = ENV_TYPE == "staging"
IS_LOCAL = ENV_TYPE == "local"
IS_EDGE = ENV_TYPE == "edge" 

IS_MASTER = IS_PRODUCTION and ORIGIN_SERVER_ID.upper().startswith("MASTER")

if not IS_LOCAL and SECRET_KEY.strip() in ("", "local-dev-secret-key"):
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set in non-local environments."
    )


logger.info(f"Starting with ENV_TYPE={ENV_TYPE}, ORIGIN_SERVER_ID={ORIGIN_SERVER_ID}, IS_MASTER={IS_MASTER}, IS_EDGE={IS_EDGE}, DEBUG={DEBUG}")

DEEPL_API_KEY = os.getenv("DEEPL_API_KEY", "")


# -------------------------------------------------------------------
# Hosts & Networking
# -------------------------------------------------------------------

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_URLS", default=[])
# CORS_ALLOWED_URLS optional; fällt auf CSRF-Trust-Liste zurück (rückwärtskompatibel).
# Getrennte Env-Var erlaubt, CORS bewusst weiter zu öffnen ohne CSRF-Trust mitzuerweitern.
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_URLS", default=CSRF_TRUSTED_ORIGINS)
PUBLIC_ORIGIN = env("PUBLIC_ORIGIN", default="http://localhost:3000")

if not IS_LOCAL:
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_SSL_REDIRECT = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_REFERRER_POLICY = "same-origin"

SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not IS_LOCAL
CSRF_COOKIE_SECURE = not IS_LOCAL

# -------------------------------------------------------------------
# Applications
# -------------------------------------------------------------------

CORE_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    # Third-party
    "corsheaders",
    "rest_framework",
    "channels",
    "allauth",
    "allauth.mfa",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.microsoft",
    # Core app(s)
    "django_core_micha.invitations",
    "django_core_micha.auth",
    "django_core_micha.auditlog",
    "django_core_micha.notifications",
    "django_core_micha.messaging",
    "django_core_micha.onboarding",
    "django_core_micha.activity",
    "django_core_micha.offline",
]

INSTALLED_APPS = CORE_APPS.copy()

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # S198: set audit actor + request_id ContextVars for every request.
    # Must come after AuthenticationMiddleware so request.user is populated.
    "django_core_micha.auditlog.middleware.AuditlogActorMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    # Opt in with `ADMIN_MFA_REQUIRED = True` to require enrolled and
    # session-used MFA for admin superusers and staff. Each app decides;
    # the allauth-routed admin login is always on.
    # Placed AFTER AccountMiddleware so allauth-session state is available.
    "django_core_micha.auth.admin_mfa_middleware.AdminMfaRequiredMiddleware",
]

# Opt in to requiring enrolled TOTP/WebAuthn and an MFA-authenticated admin
# session for superusers and staff. Default False: each app decides. The
# allauth-routed admin login is always on.
ADMIN_MFA_REQUIRED = False

# S198: Retention window for AuditEvent rows (days). Override per-app via ENV.
AUDITLOG_RETENTION_DAYS = int(os.getenv("AUDITLOG_RETENTION_DAYS", "730"))

# ROOT_URLCONF / WSGI_APPLICATION / ASGI_APPLICATION / SITE_ID
# bleiben im Projekt (backend/settings.py), nicht im Core.


# -------------------------------------------------------------------
# Database
# -------------------------------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", default="db_build_dummy"),
        "USER": env("DB_USER", default="user_build_dummy"),
        "PASSWORD": env("DB_PASSWORD", default="pass_build_dummy"),
        "HOST": env("DB_HOST", default="db"),
        "PORT": env("DB_PORT", default="5432"),
        "OPTIONS": {
            "connect_timeout": 5,
            # TCP keepalives: detect a black-holed/dead peer on an ALREADY-OPEN
            # connection (connect_timeout only bounds establishing a NEW one). A
            # hung query on a connection whose peer stopped responding to TCP
            # probes self-terminates in ~keepalives_idle + keepalives_interval *
            # keepalives_count seconds instead of the OS-default (often minutes).
            # This does NOT affect healthy long-running queries (hram engine runs,
            # migrations) — keepalive probes only matter once the peer stops
            # answering, not based on query duration. Still not a statement_timeout.
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
        },
    }
}

# -------------------------------------------------------------------
# Channels / Redis
# -------------------------------------------------------------------

# Use the pub/sub layer, not the BRPOP-polling RedisChannelLayer: the latter
# raises a periodic `redis.exceptions.TimeoutError` ("Timeout reading from
# redis") on idle WS connections with current redis-py / Python 3.14, crashing
# the consumer (WSDISCONNECT loop). RedisPubSubChannelLayer uses a persistent
# SUBSCRIBE instead of polling and avoids this. All consumers use only group
# semantics (group_add/discard/send), which the pub/sub layer fully supports.
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.pubsub.RedisPubSubChannelLayer",
        "CONFIG": {
            "hosts": [(env("REDIS_HOST", default="redis"), 6379)],
        },
    },
}

# Session reads go to Redis (db 2 — db 0 is used by Channels + Celery broker,
# db 1 is commonly used by Celery result backends in consumer apps);
# writes still hit Postgres, so a Redis flush only costs cache misses, never logouts.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"redis://{env('REDIS_HOST', default='redis')}:6379/2",
        # Bound every Redis op app-wide: a stalled Redis must fail fast, not hang
        # requests until the gateway 504s. LAN Redis answers in <10ms; 2s is generous.
        "OPTIONS": {
            "socket_connect_timeout": 2,
            "socket_timeout": 2,
        },
    }
}
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"

PROJECT_NAME = env("PROJECT_NAME", default="Project")

# Shared notifications / onboarding. Consumer apps provide their own concrete
# notification model and may append domain-specific onboarding step keys.
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", default="")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", default="")
VAPID_CLAIM_EMAIL = env("VAPID_CLAIM_EMAIL", default="")
TURNSTILE_SITE_KEY = env("TURNSTILE_SITE_KEY", default="")
TURNSTILE_SECRET_KEY = env("TURNSTILE_SECRET_KEY", default="")
NOTIFICATION_MODEL = ""
ONBOARDING_EXTRA_STEP_KEYS = []

# Messaging consumers register their app key in their AppConfig and must provision
# a distinct ordered Fernet ring via sync-secrets/project settings, for example:
# MESSAGING_KEYRINGS = {"my_app": [env("MY_APP_MESSAGING_FERNET")]}
# During rotation deploy [new_primary, old_key, ...]; omit retired/empty keys.
# Shared rings are rejected by messaging registration.


# -------------------------------------------------------------------
# Email
# -------------------------------------------------------------------
from django_core_micha.settings._email_config import build_mailers, resolve_email_backend

# resend | console | "" (auto: console wenn IS_LOCAL/DEBUG, sonst resend)
EMAIL_PROVIDER = env("EMAIL_PROVIDER", default="").lower().strip()

_email_from_user = env("EMAIL_USER", default="")

_email_backend, _anymail_cfg = resolve_email_backend(
    provider=EMAIL_PROVIDER,
    is_local=IS_LOCAL,
    debug=DEBUG,
    resend_key=env("RESEND_API_KEY", default=""),
)
if _anymail_cfg:
    ANYMAIL = _anymail_cfg

MAILERS = build_mailers(_email_backend)

# API-Provider (resend) hat keinen EMAIL_USER → DEFAULT_FROM_EMAIL explizit setzen.
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default=_email_from_user)

# -------------------------------------------------------------------
# Templates (Projekt setzt DIRS / BASE_DIR)
# -------------------------------------------------------------------

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],  # wird im Projekt gesetzt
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

# -------------------------------------------------------------------
# Static / Media
# -------------------------------------------------------------------

STATIC_URL = "/static/"
MEDIA_URL = "/media/"

if IS_LOCAL:
    # Local dev should serve freshly built assets without requiring a backend restart.
    STORAGES = {
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"
        },
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
    }
    WHITENOISE_AUTOREFRESH = True
    WHITENOISE_USE_FINDERS = True
else:
    from django_core_micha.settings._static_files import immutable_file_test

    STORAGES = {
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        },
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
    }
    WHITENOISE_IMMUTABLE_FILE_TEST = immutable_file_test

# STATIC_ROOT / STATICFILES_DIRS / MEDIA_ROOT hängen von BASE_DIR ab
# und werden im Projekt gesetzt.


# -------------------------------------------------------------------
# Auth / Allauth / REST Framework
# -------------------------------------------------------------------

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Plattform-Default seit 2.12.0 (S70 Phase F): jede ViewSet/APIView ohne
    # explizites `permission_classes`-Attribute UND ohne `get_permissions()`-Override
    # bekommt deny-by-default. Public-Endpoints muessen `permission_classes =
    # [AllowAny]` (oder eine Subklasse) explizit setzen. Siehe
    # webapp-management/PLATFORM_PERMISSION_AUDIT.md fuer Audit-Trail je Konsument.
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "EXCEPTION_HANDLER": "django_core_micha.auth.exception_handler.custom_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "django_core_micha.auth.throttles.CoreAnonRateThrottle",
        "django_core_micha.auth.throttles.CoreUserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "100/day",
        "user": "10000/day",
        "sync_client": "1000/minute",
        "password_reset": "50/hour",
        "invite_anon": "30/hour",
        "invite_admin": "500/hour",
        "access_code_validate": "100/hour",
        "mfa_support_help": "5/hour",
        "recovery_login": "30/hour",
        # Per-target-email throttles (PerEmailScopedRateThrottle). Address
        # distributed attacks that bypass per-IP limits via proxy rotation.
        "email_register_request": "4/hour",
        "email_password_reset": "4/hour",
        "email_recovery_login": "4/hour",
        # S53: per-email cap on mfa_support_help. The per-IP limit
        # (`mfa_support_help: 5/hour` above) lets a proxy-rotating attacker
        # flood RecoveryRequest rows for a known target email.
        "email_mfa_support_help": "4/hour",
        # S52: per-access-code throttle for register_request and the
        # standalone /access-codes/validate endpoint
        # (PerAccessCodeScopedRateThrottle). Closes the gap where
        # `consume=False` validation lets one attacker probe one code many
        # times by rotating the target email.
        #
        # NB: register_request and /access-codes/validate SHARE this bucket
        # per-code by design — an attacker who exhausts one endpoint cannot
        # fall through to the other for fresh quota. The trade-off is that
        # a legitimate user who retries the same code across both flows
        # (typo on signup re-validate retry) consumes the bucket
        # combined. 10/hour leaves enough headroom for that.
        "access_code_probe": "10/hour",
        # DCM-ACT-2: calls per signed-in person that record that an area was
        # opened (activity/visits/). A repeated call is harmless; this only
        # bounds a broken or hostile client.
        "activity_visit": "600/hour",
        # DCM-PWA-1: device actions per signed-in person (offline.actions.run_action).
        # Ordinary calls without X-Action-Id are not counted.
        "device_action": "600/hour",
        # DCM-CHAT-50: dictation recordings per signed-in person (assistant dictation route).
        "assistant_dictation": "120/hour",
    },
}

# Remote MCP is disabled for every consumer unless an app explicitly configures
# its environment issuer, resource URL, registered clients, scope choices and
# read-only action allowlist.
DCM_ASSISTANT_MCP_ENABLED = False
DCM_ASSISTANT_MCP_ISSUER = ""
DCM_ASSISTANT_MCP_RESOURCE = ""
DCM_ASSISTANT_MCP_CONSENT_URL = ""
DCM_ASSISTANT_MCP_CLIENTS = {}
DCM_ASSISTANT_MCP_SCOPE_CHOICES = None
DCM_ASSISTANT_MCP_ACTIONS = ()

SECURITY_LEVELS = ("anon", "recovery", "basic", "strong")

# Per App konfigurierbar (in Projektsettings überschreibbar)
SECURITY_DEFAULT_LEVEL = env("SECURITY_DEFAULT_LEVEL", default="basic")
RECOVERY_REQUEST_TTL_MINUTES = env("RECOVERY_REQUEST_TTL_MINUTES", default=30)
# Admin invite links remain valid for this many days (in Projektsettings überschreibbar).
INVITE_LINK_TIMEOUT_DAYS = env("INVITE_LINK_TIMEOUT_DAYS", default=30)



# A person deletes the own account (DCM-AUTH-19, docs/design/account-deletion.md).
# Off by default. Switching it on needs the app's part: the dotted path to its subclass of
# django_core_micha.auth.account_deletion.AccountDeletionPolicy. Needs
# django_core_micha.auditlog. An app with billing names the address of its subscription page in
# ACCOUNT_DELETION_SUBSCRIPTION_PATH (where a person settles a running subscription or an
# unfinished payment); an app with paid AI (DCM_AI_PAID) must, a free app without it leads to
# "/". A system check reports a switch without the part, the audit log or that address at the start.
ACCOUNT_DELETION_ENABLED = False
ACCOUNT_DELETION_POLICY = None
ACCOUNT_DELETION_SUBSCRIPTION_PATH = None

ACCOUNT_ADAPTER = "django_core_micha.auth.adapters.CoreAccountAdapter"
MFA_ADAPTER = "django_core_micha.auth.adapters.CoreMFAAdapter"
SOCIALACCOUNT_ADAPTER = "django_core_micha.auth.adapters.InvitationOnlySocialAdapter"

ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {'email'}

ACCOUNT_SIGNUP_FIELDS = ['email*']
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_EMAIL_VERIFICATION = "optional"
# Apps may opt out by setting this to False.
ACCOUNT_EMAIL_NOTIFICATIONS = True

# S212 — Brute-Force + Credential-Stuffing-Mitigation via allauth built-in rate limiter.
# Backed by Django cache. Disabled locally so dev/test flows are not disrupted and
# test isolation is trivial.
#
# IMPORTANT: actions that allauth evaluates in an ANONYMOUS context (login_failed,
# login, signup, password_reset, confirm_email) must NOT use the `/user` rate key —
# allauth raises ImproperlyConfigured("ratelimit configured per user but used
# anonymously") at request time, which surfaces as a 500 on every login. Use `/ip`
# and/or `/key` (the submitted identifier) for those. `/user` is only valid for
# actions that require an authenticated user (reauthenticate, manage_email).
# Action names MUST match allauth's canonical keys (see
# allauth.account.app_settings.RATE_LIMITS) — allauth merges this dict over its
# defaults and silently ignores unknown keys, so a typo (e.g. "password_reset"
# instead of "reset_password") means the custom limit is never applied.
ACCOUNT_RATE_LIMITS_DEFAULTS = {
    "login_failed":   "5/5m/ip,10/h/key",
    "login":          "30/m/ip",
    "signup":         "10/h/ip",
    "reset_password": "5/h/ip,3/h/key",
    "reauthenticate": "10/m/user",
    "confirm_email":  "3/h/key",
    "manage_email":   "10/h/user",
}
if not IS_LOCAL:
    ACCOUNT_RATE_LIMITS = ACCOUNT_RATE_LIMITS_DEFAULTS

# Changes that can take over an account (e-mail addresses, a first password,
# connecting and disconnecting Google or Microsoft) need a confirmation that is at most five
# minutes old; passkeys and two-step settings need it in the library already. The ways to
# confirm: the password, a code by mail to a confirmed address, a passkey, the authenticator
# app, a recovery code. The code has six digits, is valid for 10 minutes and takes five wrong
# tries. Signing in with a code stays off (ACCOUNT_LOGIN_BY_CODE_ENABLED). See
# docs/design/reauthentication.md.
ACCOUNT_REAUTHENTICATION_REQUIRED = True
ACCOUNT_REAUTHENTICATION_TIMEOUT = 300
ACCOUNT_LOGIN_BY_CODE_FORMAT = {"length": 6, "numeric": True, "dashed": False}
ACCOUNT_LOGIN_BY_CODE_TIMEOUT = 600
ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS = 5

LOGIN_REDIRECT_URL = "/"
ACCOUNT_DEFAULT_HTTP_PROTOCOL = "https"

ACCOUNT_SIGNUP_FIELDS = [
    "email*",
]

MFA_WEBAUTHN_RP_NAME = env("MFA_WEBAUTHN_RP_NAME", default="Project")
MFA_SUPPORTED_TYPES = ["webauthn", "totp", "recovery_codes"]  # optional, falls du später mehr MFA willst

MFA_PASSKEY_LOGIN_ENABLED = True
# Allow http://localhost origins in local dev without requiring HTTPS.
# fido2 normally rejects non-HTTPS origins; this bypasses that check locally.
MFA_WEBAUTHN_ALLOW_INSECURE_ORIGIN = IS_LOCAL

SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True

SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_QUERY_EMAIL = True
SOCIALACCOUNT_EMAIL_REQUIRED = True
SOCIALACCOUNT_LOGIN_ON_GET = False  # S11: require POST + CSRF for social-login initiation


SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "APP": {
            "client_id": env("GOOGLE_CLIENT_ID", default=""),
            "secret": env("GOOGLE_SECRET", default=""),
            "key": "",
        },
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        "EMAIL_AUTHENTICATION": True,
    },
    "microsoft": {
        "APP": {
            "client_id": env("MICROSOFT_CLIENT_ID", default=""),
            "secret": env("MICROSOFT_SECRET", default=""),
            "key": "",
        },
        "SCOPE": ["User.Read"],
        "AUTH_PARAMS": {
            "prompt": "select_account",
        },
    },
}

# App-level auth capability switches.
# Projects can override selected keys in their own settings.py.
AUTH_METHODS = {
    "password_login": True,
    "password_reset": True,
    "password_change": True,
    "social_login": True,
    "social_providers": ["google", "microsoft"],
    "passkey_login": True,
    "passkeys_manage": True,
    "mfa_totp": True,
    "mfa_recovery_codes": True,
}



HEADLESS_ONLY = False
HEADLESS_CLIENTS = ["browser"]
HEADLESS_FRONTEND_URLS = {
    "account_confirm_email": f"{PUBLIC_ORIGIN}/email-verify/{{key}}",
    "account_reset_password": f"{PUBLIC_ORIGIN}/reset-request-password",
    "account_reset_password_from_key": f"{PUBLIC_ORIGIN}/password-reset/{{key}}",
    "account_signup": f"{PUBLIC_ORIGIN}/signup",
    "socialaccount_login_error": f"{PUBLIC_ORIGIN}/login?social=error",
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = list(default_headers) + [
    "X-Admin-Token",
    "X-CSRFToken",
    # DCM-PWA-1: headers of a device action (offline.actions.run_action).
    "X-Action-Id",
    "X-Action-Time",
    "X-Device-Time",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Europe/Zurich"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# -------------------------------------------------------------------
# Logging
# -------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_pii": {
            "()": "django_core_micha.logging_filters.SensitiveDataFilter",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["redact_pii"],
        },
    },
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO"},
        "django_core_micha": {"handlers": ["console"], "filters": ["redact_pii"]},
        "uvicorn.access": {"filters": ["redact_pii"]},
        "backend": {  # fest, weil du immer 'backend' nutzt
            "handlers": ["console"],
            "level": "DEBUG" if DEBUG else "INFO",
        },
    },
}
