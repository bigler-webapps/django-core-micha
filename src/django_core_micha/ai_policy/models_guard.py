"""Tables of the central app configuration, billing groups, the monthly cap ledger and guard reservations.

Imported by ``models.py`` so that Django registers them under the ``dcm_ai_policy`` label.
"""

from django.conf import settings
from django.db import models


class AIConfigState(models.Model):
    """The last good copy of the BCO app configuration (one row)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    app_id = models.CharField(max_length=128)
    environment = models.CharField(max_length=128)
    etag = models.CharField(max_length=256, blank=True, default="")
    body = models.JSONField(default=dict)
    fetched_at = models.DateTimeField(auto_now=True)


class UserBillingGroup(models.Model):
    """A superuser's assignment of a user to ``user`` or ``privileged``; ``operator`` is never stored."""

    GROUPS = (("user", "user"), ("privileged", "privileged"))

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    group = models.CharField(max_length=16, choices=GROUPS)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(group__in=("user", "privileged")),
                                              name="dcm_ai_group_assignable")]


class AIUsageCapLedger(models.Model):
    """USD micros of free calls per user, app and calendar month: settled plus open reservations."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    app = models.CharField(max_length=128)
    month = models.DateField()
    settled_micros = models.BigIntegerField(default=0)
    reserved_micros = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("user", "app", "month"), name="dcm_ai_cap_ledger_uq"),
            models.CheckConstraint(condition=models.Q(settled_micros__gte=0, reserved_micros__gte=0),
                                   name="dcm_ai_cap_ledger_nonneg"),
        ]


class AIGuardReservation(models.Model):
    """One reservation per model call, keyed by its reference; settled or released exactly once."""

    STATUSES = (("reserved", "reserved"), ("settled", "settled"), ("released", "released"))
    MODES = (("free", "free"), ("tokens", "tokens"), ("pool", "pool"))

    reference = models.CharField(max_length=200, unique=True)
    # The pre_delete receiver locks the user row before anonymising or deleting its reservations.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.DO_NOTHING, null=True, related_name="+")
    app = models.CharField(max_length=128)
    month = models.DateField()
    group = models.CharField(max_length=16)
    mode = models.CharField(max_length=8, choices=MODES)
    purpose = models.CharField(max_length=120)
    model = models.CharField(max_length=120)
    status = models.CharField(max_length=16, choices=STATUSES, default="reserved")
    request_fingerprint = models.CharField(max_length=64)
    # Pinned at reserve time: settlement never reprices after a configuration refresh.
    price = models.JSONField(default=dict)
    reserved_micros = models.BigIntegerField(default=0)
    reserved_tokens = models.BigIntegerField(default=0)
    # The billing team whose pool pays a ``pool`` call; no foreign key, billing is an optional app.
    pool_team_id = models.BigIntegerField(null=True, blank=True)
    # True when the call is paid from own tokens because the team pool could not cover it.
    pool_fallback = models.BooleanField(default=False)
    usage = models.JSONField(default=dict, blank=True)
    usage_estimated = models.BooleanField(default=False)
    settled_micros = models.BigIntegerField(default=0)
    tokens_due = models.BigIntegerField(default=0)
    tokens_debited = models.BigIntegerField(default=0)
    # Part of a settled own-token call above the user's balance: not charged, kept visible here.
    overrun_tokens = models.BigIntegerField(default=0)
    release_reason = models.CharField(max_length=120, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=("user", "mode", "status"), name="dcm_ai_guard_open_idx"),
                   models.Index(fields=("pool_team_id", "status"), name="dcm_ai_guard_pool_idx")]
