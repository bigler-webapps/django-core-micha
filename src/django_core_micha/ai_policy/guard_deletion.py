"""Keep only settled costs attributable to a surviving payer during account deletion."""
from datetime import datetime, time
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.utils import timezone

from .models_guard import AIGuardReservation


def delete_user_calls(sender, instance, using, **kwargs):
    user_model = sender._meta.concrete_model
    user_model._base_manager.using(using).select_for_update().only("pk").filter(pk=instance.pk).first()
    calls = AIGuardReservation.objects.using(using).filter(user_id=instance.pk)
    # A running settlement locks its reservation, then its team. Lock the reservations here and no team:
    # a bulk deletion would hold the first user's team while it waits for the next user's reservation.
    team_ids = set(calls.select_for_update().order_by("pk").values_list("pool_team_id", flat=True).iterator())
    if not team_ids:
        return
    if apps.is_installed("django_core_micha.billing"):
        teams = apps.get_model("dcm_billing", "BillingTeam").objects.using(using)
        surviving = list(teams.filter(pk__in=team_ids).exclude(payer_id=instance.pk).values_list("pk", flat=True))
        retained = calls.filter(mode="pool", status="settled", pool_team_id__in=surviving)
        while batch := list(retained.only("pk", "month").order_by("pk")[:250]):
            for row in batch:
                row.reference = uuid4().hex
                row.user_id = None
                row.request_fingerprint = row.purpose = row.release_reason = ""
                row.created_at = datetime.combine(row.month, time.min)
                if settings.USE_TZ:
                    row.created_at = timezone.make_aware(row.created_at)
                row.resolved_at = None
            AIGuardReservation.objects.using(using).bulk_update(
                batch, ["reference", "user", "request_fingerprint", "purpose", "release_reason",
                        "created_at", "resolved_at"]
            )
    calls.delete()


def delete_team_calls(sender, instance, using, **kwargs):
    # The optional team link has no FK. Remove calls anonymised by an earlier member deletion.
    AIGuardReservation.objects.using(using).filter(pool_team_id=instance.pk, mode="pool", user__isnull=True).delete()
