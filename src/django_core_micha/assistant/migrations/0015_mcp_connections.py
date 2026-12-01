import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("dcm_assistant", "0014_protected_delivery"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="MCPConnection",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("app_id", models.CharField(max_length=128)),
                ("environment", models.CharField(max_length=128)),
                ("client_id", models.CharField(max_length=128)),
                ("project_id", models.CharField(max_length=255)),
                ("group_ids", models.JSONField(default=list)),
                ("actions", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name="dcm_mcp_connections",
                                            to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "indexes": [models.Index(fields=["user", "revoked_at"], name="dcm_mcp_user_rev_idx")],
            },
        ),
        migrations.CreateModel(
            name="MCPAuthorizationCode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code_digest", models.CharField(max_length=64, unique=True)),
                ("client_id", models.CharField(max_length=128)),
                ("redirect_uri", models.TextField()),
                ("code_challenge", models.CharField(max_length=128)),
                ("audience", models.TextField()),
                ("expires_at", models.DateTimeField()),
                ("redeemed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("connection", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                  related_name="authorization_codes",
                                                  to="dcm_assistant.mcpconnection")),
            ],
            options={
                "indexes": [models.Index(fields=["expires_at"], name="dcm_mcp_code_exp_idx")],
            },
        ),
        migrations.CreateModel(
            name="MCPAccessToken",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("token_digest", models.CharField(max_length=64, unique=True)),
                ("audience", models.TextField()),
                ("expires_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("connection", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                  related_name="access_tokens",
                                                  to="dcm_assistant.mcpconnection")),
            ],
            options={
                "indexes": [models.Index(fields=["expires_at"], name="dcm_mcp_token_exp_idx")],
            },
        ),
    ]
