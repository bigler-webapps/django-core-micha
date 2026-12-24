"""Endpoints for counting people per area (DCM-ACT-2).

A refusal of any kind (no policy, no right, unknown scope) answers 404, the same
as for a scope that does not exist. No answer here names a person.
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from .visit_access import translate_service_errors
from .visit_numbers import area_numbers, scope_numbers
from .visit_objects import compare_objects, object_numbers
from .visit_recording import record_visit

DEFAULT_VISIT_RATE = "600/hour"


class ActivityVisitThrottle(UserRateThrottle):
    """Limits the calls of one signed-in person; rate `activity_visit`, `600/hour` by default."""

    scope = "activity_visit"

    def get_rate(self):
        return (api_settings.DEFAULT_THROTTLE_RATES or {}).get(self.scope) or DEFAULT_VISIT_RATE


def _required(params, *names) -> list[str]:
    values = [params.get(name) for name in names] if hasattr(params, "get") else [None]
    if any(
        value in (None, "") or isinstance(value, bool) or not isinstance(value, (str, int))
        for value in values
    ):
        raise ValidationError({"detail": f"{', '.join(names)} are required."})
    return [str(value) for value in values]


class ActivityVisitRecordView(APIView):
    """A signed-in person opened an area. Repeating the call changes nothing."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [*api_settings.DEFAULT_THROTTLE_CLASSES, ActivityVisitThrottle]

    def post(self, request):
        app_key, content_type_label, object_id, area = _required(
            request.data, "app_key", "content_type", "object_id", "area"
        )
        translate_service_errors(
            lambda: record_visit(
                actor=request.user,
                app_key=app_key,
                content_type_label=content_type_label,
                object_id=object_id,
                area=area,
                request=request,
            )
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class _ScopeReadView(APIView):
    permission_classes = [IsAuthenticated]
    reader = None

    def get(self, request):
        app_key, content_type_label, object_id, days = _required(
            request.query_params, "app_key", "content_type", "object_id", "days"
        )
        return Response(
            translate_service_errors(
                lambda: type(self).reader(
                    actor=request.user,
                    app_key=app_key,
                    content_type_label=content_type_label,
                    object_id=object_id,
                    days=days,
                )
            )
        )


class ActivityVisitNumbersView(_ScopeReadView):
    """People per day and month for one scope."""

    reader = staticmethod(scope_numbers)


class ActivityVisitAreasView(_ScopeReadView):
    """People per area for one scope."""

    reader = staticmethod(area_numbers)


class ActivityVisitCompareView(APIView):
    """Opened and never-opened numbers for the objects the reader may see."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        app_key, content_type_label = _required(request.query_params, "app_key", "content_type")
        return Response(
            translate_service_errors(
                lambda: compare_objects(
                    actor=request.user, app_key=app_key, content_type_label=content_type_label
                )
            )
        )


class ActivityVisitObjectView(APIView):
    """The numbers of one object."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        app_key, content_type_label, object_id = _required(
            request.query_params, "app_key", "content_type", "object_id"
        )
        return Response(
            translate_service_errors(
                lambda: object_numbers(
                    actor=request.user,
                    app_key=app_key,
                    content_type_label=content_type_label,
                    object_id=object_id,
                )
            )
        )
