import copy

import pytest
import yaml
from django.test import override_settings

from django_core_micha.billing.config import load_billing_config
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot, validate_offer_snapshot
from django_core_micha.billing.published_prices import price_reference
from django_core_micha.billing.views import _plans

pytestmark = pytest.mark.django_db


def offer(**changes):
    result = {"key": "personal", "kind": "subscription", "name": "Personal", "tax_code": "tx",
              "token_allowance": 50, "monthly_allowance": 70,
              "prices": {"month": {"chf": 1000, "eur": 900}, "year": {"chf": 10000, "eur": 8500}}}
    result.update(changes)
    return result


def team_offer():
    return {"key": "team_5", "kind": "team_subscription", "name": "Team 5", "tax_code": "tx",
            "seats": 5, "monthly_allowance": 10000,
            "prices": {"month": {"chf": 12000, "eur": 11000},
                       "year": {"chf": 120000, "eur": 110000}}}


def test_recurring_team_publication_and_projection(tmp_path):
    from django_core_micha.billing.models import PublishedPriceIdentity
    from hashlib import sha256

    with write_config(tmp_path):
        snapshot, _ = accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=7,
                                                          content={"offers": [team_offer()]})
        month, year = load_billing_config().plans
        assert [(p.kind, p.interval, p.seats, p.token_allowance, p.offer_revision) for p in (month, year)] == [
            ("team_subscription", "month", 5, 10000, 7), ("team_subscription", "year", 5, 10000, 7)]
        assert _plans() == []
        rows = _plans(team_subscriptions=True)
        assert [(r["interval"], r["credit_per_month"], r["prices"]) for r in rows] == [
            ("month", 10000, {"chf": 12000, "eur": 11000}),
            ("year", 10000, {"chf": 120000, "eur": 110000})]
        assert PublishedPriceIdentity.objects.filter(catalogue=snapshot).count() == 4
    expected = "dcmp_" + sha256(b"maana|team_5|year|chf|7|120000").hexdigest()[:40]
    assert price_reference("maana", "team_5", "year", "chf", 7, 120000) == expected


@pytest.mark.parametrize("change", [
    {"seats": 0}, {"monthly_allowance": 0}, {"monthly_allowance": None},
    {"token_allowance": 10000}, {"term_months": 12},
    {"prices": {"once": {"chf": 12000}}}, {"prices": {"month": {"eur": 11000}}},
])
def test_recurring_team_rejects_invalid_or_ambiguous_contract(change):
    with pytest.raises(ValueError):
        validate_offer_snapshot({"offers": [dict(team_offer(), **change)]}, "offers", 7)


def test_recurring_team_requires_explicit_monthly_allowance_and_offers_scope():
    item = team_offer()
    del item["monthly_allowance"]
    with pytest.raises(ValueError):
        validate_offer_snapshot({"offers": [item]}, "offers", 7)
    with pytest.raises(ValueError):
        validate_offer_snapshot({"offers": [team_offer()]}, "packages", 7)
    item = team_offer()
    item["prices"] = {"month": {"chf": 12000}}
    plan, = validate_offer_snapshot({"offers": [item]}, "offers", 7)
    assert plan.token_allowance == 10000 and plan.prices == {"chf": 12000}


def write_config(tmp_path, **extra):
    path = tmp_path / "billing.yaml"
    path.write_text(yaml.safe_dump({"app": "sample", "catalogue": "published", "token_rates": {}, **extra}), encoding="utf-8")
    return override_settings(DCM_BILLING_APP="sample", DCM_BILLING_FILE=path)


def test_empty_published_catalogue_and_independent_prices(tmp_path):
    with write_config(tmp_path):
        assert load_billing_config().plans == ()
        accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=7, content={"offers": [offer()]})
        package = {"key": "topup", "kind": "token_package", "name": "Tokens", "tax_code": "tx",
                   "tokens": 300, "prices": {"once": {"chf": 550, "eur": 430}}}
        accept_validated_catalogue_snapshot(app="sample", scope="packages", revision=3, content={"offers": [package]})
        cfg = load_billing_config()
        month, year, topup = cfg.plans
        assert cfg.currency is None
        assert month.prices == {"chf": 1000, "eur": 900} and month.token_allowance == 50
        assert year.prices == {"chf": 10000, "eur": 8500} and year.token_allowance == 70
        assert year.cadence == "monthly_installments" and year.interval == "year" and year.offer_revision == 7
        assert topup.prices == {"chf": 550, "eur": 430} and topup.tokens == 300


def test_missing_eur_and_team_limits():
    team = {"key": "team", "kind": "team_package", "name": "Team", "tax_code": "tx",
            "seats": 5, "term_months": 12, "token_allowance": 100,
            "prices": {"once": {"chf": 3000}}}
    plan, = validate_offer_snapshot({"offers": [team]}, "packages", 1)
    assert plan.prices == {"chf": 3000} and plan.seats == 5 and plan.token_allowance == 100


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, 2147483648])
@pytest.mark.parametrize("currency", ["chf", "eur"])
def test_reject_invalid_amounts(bad, currency):
    item = offer()
    item["prices"]["month"][currency] = bad
    with pytest.raises(ValueError):
        validate_offer_snapshot({"offers": [item]}, "offers", 1)


@pytest.mark.parametrize("change", [
    {"unknown": 1}, {"monthly_allowance": None}, {"monthly_allowance": {"chf": 1}},
    {"prices": {"year": {"chf": 10, "usd": 8}}},
    {"prices": {"year": {"eur": 8}}}, {"prices": {"year": {"chf": 10, "eur": 0}}},
])
def test_reject_unknown_fields_and_invalid_shared_values(change):
    with pytest.raises(ValueError):
        validate_offer_snapshot({"offers": [offer(**change)]}, "offers", 1)


def test_annual_allowance_required():
    item = offer()
    del item["monthly_allowance"]
    with pytest.raises(ValueError, match="monthly_allowance"):
        validate_offer_snapshot({"offers": [item]}, "offers", 1)


def test_invalid_new_snapshot_leaves_prior_value(tmp_path):
    first = {"offers": [offer()]}
    with write_config(tmp_path):
        accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=1, content=first)
        invalid = copy.deepcopy(first)
        invalid["offers"][0]["prices"]["year"]["eur"] = 0
        with pytest.raises(ValueError):
            accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=2, content=invalid)
        assert load_billing_config().plans[1].offer_revision == 1
        assert load_billing_config().plans[1].prices["eur"] == 8500


def test_opt_in_rejects_legacy_and_unknown_keys(tmp_path):
    with write_config(tmp_path, currency="chf", plans=[]), pytest.raises(ValueError):
        load_billing_config()


def test_opt_in_rejects_an_unknown_top_level_key(tmp_path):
    with write_config(tmp_path, unexpected=True), pytest.raises(ValueError):
        load_billing_config()


def test_unknown_catalogue_value_is_rejected(tmp_path):
    with write_config(tmp_path, catalogue="draft"), pytest.raises(ValueError):
        load_billing_config()
