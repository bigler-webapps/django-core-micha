"""The receipt consent is kept per provider: it counts only while it covers every provider the app discloses now."""
import json
from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory, override_settings
from django.utils import timezone

from django_core_micha.auditlog.models import AuditEvent
from django_core_micha.receipts import reader, views
from django_core_micha.receipts.consent import grant, has_consent, import_consents, revoke, state
from django_core_micha.receipts.errors import ReceiptError
from django_core_micha.receipts.models import ReceiptConsent

from .test_receipts import fake_result, image_bytes, payload

pytestmark = pytest.mark.django_db

BOTH = ["openai", "anthropic"]


def person(name="consent-person"):
    return get_user_model().objects.create_user(username=name, password="x")


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(reader, "prepare", lambda content: seen.append("prepare") or pytest.fail("file was prepared"))
    monkeypatch.setattr(reader, "extract_document", lambda *a, **k: seen.append("provider") or fake_result(payload()))
    return seen


def consent_response(account, method="get", **kwargs):
    request = getattr(RequestFactory(), method)("/consent/", **kwargs)
    request.user = account
    return views.consent_view(request)


def consent_route(account, method="get", **kwargs):
    return json.loads(consent_response(account, method, **kwargs).content)


def read_route(account):
    upload = SimpleUploadedFile("receipt.png", image_bytes(), content_type="image/png")
    request = RequestFactory().post("/read/", data={"file": upload})
    request.user = account
    return views.read_view(request)


def test_a_consent_for_one_provider_does_not_count_once_a_second_is_disclosed(calls):
    account = person()
    grant(account)
    assert has_consent(account) and consent_route(account)["granted"] is True
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=BOTH):
        assert not has_consent(account)
        body = consent_route(account)
        assert body["granted"] is False and body["granted_at"] and body["revoked_at"] is None
        with pytest.raises(ReceiptError, match="consent_required"):
            reader.read_receipts(account, b"not even a file")
        response = read_route(account)
        assert response.status_code == 403 and json.loads(response.content) == {"code": "consent_required"}
        assert calls == []
        assert consent_route(account, "post")["granted"] is True
        assert has_consent(account)
        assert ReceiptConsent.objects.get(user=account).providers == sorted(BOTH)


def test_agreeing_again_lets_the_reading_through(monkeypatch):
    account = person()
    grant(account)
    seen = []
    monkeypatch.setattr(reader, "extract_document", lambda *a, **k: seen.append("provider") or fake_result(payload()))
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=BOTH):
        with pytest.raises(ReceiptError, match="consent_required"):
            reader.read_receipts(account, image_bytes())
        grant(account)
        assert reader.read_receipts(account, image_bytes())[0]["merchant"] == "Cafe"
    assert seen == ["provider"]


def test_fewer_disclosed_providers_keep_the_consent():
    account = person()
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=BOTH):
        grant(account)
    assert has_consent(account) and state(account)["granted"] is True
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=["anthropic"]):
        assert has_consent(account)


@pytest.mark.parametrize("disclosed", [[], "openai", None, ["openai", 5], ["unknown"]])
def test_an_invalid_provider_list_counts_as_no_consent(calls, disclosed):
    account = person()
    grant(account)
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=disclosed):
        assert not has_consent(account)
        assert consent_route(account)["granted"] is False
        with pytest.raises(ReceiptError, match="consent_required"):
            reader.read_receipts(account, image_bytes())
        assert read_route(account).status_code == 403
        assert calls == []  # no file prepared, no provider called


@pytest.mark.parametrize("disclosed", [[], "openai", None, ["openai", 5], ["unknown"]])
def test_granting_while_the_provider_list_is_invalid_stores_nothing(disclosed):
    known, fresh = person("grant-known"), person("grant-fresh")
    grant(known)
    before = ReceiptConsent.objects.values().get(user=known)
    events = AuditEvent.objects.count()
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=disclosed):
        assert grant(known).pk == before["id"]
        assert grant(fresh).pk is None
        assert consent_route(known, "post")["granted"] is False
        assert consent_route(fresh, "post")["granted"] is False
    assert ReceiptConsent.objects.values().get(user=known) == before
    assert not ReceiptConsent.objects.filter(user=fresh).exists()
    assert AuditEvent.objects.count() == events


def test_without_policy_a_provider_that_is_not_disclosed_is_refused(monkeypatch):
    account = person()
    seen = []
    monkeypatch.setattr(reader, "extract_document", lambda *a, **k: seen.append("provider") or fake_result(payload()))
    with override_settings(DCM_RECEIPTS_PROVIDER="anthropic", DCM_RECEIPTS_DISCLOSED_PROVIDERS=["openai"]):
        grant(account)
        assert has_consent(account)
        with pytest.raises(ReceiptError, match="provider_unavailable"):
            reader.read_receipts(account, image_bytes())
    assert seen == []


@pytest.mark.parametrize("stored", [None, [], "openai", {"openai": True}])
def test_a_row_without_providers_counts_as_no_consent(calls, stored):
    account = person()
    granted_at = timezone.now() - timedelta(days=30)
    ReceiptConsent.objects.create(user=account, granted_at=granted_at, source="user", providers=stored)
    assert not has_consent(account)
    body = consent_route(account)
    assert body["granted"] is False and body["granted_at"] == granted_at.isoformat()
    with pytest.raises(ReceiptError, match="consent_required"):
        reader.read_receipts(account, image_bytes())
    assert read_route(account).status_code == 403
    assert calls == []
    row = ReceiptConsent.objects.get(user=account)  # nothing filled in by guess, nothing deleted
    assert (row.granted_at, row.revoked_at, row.source, row.providers) == (granted_at, None, "user", stored)


@pytest.mark.parametrize("sent", [{"providers": BOTH}, {"providers": "anthropic"}])
def test_a_request_body_cannot_name_providers(sent):
    account = person()
    assert consent_response(account, "post", data=json.dumps(sent), content_type="application/json").status_code == 200
    assert consent_response(account, "post", data=sent).status_code == 200
    assert ReceiptConsent.objects.get(user=account).providers == ["openai"]
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=BOTH):
        assert not has_consent(account)


def test_an_import_covers_only_the_providers_it_names():
    plain, named = person("import-plain"), person("import-named")
    at = timezone.now()
    assert import_consents([(plain, at)]) == {"created": 1, "skipped": 0}
    assert import_consents([(named, at)], providers=["openai"]) == {"created": 1, "skipped": 0}
    assert not has_consent(plain) and has_consent(named)
    assert ReceiptConsent.objects.get(user=plain).providers == []
    assert ReceiptConsent.objects.get(user=named).providers == ["openai"]
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=BOTH):
        assert not has_consent(named)


def test_a_newer_import_adds_providers_and_never_lowers_a_grant():
    account = person()
    first = timezone.now() - timedelta(days=2)
    import_consents([(account, first)], providers=BOTH)
    import_consents([(account, first + timedelta(days=1))], providers=["openai"])
    assert ReceiptConsent.objects.get(user=account).providers == sorted(BOTH)
    import_consents([(account, first - timedelta(days=1))], providers=["anthropic"])  # older: skipped
    assert ReceiptConsent.objects.get(user=account).providers == sorted(BOTH)


def test_a_newer_import_adds_a_provider_the_row_lacks():
    account = person()
    first = timezone.now() - timedelta(days=2)
    import_consents([(account, first)], providers=["openai"])
    import_consents([(account, first + timedelta(days=1))], providers=["anthropic"])
    assert ReceiptConsent.objects.get(user=account).providers == sorted(BOTH)


def test_a_newer_import_on_a_revoked_consent_starts_over():
    account = person()
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=BOTH):
        grant(account)
    revoke(account)
    import_consents([(account, timezone.now() + timedelta(days=1))], providers=["openai"])
    assert ReceiptConsent.objects.get(user=account).providers == ["openai"]


def test_a_newer_import_on_an_active_row_without_providers_stores_the_imported_ones():
    account = person()
    first = timezone.now() - timedelta(days=2)
    ReceiptConsent.objects.create(user=account, granted_at=first, source="user", providers=None)
    import_consents([(account, first + timedelta(days=1))], providers=["openai"])
    assert ReceiptConsent.objects.get(user=account).providers == ["openai"]


@pytest.mark.parametrize("bad", ["openai", ["unknown"], [5]])
def test_an_import_with_anything_but_known_provider_names_raises(bad):
    account = person()
    with pytest.raises(ValueError):
        import_consents([(account, timezone.now())], providers=bad)
    assert not ReceiptConsent.objects.exists()


def test_the_audit_record_of_an_import_carries_the_providers():
    account = person()
    first = timezone.now() - timedelta(days=2)
    import_consents([(account, first)], providers=["openai"])
    created = AuditEvent.objects.get(event_type="dcm_receipts.receiptconsent.created")
    assert created.metadata["after"]["providers"] == ["openai"]
    import_consents([(account, first + timedelta(days=1))], providers=["anthropic"])
    updated = AuditEvent.objects.get(event_type="dcm_receipts.receiptconsent.updated")
    assert updated.metadata["changes"]["providers"] == {"from": ["openai"], "to": sorted(BOTH)}


def test_an_import_with_nothing_to_import_makes_no_query(django_assert_num_queries):
    with django_assert_num_queries(0):
        assert import_consents([]) == {"created": 0, "skipped": 0}
        assert import_consents(iter(()), providers=["openai"]) == {"created": 0, "skipped": 0}


def test_the_audit_record_carries_the_providers():
    account = person()
    grant(account)
    created = AuditEvent.objects.get(event_type="dcm_receipts.receiptconsent.created")
    assert created.metadata["after"]["providers"] == ["openai"]
    assert created.metadata["changes"]["providers"] == {"from": None, "to": ["openai"]}
    with override_settings(DCM_RECEIPTS_DISCLOSED_PROVIDERS=BOTH):
        grant(account)
    updated = AuditEvent.objects.get(event_type="dcm_receipts.receiptconsent.updated")
    assert updated.metadata["changes"]["providers"] == {"from": ["openai"], "to": sorted(BOTH)}


@pytest.mark.django_db(transaction=True)
def test_the_new_migration_applies_to_a_table_with_rows_and_leaves_them_as_they_are():
    app, before, after = "dcm_receipts", "0001_initial", "0002_receiptconsent_providers"
    try:
        executor = MigrationExecutor(connection)
        executor.migrate([(app, before)])
        old_apps = executor.loader.project_state([(app, before)]).apps
        User = old_apps.get_model(*settings.AUTH_USER_MODEL.split("."))
        Consent = old_apps.get_model(app, "ReceiptConsent")
        owner = User.objects.create(username="migration-consent")
        granted = timezone.now() - timedelta(days=9)
        row = Consent.objects.create(user_id=owner.pk, granted_at=granted, source="user")
        executor = MigrationExecutor(connection)
        executor.migrate([(app, after)])
        new_apps = executor.loader.project_state([(app, after)]).apps
        kept = new_apps.get_model(app, "ReceiptConsent").objects.get(pk=row.pk)
        assert (kept.user_id, kept.granted_at, kept.revoked_at, kept.source, kept.providers) == (
            owner.pk, granted, None, "user", None)
    finally:
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
