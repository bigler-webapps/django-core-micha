import pytest

from django_core_micha.billing.models import PublishedCatalogue
from django_core_micha.billing.published_catalogue import CatalogueError, accept_catalogue_snapshot


@pytest.mark.django_db
def test_replay_conflict_and_restore_regression():
    first, created = accept_catalogue_snapshot(app="example", scope="offers", revision=1, content={"plan": 100})
    assert created
    second, created = accept_catalogue_snapshot(app="example", scope="offers", revision=2, content={"plan": 120})
    assert created
    replay, created = accept_catalogue_snapshot(app="example", scope="offers", revision=2, content={"plan": 120})
    assert replay.pk == second.pk and not created
    with pytest.raises(CatalogueError, match="catalogue_conflicting_revision"):
        accept_catalogue_snapshot(app="example", scope="offers", revision=2, content={"plan": 130})
    with pytest.raises(CatalogueError, match="catalogue_revision_regressed"):
        accept_catalogue_snapshot(app="example", scope="offers", revision=1, content={"plan": 100})
    assert list(PublishedCatalogue.objects.order_by("revision").values_list("pk", flat=True)) == [first.pk, second.pk]


@pytest.mark.django_db
def test_catalogue_scopes_are_independent_and_missing_revision_is_rejected():
    accept_catalogue_snapshot(app="example", scope="offers", revision=3, content={})
    row, created = accept_catalogue_snapshot(app="example", scope="packages", revision=1, content={})
    assert created and row.revision == 1
    with pytest.raises(CatalogueError, match="catalogue_invalid"):
        accept_catalogue_snapshot(app="example", scope="offers", revision=None, content={})
