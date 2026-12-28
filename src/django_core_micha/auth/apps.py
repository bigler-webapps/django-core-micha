# src/django_core_micha/auth/apps.py
from django.apps import AppConfig

class CoreAuthConfig(AppConfig):
    name = 'django_core_micha.auth'
    label = "django_core_micha_auth"

    def ready(self):
        import django_core_micha.auth.signals
        from django.apps import apps as django_apps
        from django_core_micha.auth.admin_login import secure_default_admin_site
        from django_core_micha.auth.drf_throttle_identity import (
            install_stock_throttle_identity,
        )

        secure_default_admin_site()
        install_stock_throttle_identity()
        if django_apps.is_installed("allauth.account"):
            from django_core_micha.auth.reauthentication import (
                install_code_try_limit,
                install_no_resume_of_refused_change,
            )

            install_code_try_limit()
            install_no_resume_of_refused_change()

        # DCM-AUTH-19: a person deletes the own account. The check reports at the start
        # a switch without the app's part (or in an app with billing); the module's
        # receivers write the confirmation of a new sign-in (they connect on import).
        from django.core.checks import register

        from django_core_micha.auth import account_deletion, account_deletion_confirmation  # noqa: F401

        register(account_deletion.configuration_check)
        if django_apps.is_installed("allauth.mfa"):
            from django_core_micha.auth.signals import connect_mfa_signals
            connect_mfa_signals()

        # DCM-PERF-1: connect the auth-policy cache invalidation receiver at
        # startup, in every process — not just processes that happen to have
        # already called get_or_create_auth_policy() once. Without this, a
        # process that only ever WRITES the policy row (a management command,
        # a migration) would never register the receiver and its writes
        # would go unnoticed by every other process's cache until TTL expiry.
        from django_core_micha.auth.policy import (
            _connect_auth_policy_cache_signals,
            get_auth_policy_model,
        )
        policy_model = get_auth_policy_model()
        if policy_model is not None:
            _connect_auth_policy_cache_signals(policy_model)
