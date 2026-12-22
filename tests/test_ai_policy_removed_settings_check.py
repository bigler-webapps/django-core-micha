import pytest
from django.core.checks.registry import registry
from django.test import override_settings

from django_core_micha.ai_policy.checks import REMOVED_SETTINGS, removed_settings_check


@pytest.mark.parametrize("name,work_order", REMOVED_SETTINGS)
def test_each_removed_setting_that_is_still_set_is_an_error_naming_it_and_its_work_order(name, work_order):
    with override_settings(**{name: "anything.dotted.path"}):
        errors = removed_settings_check(None)
    assert [error.id for error in errors] == ["dcm_ai_policy.E001"]
    assert name in errors[0].msg and work_order in errors[0].msg


# The assistant settings that the central model release replaced.
ASSISTANT_RELEASE_SETTINGS = (
    "DCM_ASSISTANT_CATALOGUE",
    "DCM_ASSISTANT_ENTRY_ALLOWED",
    "DCM_ASSISTANT_AVAILABILITY",
    "DCM_ASSISTANT_DEFAULT_LEVEL",
    "DCM_ASSISTANT_MODEL_LEVELS",
    "DCM_ASSISTANT_COST_TO_TOKENS",
    "DCM_ASSISTANT_COST_LIMIT",
    "DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE",
)


@pytest.mark.parametrize("name", ASSISTANT_RELEASE_SETTINGS)
def test_each_replaced_assistant_setting_is_an_error_naming_it_with_the_shared_work_order(name):
    tags = dict(REMOVED_SETTINGS)
    assert name in tags
    # All of them were removed together, so their messages carry the same work order tag.
    assert len({tags[setting] for setting in ASSISTANT_RELEASE_SETTINGS}) == 1
    with override_settings(**{name: {"anything": "still set"}}):
        errors = removed_settings_check(None)
    assert [error.id for error in errors] == ["dcm_ai_policy.E001"]
    assert name in errors[0].msg and tags[name] in errors[0].msg


def test_replaced_assistant_settings_set_together_give_one_error_each():
    with override_settings(**{name: None for name in ASSISTANT_RELEASE_SETTINGS}):
        errors = removed_settings_check(None)
    assert len(errors) == len(ASSISTANT_RELEASE_SETTINGS)
    assert all(any(name in error.msg for error in errors) for name in ASSISTANT_RELEASE_SETTINGS)


# The settings removed by DCM-CHAT-47 are checked one by one in assistant/tests/test_removed_settings.py.


def test_the_check_is_registered_by_the_app_and_silent_when_nothing_removed_is_set():
    assert removed_settings_check(None) == []
    assert removed_settings_check in registry.registered_checks


@pytest.mark.django_db
def test_selling_state_without_the_billing_app_is_error_e002(monkeypatch):
    from django.apps import apps

    from django_core_micha.ai_policy.checks import selling_requires_billing_check
    from tests.ai_config_support import SELLING, store_config

    store_config(catalogue=SELLING)
    assert selling_requires_billing_check in registry.registered_checks
    assert selling_requires_billing_check(None) == []  # the test settings install billing

    real = apps.is_installed
    monkeypatch.setattr(apps, "is_installed",
                        lambda name: False if name == "django_core_micha.billing" else real(name))
    assert [error.id for error in selling_requires_billing_check(None)] == ["dcm_ai_policy.E002"]


@pytest.mark.django_db
def test_non_selling_state_without_the_billing_app_passes(monkeypatch):
    from django.apps import apps

    from django_core_micha.ai_policy.checks import selling_requires_billing_check
    from tests.ai_config_support import store_config

    store_config(catalogue=[])
    real = apps.is_installed
    monkeypatch.setattr(apps, "is_installed",
                        lambda name: False if name == "django_core_micha.billing" else real(name))
    assert selling_requires_billing_check(None) == []
