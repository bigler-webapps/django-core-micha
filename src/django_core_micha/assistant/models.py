import uuid
from django.conf import settings
from django.db import models


def default_effects():
    """Grants made before effects existed, and grants that name none, hold `read` only."""
    return ["read"]


class AssistantChat(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="dcm_assistant_chats")
    scope = models.CharField(max_length=255, blank=True, default="", db_index=True)
    title = models.CharField(max_length=200, default="New chat")
    title_source = models.CharField(max_length=12, choices=(("automatic", "automatic"), ("user", "user")), default="automatic")
    archived_at = models.DateTimeField(null=True, blank=True)
    group_grants = models.JSONField(null=True, blank=True, default=None)
    object_grants = models.JSONField(null=True, blank=True, default=None)
    effect_grants = models.JSONField(default=default_effects)
    grant_revision = models.PositiveBigIntegerField(default=0)
    selected_driver = models.CharField(max_length=32, blank=True, default="")
    selected_model = models.CharField(max_length=128, blank=True, default="")
    selected_effort = models.CharField(max_length=12, blank=True, default="medium")
    selected_source_id = models.CharField(max_length=192, blank=True, default="")
    selected_provider = models.CharField(max_length=16, blank=True, default="")
    selected_family = models.CharField(max_length=16, blank=True, default="")
    selected_entry_id = models.CharField(max_length=64, blank=True, default="")
    selected_policy_revision = models.PositiveBigIntegerField(null=True, blank=True)
    session_driver = models.CharField(max_length=32, blank=True, default="")
    session_source_id = models.CharField(max_length=192, blank=True, default="")
    session_reference = models.CharField(max_length=255, blank=True, default="")
    session_tokens = models.PositiveIntegerField(default=0)
    session_prompt_version = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class AssistantTurn(models.Model):
    STATES = tuple((x,x) for x in ("generating","completed","failed","cancelled","interrupted"))
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    chat = models.ForeignKey(AssistantChat, on_delete=models.CASCADE, related_name="turns")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    sequence = models.PositiveIntegerField()
    user_text = models.TextField()
    assistant_text = models.TextField(blank=True)
    protected_input = models.JSONField(null=True, blank=True, default=None)
    protected_replay = models.JSONField(null=True, blank=True, default=None)
    protected_names = models.TextField(blank=True, default="")
    state = models.CharField(max_length=16, choices=STATES, default="generating")
    driver = models.CharField(max_length=32, blank=True)
    model = models.CharField(max_length=128, blank=True)
    effort = models.CharField(max_length=12, blank=True)
    source_id = models.CharField(max_length=192, blank=True, default="")
    provider = models.CharField(max_length=16, blank=True, default="")
    family = models.CharField(max_length=16, blank=True, default="")
    selection_id = models.CharField(max_length=64, blank=True, default="")
    policy_revision = models.PositiveBigIntegerField(null=True, blank=True)
    operator_route_required = models.BooleanField(default=False)
    provider_started = models.BooleanField(default=False)
    usage_reported = models.BooleanField(default=False)
    billing_source = models.CharField(max_length=24, default="deployment")
    usage = models.JSONField(default=dict, blank=True)
    execution_results = models.JSONField(default=list, blank=True)
    cost_usd_micros = models.BigIntegerField(default=0)
    context_tokens = models.PositiveIntegerField(default=0)
    tool_trace = models.JSONField(default=list, blank=True)
    tool_validity_references = models.JSONField(default=list, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=("chat","sequence"), name="dcm_asst_chat_seq_unique"), models.UniqueConstraint(fields=("chat",), condition=models.Q(state="generating"), name="dcm_asst_one_generating")]
        indexes = [models.Index(fields=("chat", "-sequence"), name="dcm_asst_turn_seq_idx")]

class AssistantSummary(models.Model):
    chat = models.ForeignKey(AssistantChat, on_delete=models.CASCADE, related_name="summaries")
    up_to_sequence = models.PositiveIntegerField()
    text = models.TextField()
    usage = models.JSONField(default=dict, blank=True)
    cost_usd_micros = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("chat", "up_to_sequence"), name="dcm_asst_summary_range_unique")]
        indexes = [models.Index(fields=("chat", "-up_to_sequence"), name="dcm_asst_summary_latest_idx")]

class AssistantConfig(models.Model):
    """Admin overrides of the assistant settings (one row, pk 1); absent until an admin writes."""
    limit_usd_micros = models.PositiveBigIntegerField(null=True, blank=True)
    disabled_entries = models.JSONField(default=list, blank=True)
    default_entry = models.CharField(max_length=192, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)


class MCPConnection(models.Model):
    """A user's immutable, app-scoped grant to one registered MCP client."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="dcm_mcp_connections")
    app_id = models.CharField(max_length=128)
    environment = models.CharField(max_length=128)
    client_id = models.CharField(max_length=128)
    project_id = models.CharField(max_length=255)
    group_ids = models.JSONField(default=list)
    effects = models.JSONField(default=default_effects)
    actions = models.JSONField(default=dict)
    object_grants = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=("user", "revoked_at"), name="dcm_mcp_user_rev_idx")]


class MCPAuthorizationCode(models.Model):
    """Short-lived, one-time OAuth authorization code stored only as a digest."""

    code_digest = models.CharField(max_length=64, unique=True)
    connection = models.ForeignKey(MCPConnection, on_delete=models.CASCADE,
                                   related_name="authorization_codes")
    client_id = models.CharField(max_length=128)
    redirect_uri = models.TextField()
    code_challenge = models.CharField(max_length=128)
    audience = models.TextField()
    expires_at = models.DateTimeField()
    redeemed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=("expires_at",), name="dcm_mcp_code_exp_idx")]


class MCPAccessToken(models.Model):
    """Opaque short-lived bearer token; only its digest is persisted."""

    token_digest = models.CharField(max_length=64, unique=True)
    connection = models.ForeignKey(MCPConnection, on_delete=models.CASCADE,
                                   related_name="access_tokens")
    audience = models.TextField()
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=("expires_at",), name="dcm_mcp_token_exp_idx")]


class MCPRefreshToken(models.Model):
    """Rotating opaque refresh credential stored only as a digest."""

    token_digest = models.CharField(max_length=64, unique=True)
    connection = models.ForeignKey(MCPConnection, on_delete=models.CASCADE, related_name="refresh_tokens")
    audience = models.TextField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
