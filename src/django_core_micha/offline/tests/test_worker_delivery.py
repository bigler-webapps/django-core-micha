"""Delivery of the service worker at `/sw.js` (F01 to F03).

The worker is read through a test URLconf that includes the core's offline URLs before an
app-like catch-all, from a temporary STATIC_ROOT.
"""

from __future__ import annotations

import pytest
from django.core.checks import run_checks
from django.http import HttpResponse
from django.urls import include, path, re_path

APP_PAGE = b"APP PAGE"
FILES = {
    "sw.js": b"/* the worker an app has today */",
    "sw-offline.js": b"/* the offline worker */",
    "sw-offline-off.js": b"/* the worker that switches saving off */",
}
UNSET = object()
STATES = [
    pytest.param(UNSET, "sw.js", id="never-set"),
    pytest.param(None, "sw.js", id="none"),
    pytest.param(True, "sw-offline.js", id="on"),
    pytest.param(False, "sw-offline-off.js", id="off-again"),
]


def app_page(request, *args, **kwargs):
    return HttpResponse(APP_PAGE, content_type="text/html")


urlpatterns = [
    path("", include("django_core_micha.offline.urls")),
    re_path(r"^.*$", app_page),
]


def set_saving(settings, value):
    if value is UNSET:
        if hasattr(settings, "DCM_OFFLINE_SAVING"):
            del settings.DCM_OFFLINE_SAVING
    else:
        settings.DCM_OFFLINE_SAVING = value


@pytest.fixture
def static_root(settings, tmp_path):
    settings.ROOT_URLCONF = __name__
    settings.STATIC_ROOT = str(tmp_path)
    for name, content in FILES.items():
        (tmp_path / name).write_bytes(content)
    return tmp_path


def directives(response) -> set[str]:
    return {part.strip().lower() for part in response["Cache-Control"].split(",")}


def assert_no_cookie(response):
    assert "Set-Cookie" not in response
    assert not response.cookies


@pytest.mark.parametrize(("value", "served"), STATES)
def test_the_worker_is_delivered_with_the_right_headers(settings, static_root, client, value, served):
    set_saving(settings, value)

    response = client.get("/sw.js")

    assert response.status_code == 200
    assert response.getvalue() == FILES[served]
    assert response["Content-Type"].split(";")[0].strip() == "text/javascript"
    assert {"no-cache", "no-store", "must-revalidate"} <= directives(response)
    assert "public" not in directives(response)
    assert response["Service-Worker-Allowed"] == "/"
    assert_no_cookie(response)


def test_no_sign_in_and_no_cookie_are_needed_or_set(settings, static_root, client):
    set_saving(settings, True)
    client.cookies["sessionid"] = "stale-session"
    client.cookies["csrftoken"] = "stale-token"

    response = client.get("/sw.js")

    assert response.status_code == 200
    assert_no_cookie(response)


@pytest.mark.parametrize(("value", "served"), STATES)
def test_a_missing_file_is_a_plain_not_found_never_the_app_page(settings, static_root, client, value, served):
    set_saving(settings, value)
    (static_root / served).unlink()  # the other two stay: there is no fallback to them

    response = client.get("/sw.js")

    assert response.status_code == 404
    assert response["Content-Type"].split(";")[0].strip() == "text/plain"
    assert {"no-cache", "no-store", "must-revalidate"} <= directives(response)
    assert APP_PAGE not in response.content
    assert len(response.content) < 200
    assert_no_cookie(response)


def test_head_answers_with_the_headers_and_no_body(settings, static_root, client):
    set_saving(settings, True)

    response = client.head("/sw.js")

    assert response.status_code == 200
    assert response.content == b""
    assert response["Content-Type"].split(";")[0].strip() == "text/javascript"
    assert {"no-cache", "no-store", "must-revalidate"} <= directives(response)
    assert response["Service-Worker-Allowed"] == "/"
    assert_no_cookie(response)


def test_a_file_found_by_the_finders_wins_over_the_static_root(settings, static_root, client, tmp_path_factory):
    found = tmp_path_factory.mktemp("finder-dir")
    (found / "sw-offline.js").write_bytes(b"/* found by the finders */")
    settings.STATICFILES_DIRS = [str(found)]
    settings.STATICFILES_FINDERS = ["django.contrib.staticfiles.finders.FileSystemFinder"]
    settings.WHITENOISE_USE_FINDERS = True
    set_saving(settings, True)

    assert client.get("/sw.js").getvalue() == b"/* found by the finders */"

    settings.WHITENOISE_USE_FINDERS = False
    assert client.get("/sw.js").getvalue() == FILES["sw-offline.js"]


def test_other_addresses_are_left_to_the_app(settings, static_root, client):
    set_saving(settings, True)

    assert client.get("/anywhere/").content == APP_PAGE


def test_switching_the_setting_changes_the_worker_without_a_restart(settings, static_root, client):
    served = []
    for value in (UNSET, True, False, None):
        set_saving(settings, value)
        served.append(client.get("/sw.js").getvalue())

    assert served == [FILES["sw.js"], FILES["sw-offline.js"], FILES["sw-offline-off.js"], FILES["sw.js"]]


@pytest.mark.parametrize("value", ["yes", "false", "off", 1])
def test_a_wrong_value_is_a_configuration_error_and_delivers_the_switched_off_worker(
    settings, static_root, client, value
):
    set_saving(settings, value)

    assert "dcm_offline.E001" in [message.id for message in run_checks()]
    assert client.get("/sw.js").getvalue() == FILES["sw-offline-off.js"]


@pytest.mark.parametrize("value", [UNSET, None, True, False], ids=["never-set", "none", "on", "off-again"])
def test_the_three_valid_values_pass_the_system_check(settings, value):
    set_saving(settings, value)

    assert "dcm_offline.E001" not in [message.id for message in run_checks()]
