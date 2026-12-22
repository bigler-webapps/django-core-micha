"""Which entries of the configuration state are purchasable and which of their features count."""
import pytest

from django_core_micha.billing.purchase_catalogue import declared_features, entries, entry, features_of
from django_core_micha.billing.tests.purchase_support import CATALOGUE, FEATURES, SUBSCRIPTION, TEAM, setup_central

pytestmark = pytest.mark.django_db


def test_entries_of_other_kinds_are_ignored(monkeypatch, settings, tmp_path):
    others = [dict(SUBSCRIPTION, id="weekly", kind="weekly"), dict(SUBSCRIPTION, id="annual", kind="annual")]
    setup_central(monkeypatch, settings, tmp_path, catalogue=[*others, *CATALOGUE])
    assert [row["id"] for row in entries()] == ["personal", "tokens-200", "trial"]
    assert entry("weekly") is None
    assert entry("annual") is None


def test_a_team_entry_needs_a_whole_number_of_members(monkeypatch, settings, tmp_path):
    invalid = [{key: value for key, value in TEAM.items() if key != "max_members"} | {"id": "no-cap"},
               *(dict(TEAM, id=f"cap-{index}", max_members=value)
                 for index, value in enumerate((0, -1, 2.5, "3", True, None)))]
    setup_central(monkeypatch, settings, tmp_path, catalogue=[*invalid, TEAM, dict(TEAM, id="alone", max_members=1)])
    assert [row["id"] for row in entries()] == ["team", "alone"]


def test_malformed_entries_are_skipped(monkeypatch, settings, tmp_path):
    malformed = [None, "personal", [], {}, dict(SUBSCRIPTION, id=""), dict(SUBSCRIPTION, id=5),
                 dict(SUBSCRIPTION, id="no-kind", kind=None), dict(SUBSCRIPTION, id="no-prices", prices=None),
                 dict(SUBSCRIPTION, id="price-list", prices=[1000])]
    setup_central(monkeypatch, settings, tmp_path, catalogue=[*malformed, SUBSCRIPTION])
    assert [row["id"] for row in entries()] == ["personal"]


def test_features_are_filtered_by_the_declaration(monkeypatch, settings, tmp_path):
    setup_central(monkeypatch, settings, tmp_path,
                  catalogue=[dict(SUBSCRIPTION, features=["voice", "undeclared", "export"])])
    assert features_of(entry("personal")) == ["export", "voice"]
    assert features_of(None) == []
    assert features_of(dict(SUBSCRIPTION, features="export")) == []
    settings.DCM_BILLING_FEATURES = [{"key": "voice", "label": "Voice"}]
    assert features_of(entry("personal")) == ["voice"]


def test_invalid_and_repeated_declarations_are_skipped(settings):
    settings.DCM_BILLING_FEATURES = [*FEATURES, FEATURES[0], "export", {"key": "", "label": "Empty"},
                                     {"key": "unlabelled"}]
    assert declared_features() == FEATURES
