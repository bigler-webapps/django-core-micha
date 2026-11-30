import copy
import pytest
from django.test import override_settings
from django_core_micha.ai_policy.masking import apply_masking, get_masking_profile
from django_core_micha.ai_policy.policy import PolicyError, refresh_policy

pytestmark = pytest.mark.django_db


def publication(revision=1):
    def rule():
        return {"action": "mask", "restorable": False}
    return {"schema": 1, "revision": revision, "environment": "test", "profiles": {
        "baseline": {"id": "baseline", "version": 1, "includes": [], "detectors": ["deterministic"],
                     "types": {k: rule() for k in ("birth_date", "iban", "bank_account_number", "card_number")}, "name_restoration": "none"},
        "context": {"id": "context", "version": 2, "includes": ["baseline"], "detectors": ["deterministic", "local_context"],
                    "types": {k: rule() for k in ("person_name", "address", "phone", "email")}, "name_restoration": "none"}}}


@override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="app", DCM_AI_POLICY_ENVIRONMENT="test")
def test_independent_revision_identity_and_conflicts():
    assert apply_masking(publication(2))
    same = publication(2)
    same["profiles"]["context"]["detectors"].reverse()
    assert not apply_masking(same)
    assert not apply_masking(publication(1))
    bad = copy.deepcopy(same)
    bad["profiles"]["context"]["version"] = 3
    with pytest.raises(PolicyError):
        apply_masking(bad)
    assert get_masking_profile("context").revision == 2
    assert "iban" in get_masking_profile("context").types
    with override_settings(DCM_AI_POLICY_APP_ID="other"):
        assert get_masking_profile("baseline") is None


@override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="app", DCM_AI_POLICY_ENVIRONMENT="test")
def test_ack_after_application_and_legacy_fallback(django_capture_on_commit_callbacks):
    model = {"app_id": "app", "environment": "test", "revision": 4,
             "allowed": {"source": ["model"]}, "standard": {"source_id": "source", "model_id": "model"}}
    class Transport:
        payload = {**model, "masking": publication(7)}
        calls = []
        def get(self): return self.payload
        def applied(self, revision, masking_revision=None):
            assert get_masking_profile("baseline").revision == 7
            self.calls.append((revision, masking_revision))
    transport = Transport()
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    assert transport.calls == [(4, 7)]
    transport.payload = {**model, "masking": {"schema": 1}}
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    assert transport.calls[-1] == (4, None)
    assert get_masking_profile("baseline").revision == 7
    class Legacy:
        def get(self): return {**model, "masking": publication(7)}
        def applied(self, revision): self.revision = revision
    legacy = Legacy()
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=legacy, force=True)
    assert legacy.revision == 4


@pytest.mark.django_db(transaction=True)
@override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="rollback-app", DCM_AI_POLICY_ENVIRONMENT="test")
def test_rollback_never_acknowledges():
    from django.db import transaction
    class Transport:
        calls = []
        def get(self):
            return {"app_id": "rollback-app", "environment": "test", "revision": 4,
                    "allowed": {"source": ["model"]}, "standard": {"source_id": "source", "model_id": "model"},
                    "masking": publication(7)}
        def applied(self, *args, **kwargs): self.calls.append((args, kwargs))
    transport = Transport()
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            refresh_policy(transport=transport, force=True)
            raise RuntimeError("rollback")
    assert transport.calls == []
    assert get_masking_profile("baseline") is None
