"""What the core keeps about actions that came from a device (DCM-PWA-1, F09).

`DeviceAction` holds person, id, what was changed, time and answer; never content.
`TargetChange` holds what was changed and when; it holds no person. Both are
deleted after `RETENTION_DAYS` by `cleanup_device_actions`.
"""

from django.conf import settings
from django.db import models

RETENTION_DAYS = 30
TARGET_MAX_LENGTH = 200


class DeviceAction(models.Model):
    class Answer(models.TextChoices):
        APPLIED = "applied"
        OVERTAKEN = "overtaken"
        REFUSED = "refused"
        GONE = "gone"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    action_id = models.UUIDField()
    target = models.CharField(max_length=TARGET_MAX_LENGTH)
    happened_at = models.DateTimeField()
    answer = models.CharField(max_length=16, choices=Answer.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "action_id"], name="dcm_offline_action_user_id_uniq"),
        ]
        indexes = [
            models.Index(fields=["created_at"], name="dcm_offline_action_created_ix"),
        ]


class TargetChange(models.Model):
    target = models.CharField(max_length=TARGET_MAX_LENGTH, unique=True)
    changed_at = models.DateTimeField()

    class Meta:
        indexes = [
            models.Index(fields=["changed_at"], name="dcm_offline_target_changed_ix"),
        ]
