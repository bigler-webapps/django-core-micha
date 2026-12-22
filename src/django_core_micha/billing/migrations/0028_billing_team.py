from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("dcm_billing", "0027_purchase_state"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="BillingTeam",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("dissolved_at", models.DateTimeField(blank=True, null=True)),
                ("payer", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name="billing_teams_paid", to=settings.AUTH_USER_MODEL)),
                ("purchase", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                                  related_name="billing_team", to="dcm_billing.centralpurchase")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("payer",), condition=models.Q(("dissolved_at__isnull", True)),
                                                        name="dcm_bill_team_live_payer")],
            },
        ),
        migrations.CreateModel(
            name="BillingTeamMember",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("team", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="members",
                                           to="dcm_billing.billingteam")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name="billing_team_memberships", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("user",), name="dcm_bill_team_member_once")],
            },
        ),
        migrations.CreateModel(
            name="BillingTeamInvitation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.CharField(max_length=254)),
                ("status", models.CharField(
                    choices=[("pending", "pending"), ("accepted", "accepted"), ("declined", "declined"),
                             ("withdrawn", "withdrawn"), ("ended", "ended")],
                    default="pending", max_length=12)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("team", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="invitations",
                                           to="dcm_billing.billingteam")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("team", "email"),
                                                        condition=models.Q(("status", "pending")),
                                                        name="dcm_bill_team_invite_pending")],
                "indexes": [models.Index(fields=["email", "status"], name="dcm_bill_team_invite_idx")],
            },
        ),
        migrations.CreateModel(
            name="BillingTeamProject",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("project_ref", models.CharField(max_length=200)),
                ("team", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="projects",
                                           to="dcm_billing.billingteam")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("team", "project_ref"),
                                                        name="dcm_bill_team_project_uq")],
            },
        ),
        migrations.AddField(
            model_name="tokenaccount",
            name="team",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name="billing_token_accounts", to="dcm_billing.billingteam"),
        ),
        migrations.RemoveConstraint(model_name="tokenaccount", name="dcm_bill_account_one_owner"),
        migrations.AddConstraint(
            model_name="tokenaccount",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("team__isnull", True), ("team_package__isnull", True), ("user__isnull", False))
                    | models.Q(("team__isnull", True), ("team_package__isnull", False), ("user__isnull", True))
                    | models.Q(("team__isnull", False), ("team_package__isnull", True), ("user__isnull", True))
                ),
                name="dcm_bill_account_one_owner"),
        ),
        migrations.AddConstraint(
            model_name="tokenaccount",
            constraint=models.UniqueConstraint(condition=models.Q(("team__isnull", False)), fields=("team",),
                                               name="dcm_bill_account_pool_unique"),
        ),
    ]
