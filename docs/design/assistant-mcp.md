# Assistant MCP contract, version 3.64

This opt-in adapter exposes app-owned read actions over HTTPS using MCP Streamable HTTP and OAuth authorization code with S256 PKCE. It is disabled by default. An app must supply its own sign-in and browser consent surface. The browser page does not receive access tokens or authorization codes.

## App integration

Configure the following per deployment, keeping staging and production authorities separate:

- `DCM_ASSISTANT_MCP_ENABLED`: `True` to enable; defaults to `False`.
- `DCM_ASSISTANT_MCP_ISSUER`: HTTPS issuer URL, for example `https://example.org/api/`.
- `DCM_ASSISTANT_MCP_RESOURCE`: HTTPS MCP URL under that issuer path, for example `https://example.org/api/mcp/`.
- `DCM_ASSISTANT_MCP_CONSENT_URL`: HTTPS browser page URL, with the issuer's scheme, host and port, for example `https://example.org/mcp/consent/`.
- `DCM_AI_POLICY_APP_ID` and `DCM_AI_POLICY_ENVIRONMENT`: nonempty deployment identifiers.
- `DCM_ASSISTANT_MCP_CLIENTS`: static mapping of client IDs to `{ "name": "Verified display name", "redirect_uris": ["https://client.example/callback"], "redirect_uri_patterns": ["https://chatgpt.com/connector/oauth/"] }`. Exact redirects are matched exactly; HTTP is accepted only for loopback callbacks. The optional patterns list has at most ten HTTPS origin and path prefixes ending in `/`; each permits exactly one following segment of 1–128 ASCII letters, digits, `_` or `-`, without a query or fragment. The code remains bound to the exact callback used. No dynamic client registration is provided.
- `DCM_ASSISTANT_MCP_SCOPE_CHOICES`: callback returning eligible `{id, label}` project choices. Existing scope permission and group catalogue hooks must also authorize each project and action.
- `DCM_ASSISTANT_MCP_ACTIONS`: explicit list of registered tool names. Only available read-group actions in this allowlist are offered; writes remain excluded. Consent snapshots include action schemas and group membership, so additions or schema changes require new consent.
- Configure at least one valid profile in `DCM_ASSISTANT_PROTECTED_CATEGORIES` and `DCM_ASSISTANT_PROTECTED_RELEASE_CHECK` for protected app data as described in `assistant-masking.md`. Protected payloads must carry release provenance; missing or revoked releases, invalid profiles and detector failures fail closed. MCP never restores masked names.
- Masking contract (DCM 3.69.0 and later). By default the legacy contract applies every registered category profile to the content and citations of every action, and an empty `DCM_ASSISTANT_PROTECTED_CATEGORIES` refuses the result. With `DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"` nothing is masked unless the tool declares it: `ToolSpec(..., masking=(FieldSelection(category, content={path: kind}, sources={path: kind}),))`. `content` rules apply to that tool's result content and `sources` rules to its citations, each independently; kinds are profile types (direct replacement, no detector call) or `"free_text"` (the only strings sent to the detector). A tool without rules passes its result and citations unchanged, with zero detector calls, no category and no profile, even when another category or tool uses detection. Results given as JSON text are parsed (duplicate keys keep the text a string) and re-serialized; a rule whose path needs structure but meets a string, a malformed selection, an invalid profile or a detector failure refuses the result with `protected_content_unavailable` and no raw value. Selections never cross tools, categories or surfaces, and permission checks and the ban on name restoration are unchanged. See `assistant-masking.md` for the rule syntax, adoption inventory and rollback.
- With the `modes` contract, MCP resolves the trusted workload capability before invoking the tool. Context requires exactly one `FieldSelection` per tool; its content and source exclusions are independent. See `assistant-masking.md`.

The MCP and discovery routes exist only when `DCM_ASSISTANT_MCP_ENABLED` is `True`. The setting is read when the URLconf loads, so configure it before loading the URLconf. An app enabling MCP must list its anonymous MCP endpoints in its own permission inventory.

Include `django_core_micha.api_urls` beneath `/api/` as usual. Include discovery patterns at the **host root**, matching the configured issuer and resource paths:

```python
from django.urls import include, path
from django_core_micha.assistant.mcp_urls import well_known_urlpatterns

urlpatterns = [
    *well_known_urlpatterns(),
    path("api/", include("django_core_micha.api_urls")),
]
```

For the examples above the metadata endpoints include `/.well-known/oauth-authorization-server/api/` and `/.well-known/oauth-protected-resource/api/mcp/`, with or without the final slash, and their respective root well-known paths. Authorization metadata is also available at `/api/.well-known/oauth-authorization-server`. The transport accepts `/api/mcp` and `/api/mcp/`; OAuth resource parameters accept either spelling and the token audience uses the canonical trailing-slash URL. The bearer challenge points to the resource metadata. Configuration errors prevent discovery and use; all adapter endpoints reject HTTP with status 426.

## Browser contract for UCM

The configured consent page retains the OAuth query parameters across sign-in and uses the user's session and CSRF protection when calling the API. `GET /api/mcp/authorize/` accepts the OAuth parameters and optional `project_id`. It returns the verified registered client name, eligible `scope_choices`, `selected_scope` with grouped read catalogue entries for the chosen eligible project, and initially empty `selected_group_ids`. It never returns an authorization code, token or ineligible project. Display the client, project choices and group/member labels and availability before asking the user to approve or deny.

Submit to `POST /api/mcp/authorize/` with the OAuth parameters, `project_id`, selected `group_ids` and `approved`. JSON accepts a boolean and an array. A native `application/x-www-form-urlencoded` form accepts repeated `group_ids` and `approved=true` or `approved=false`; include the CSRF token. A successful approval redirects directly to the registered client callback with `code` and `state`; denial redirects with `error=access_denied` and `state`. Submit natively so neither credential nor callback passes through page JavaScript.

When a returned read group references an object scope, the group includes its `object_scope` id and the selected project includes that scope in `object_scopes` with its id, label and current objects. Approval may include `object_selection`, a map from selected groups' scope ids to `"all"` or a list of object ids. A form sends this map as a JSON-encoded string. Missing scopes grant no objects; unknown scopes or object ids are rejected. Known scopes not referenced by selected groups are ignored. The connection stores the selection, and changing it requires a new consent. The connections list includes `object_selection` only when the stored selection is a non-empty map.

Each action handler receives `chat.allowed_objects`, a map of scope ids to sets of currently allowed object ids. Explicit lists are intersected with current objects; `"all"` includes objects added later. Missing or malformed stored selections and scopes outside the connection's selected groups grant no objects. Apps must apply these sets to their object reads.

`GET /api/mcp/connections/` lists the signed-in user's active connections with client name, project and groups. `POST /api/mcp/connections/<id>/revoke/` revokes an owned connection. The page should show and allow revocation of each connection.

The API returns safe failure codes such as `invalid_client`, `invalid_request`, `consent_unavailable`, `configuration_unavailable`, and `not_found`; show a generic actionable failure and do not expose credentials. A revoked or stale connection, changed authorization, invalid release or unavailable masking fails closed. Tokens are short-lived, audience-bound, and persisted as digests; the token endpoint is for the registered MCP client, not the browser page.

Access tokens last 3600 seconds. Authorization-code exchanges also return an opaque refresh token valid for 30 days. Refresh with `grant_type=refresh_token`, `client_id`, `refresh_token`, and an optional matching `resource`; rotation consumes the old token. Reuse invalidates all outstanding refresh tokens for the connection. Revocation or lost project access prevents refresh. Credentials are stored only as digests.

The transport ignores unknown `tools/list` and `tools/call` parameters; pagination cursors remain unsupported. Error logs contain only sanitized method and parameter names and the error code, never values.
