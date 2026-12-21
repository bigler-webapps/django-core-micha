"""Superuser-only billing group API, mounted by each app at ``api/ai-policy/``."""

import logging

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework.permissions import BasePermission
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .groups import GroupError, all_groups, set_group

log = logging.getLogger(__name__)


class IsSuperuser(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)


class _GroupView(APIView):
    permission_classes = [IsSuperuser]
    renderer_classes = [JSONRenderer]


class GroupListView(_GroupView):
    def get(self, request):
        return Response({str(pk): group for pk, group in all_groups().items()})


class GroupDetailView(_GroupView):
    def put(self, request, user_id):
        target = get_object_or_404(get_user_model(), pk=user_id)
        group = request.data.get("group") if hasattr(request.data, "get") else None
        try:
            set_group(target, group)
        except GroupError as exc:
            return Response({"detail": exc.code}, status=400)
        log.info("AI billing group of user %s set to %s by user %s", target.pk, group, request.user.pk)
        return Response({"user_id": target.pk, "group": group})
