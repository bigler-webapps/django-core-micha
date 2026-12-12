from io import BytesIO
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from PIL import Image

from django_core_micha.health import views as health
from django_core_micha.invitations.mixins import InviteActionsMixin
from django_core_micha.messaging import attachments as attachments_module
from django_core_micha.messaging.attachments import _safe_image
from django_core_micha.auth.throttles import CoreScopedRateThrottle, PerEmailScopedRateThrottle
from rest_framework.generics import GenericAPIView


@pytest.fixture(autouse=True)
def reset_health_cache():
    health.reset_healthz_cache()
    yield
    health.reset_healthz_cache()


def test_image_dimensions_checked_before_decode():
    image = MagicMock()
    image.size = (12001, 1)
    image.__enter__.return_value = image
    with patch("PIL.Image.open", return_value=image):
        with pytest.raises(ValidationError):
            _safe_image(b"image", "image/png")
    image.load.assert_not_called()
    image.verify.assert_not_called()


def test_image_dimension_limit_rejects_real_png():
    data = BytesIO()
    Image.new("RGB", (12001, 1)).save(data, "PNG")
    with pytest.raises(ValidationError):
        _safe_image(data.getvalue(), "image/png")


def test_image_pixel_limit_rejects_real_png():
    data = BytesIO()
    Image.new("1", (9000, 8000)).save(data, "PNG")
    with pytest.raises(ValidationError):
        _safe_image(data.getvalue(), "image/png")


def test_image_raw_size_rejected_before_open():
    with patch.object(attachments_module, "MAX_ATTACHMENT_SIZE", 10), patch("PIL.Image.open") as open_image:
        with pytest.raises(ValidationError):
            _safe_image(b"x" * 11, "image/png")
    open_image.assert_not_called()


def test_normal_image_passes():
    data = BytesIO()
    Image.new("RGB", (4000, 3000)).save(data, "JPEG")
    assert _safe_image(data.getvalue(), "image/jpeg")[3:5] == (4000, 3000)


def test_reset_mail_failure_and_unknown_are_neutral():
    from django_core_micha.invitations import mixins

    request = SimpleNamespace(data={"email": "x@example.com"})
    user = SimpleNamespace(pk=1)
    view = InviteActionsMixin()

    with patch.object(mixins, "_reset_mail_executor") as executor, \
         patch.object(mixins.User.objects, "filter") as users, \
         patch.object(view, "_build_frontend_url", return_value="https://example.com/custom") as build_url, \
         patch.object(mixins, "send_invite_or_reset_email", side_effect=RuntimeError("mail")) as send, \
         patch.object(mixins.logger, "exception") as log, \
         patch.object(mixins.connections, "close_all") as close:
        users.return_value.first.return_value = user
        known = view.reset_request(request)
        assert known.status_code == 200
        assert known.data == {"code": "Auth.RESET_REQUEST_ACCEPTED"}
        send.assert_not_called()
        executor.submit.assert_called_once_with(mixins._deliver_reset, user, "https://example.com/custom")
        users.return_value.first.return_value = None
        unknown = view.reset_request(request)
        executor.submit.assert_called_once()
        send.assert_not_called()
        callback, *args = executor.submit.call_args.args
        callback(*args)

    assert known.status_code == unknown.status_code == 200
    assert known.data == unknown.data == {"code": "Auth.RESET_REQUEST_ACCEPTED"}
    build_url.assert_called_once_with(request, user, is_new_user=False)
    send.assert_called_once_with(user=user, url="https://example.com/custom", is_new_user=False)
    log.assert_called_once_with("Password reset delivery failed")
    close.assert_called_once_with()


def test_reset_throttle_fallback():
    class View(InviteActionsMixin, GenericAPIView):
        action = "reset_request"
        throttle_classes = [PerEmailScopedRateThrottle]

    with patch.object(CoreScopedRateThrottle, "THROTTLE_RATES", {"password_reset": "5/hour"}):
        view = View()
        throttles = view.get_throttles()
        assert [type(t) for t in throttles] == [PerEmailScopedRateThrottle, CoreScopedRateThrottle]
        assert view.throttle_scope == "password_reset"
        view.throttle_classes = [CoreScopedRateThrottle]
        assert [type(t) for t in view.get_throttles()] == [CoreScopedRateThrottle]

    with patch.object(CoreScopedRateThrottle, "THROTTLE_RATES", {}):
        view.throttle_classes = [PerEmailScopedRateThrottle]
        assert [type(t) for t in view.get_throttles()] == [PerEmailScopedRateThrottle]


def test_health_result_hides_missing_names_and_is_cached():
    result = {name: {"ok": True} for name in ("db", "cache", "migrations")}
    result["config"] = {"ok": False, "missing": ["SECRET_KEY_NAME"]}
    with patch.object(health.time, "monotonic", side_effect=[100, 109, 110, 110]), patch.object(health, "_bounded_checks", side_effect=lambda _: {name: dict(value) for name, value in result.items()}) as checks:
        request = RequestFactory().get("/healthz")
        first = health.healthz_view(request)
        second = health.healthz_view(request)
        assert checks.call_count == 1
        third = health.healthz_view(request)
    assert third.status_code == 503
    assert b"SECRET_KEY_NAME" not in first.content
    assert first.status_code == second.status_code == 503
    assert b'"version"' in first.content
    assert checks.call_count == 2


def test_logging_filters_cover_core_and_access():
    with patch.dict("os.environ", {"ENV_TYPE": "local"}):
        from django_core_micha.settings.settings_base import LOGGING
    for name in ("django_core_micha", "uvicorn.access"):
        assert "redact_pii" in LOGGING["loggers"][name]["filters"]


def test_child_logger_console_redacts_pii():
    # A subprocess confines dictConfig's global logging changes to this test.
    script = """
import io
import logging
import logging.config
import os
os.environ["ENV_TYPE"] = "local"
from django_core_micha.settings.settings_base import LOGGING

logging.config.dictConfig(LOGGING)
stream = io.StringIO()
for handler in logging.getLogger('django_core_micha').handlers:
    handler.setStream(stream)
logging.getLogger('django_core_micha.health.views').warning('password=hunter2')
access_stream = io.StringIO()
logging.getLogger('uvicorn.access').setLevel(logging.INFO)
logging.getLogger('uvicorn.access').addHandler(logging.StreamHandler(access_stream))
logging.getLogger('uvicorn.access').info('GET /x?token=abc123 HTTP/1.1')
print(stream.getvalue())
print(access_stream.getvalue())
"""
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    assert "***REDACTED***" in result.stdout
    assert "hunter2" not in result.stdout
    assert "abc123" not in result.stdout
    assert result.stdout.count("***REDACTED***") >= 2
