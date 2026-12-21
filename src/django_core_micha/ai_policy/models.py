from django.db import models

from .models_guard import AIConfigState, AIGuardReservation, AIUsageCapLedger, UserBillingGroup  # noqa: F401


class AIModelPolicy(models.Model):
    """The last centrally applied policy for this deployment database."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    app_id = models.CharField(max_length=128)
    environment = models.CharField(max_length=128)
    revision = models.PositiveBigIntegerField()
    allowed = models.JSONField(default=dict)
    standard_source_id = models.CharField(max_length=192)
    standard_model_id = models.CharField(max_length=192)
    # Stable public choices are persisted separately from their private routes.
    families = models.JSONField(default=list, blank=True)
    operator_route = models.JSONField(null=True, default=None, blank=True)
    access = models.JSONField(null=True, default=None, blank=True)
    acknowledgement_binding = models.JSONField(null=True, default=None, blank=True)
    default_provider = models.CharField(max_length=16, blank=True, default="")
    default_family = models.CharField(max_length=16, blank=True, default="")
    applied_at = models.DateTimeField(auto_now=True)
    last_refresh_at = models.DateTimeField(null=True, blank=True)


PolicyState = AIModelPolicy


class AIMaskingPolicy(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    app_id = models.CharField(max_length=128)
    environment = models.CharField(max_length=128)
    revision = models.PositiveBigIntegerField()
    profiles = models.JSONField(default=dict)
