"""OAuth discovery, browser consent and user-owned connection management."""

import json

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.http import HttpResponseRedirect
from django.utils import timezone
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException, NotFound, ParseError
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from .mcp_actions import (
    display_groups,
    display_object_scopes,
    issue_authorization_code,
    proposals_offered,
    redeem_authorization_code,
    refresh_access_token,
    scope_choices,
)
from .group_grants import normalize_effects, stored_effects
from .mcp_oauth import (
    ACCESS_TOKEN_TTL,
    MCPError,
    authorization_metadata,
    client_for,
    configuration,
    is_enabled,
    resource_metadata,
    validate_oauth_parameters,
)
from .models import MCPConnection


class MCPBaseView(APIView):
    """Keep the entire external adapter HTTPS-only and opt-in."""

    renderer_classes = [JSONRenderer]

    def initial(self, request, *args, **kwargs):
        if not request.is_secure():
            raise MCPHTTPSRequired()
        if not is_enabled():
            raise NotFound()
        return super().initial(request, *args, **kwargs)


class MCPHTTPSRequired(APIException):
    status_code = 426
    default_detail = "HTTPS is required."
    default_code = "https_required"


def _problem(code, response_status=status.HTTP_400_BAD_REQUEST):
    response = Response({"code": code, "error": code}, status=response_status)
    response["Cache-Control"] = "no-store"
    return response


def _no_store(response):
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _query_data(request, allowed):
    result = {}
    for key in request.query_params:
        values = request.query_params.getlist(key)
        if key not in allowed or len(values) != 1:
            raise MCPError("invalid_request")
        result[key] = values[0]
    return result


def _post_data(request, allowed, repeated=()):
    try:
        data = request.data
    except ParseError:
        raise MCPError("invalid_request") from None
    if not isinstance(data, dict) or set(data) - allowed:
        raise MCPError("invalid_request")
    getlist = getattr(data, "getlist", None)
    if getlist and any(len(getlist(key)) != 1 for key in data if key not in repeated):
        raise MCPError("invalid_request")
    if getlist and repeated:
        data = {key: (getlist(key) if key in repeated else data[key]) for key in data}
    return data


def _oauth_redirect(redirect_uri, **values):
    parsed = urlsplit(redirect_uri)
    reserved = {"code", "state", "error", "error_description"}
    query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
             if key not in reserved]
    query.extend(values.items())
    return HttpResponseRedirect(urlunsplit((parsed.scheme, parsed.netloc, parsed.path,
                                            urlencode(query), "")))


class MCPDiscoveryView(MCPBaseView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, metadata_path=None, issuer_prefix=None):
        try:
            issuer_path = urlsplit(configuration()["issuer"]).path
            if issuer_prefix is not None:
                valid = "/" + issuer_prefix + "/" == issuer_path
            else:
                valid = (metadata_path or "") in ("", issuer_path, issuer_path.rstrip("/"))
            if not valid:
                raise NotFound()
            return _no_store(Response(authorization_metadata()))
        except MCPError:
            return _problem("configuration_unavailable", status.HTTP_503_SERVICE_UNAVAILABLE)


class MCPProtectedResourceDiscoveryView(MCPBaseView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, metadata_path=None):
        try:
            resource_path = urlsplit(configuration()["resource"]).path
            if (metadata_path or "") not in ("", resource_path, resource_path.rstrip("/")):
                raise NotFound()
            return _no_store(Response(resource_metadata()))
        except MCPError:
            return _problem("configuration_unavailable", status.HTTP_503_SERVICE_UNAVAILABLE)


class MCPAuthorizationView(MCPBaseView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, FormParser]

    _oauth_fields = {
        "response_type", "client_id", "redirect_uri", "state", "code_challenge",
        "code_challenge_method", "resource",
    }

    def get(self, request):
        try:
            params = _query_data(request, self._oauth_fields | {"project_id"})
            client = validate_oauth_parameters(params)
            choices = scope_choices(request.user)
            selected_project = params.get("project_id")
            selected = None
            if selected_project is not None:
                choice = next((row for row in choices if row["id"] == selected_project), None)
                if choice is None:
                    raise MCPError("invalid_request")
                selected = {**choice, "groups": display_groups(request.user, selected_project),
                            "offers_proposals": proposals_offered(request.user, selected_project)}
                scopes = display_object_scopes(request.user, selected_project)
                if scopes:
                    selected["object_scopes"] = scopes
            return _no_store(Response({
                "client": {"client_id": params["client_id"], "name": client["name"]},
                "scope_choices": choices,
                "selected_scope": selected,
                "selected_group_ids": [],
                "selected_effects": ["read"],
            }))
        except MCPError as exc:
            code = "invalid_client" if exc.code == "invalid_client" else "invalid_request"
            return _problem(code)
        except Exception:
            return _problem("consent_unavailable", status.HTTP_503_SERVICE_UNAVAILABLE)

    def post(self, request):
        allowed = self._oauth_fields | {"project_id", "group_ids", "effects", "object_selection", "approved", "csrfmiddlewaretoken"}
        try:
            params = _post_data(request, allowed, repeated=("group_ids", "effects"))
            if request.content_type == "application/x-www-form-urlencoded":
                approved_value = params.get("approved")
                if approved_value not in ("true", "false"):
                    raise MCPError("invalid_request")
                params["approved"] = approved_value == "true"
                if "object_selection" in params and params["approved"]:
                    try:
                        params["object_selection"] = json.loads(params["object_selection"])
                    except (ValueError, TypeError):
                        raise MCPError("invalid_request") from None
            params.pop("csrfmiddlewaretoken", None)
            client = validate_oauth_parameters(params)
            approved = params.get("approved")
            groups = params.get("group_ids", [])
            if approved and "object_selection" in params and not isinstance(params["object_selection"], dict):
                raise MCPError("invalid_request")
            if (type(approved) is not bool or not isinstance(groups, list)
                    or any(not isinstance(group, str) for group in groups)
                    or ("project_id" in params and not isinstance(params["project_id"], str))):
                raise MCPError("invalid_request")
            if not approved:
                return _oauth_redirect(params["redirect_uri"], error="access_denied",
                                       state=params["state"])
            client_for(params["client_id"])
            if not isinstance(params.get("project_id"), str):
                raise MCPError("invalid_request")
            raw_code = issue_authorization_code(
                request.user,
                params["client_id"],
                params["redirect_uri"],
                params["code_challenge"],
                params["project_id"],
                params.get("group_ids", []),
                params.get("object_selection"),
                # An absent field grants `read` only; an explicit empty or null value is refused.
                params.get("effects", ["read"]),
            )
            response = _oauth_redirect(params["redirect_uri"], code=raw_code,
                                       state=params["state"])
            return _no_store(response)
        except MCPError as exc:
            code = "invalid_client" if exc.code == "invalid_client" else "invalid_request"
            return _problem(code)
        except Exception:
            return _problem("consent_unavailable", status.HTTP_503_SERVICE_UNAVAILABLE)


class MCPTokenView(MCPBaseView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [FormParser]

    def post(self, request):
        if (request.META.get("HTTP_AUTHORIZATION")
                or settings.SESSION_COOKIE_NAME in request.COOKIES):
            return _oauth_error("invalid_grant")
        if (request.META.get("CONTENT_TYPE", "").split(";", 1)[0].lower()
                != "application/x-www-form-urlencoded" or request.query_params):
            return _oauth_error("invalid_request")
        try:
            data = _post_data(request, {
                "grant_type", "client_id", "code", "redirect_uri", "code_verifier", "resource", "refresh_token"
            })
            if data.get("grant_type") == "authorization_code":
                pair = redeem_authorization_code(
                    raw_code=data.get("code"), client_id=data.get("client_id"),
                    redirect_uri=data.get("redirect_uri"), verifier=data.get("code_verifier"),
                    resource=data.get("resource"),
                )
            elif data.get("grant_type") == "refresh_token":
                pair = refresh_access_token(raw_token=data.get("refresh_token"),
                                            client_id=data.get("client_id"), resource=data.get("resource"))
            else:
                return _oauth_error("unsupported_grant_type")
            if pair is None:
                return _oauth_error("invalid_grant")
            raw_token, raw_refresh = pair
            return _no_store(Response({
                "access_token": raw_token,
                "refresh_token": raw_refresh,
                "token_type": "Bearer",
                "expires_in": ACCESS_TOKEN_TTL,
                "resource": configuration()["resource"],
            }))
        except MCPError:
            return _oauth_error("invalid_grant")
        except Exception:
            return _oauth_error("invalid_grant")


def _oauth_error(code):
    response = Response({"error": code}, status=status.HTTP_400_BAD_REQUEST)
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


class MCPConnectionsView(MCPBaseView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            config = configuration()
            clients = config["clients"]
            rows = MCPConnection.objects.filter(
                user_id=request.user.pk,
                app_id=config["app_id"],
                environment=config["environment"],
                revoked_at__isnull=True,
            ).order_by("-created_at")
            connections = [{
                "id": str(row.pk),
                "client_id": row.client_id,
                "client_name": clients.get(row.client_id, {}).get("name", "Unregistered client"),
                "project_id": row.project_id,
                "group_ids": row.group_ids if isinstance(row.group_ids, list) else [],
                "effects": normalize_effects(sorted(stored_effects(row.effects))),
                **({"object_selection": row.object_grants}
                   if isinstance(row.object_grants, dict) and row.object_grants else {}),
                "created_at": row.created_at.isoformat(),
            } for row in rows]
            return _no_store(Response({"connections": connections}))
        except MCPError:
            return _problem("configuration_unavailable", status.HTTP_503_SERVICE_UNAVAILABLE)


class MCPRevokeConnectionView(MCPBaseView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, connection_id):
        try:
            config = configuration()
        except MCPError:
            return _problem("configuration_unavailable", status.HTTP_503_SERVICE_UNAVAILABLE)
        connection = MCPConnection.objects.filter(
            pk=connection_id, user_id=request.user.pk,
            app_id=config["app_id"], environment=config["environment"],
        ).first()
        if connection is None:
            return _problem("not_found", status.HTTP_404_NOT_FOUND)
        if connection.revoked_at is None:
            connection.revoked_at = timezone.now()
            connection.save(update_fields=("revoked_at",))
        return _no_store(Response({"revoked": True}))
