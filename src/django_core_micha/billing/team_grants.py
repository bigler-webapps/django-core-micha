"""Issue credits for a confirmed team term."""
from django.db import transaction
from django.utils import timezone

from .installment_schedule import boundary
from .models import TeamPackage, TeamPaidTerm, TeamTermInstallment, TokenAccount, TokenEntry
from .services import grant_tokens


def grant_due(term, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        # Access already locks the package. Use that same serialization point for
        # scheduled grants, without taking a term lock ahead of it (refunds lock
        # their payment term before the package). Reload entitlement after waiting.
        package = TeamPackage.objects.select_for_update().get(pk=term.package_id)
        term = TeamPaidTerm.objects.get(pk=term.pk, package=package)
        if now < term.starts_at:
            return []
        made = []
        for index in range(1 if term.interval == "month" else 12):
            due = boundary(term.starts_at, index)
            end = min(term.ends_at, term.ended_at) if term.ended_at else term.ends_at
            expiry = end if term.interval == "month" else min(boundary(term.starts_at, index + 1), end)
            if due >= end or due > now:
                break
            if TeamTermInstallment.objects.filter(term=term, index=index).exists():
                continue
            grant = None
            status = "missed" if expiry <= now else "granted"
            if status == "granted":
                grant = grant_tokens(package, term.monthly_allowance, expires_at=expiry,
                    reference=f"team-term:{term.pk}:{index}", purpose=f"plan:{package.plan_key}")
            made.append(TeamTermInstallment.objects.create(term=term, index=index, due_at=due,
                expires_at=expiry, amount=term.monthly_allowance, status=status, grant=grant))
        return made


def end_team_entitlement(package, at):
    """End this package's paid terms and expire their remaining grants."""
    with transaction.atomic():
        terms = list(TeamPaidTerm.objects.select_for_update().filter(package=package))
        list(TokenAccount.objects.select_for_update().filter(team_package=package))
        for term in terms:
            if term.ended_at is None or at < term.ended_at:
                term.ended_at = at
                term.save(update_fields=("ended_at",))
            entries = TokenEntry.objects.select_for_update().filter(
                pk__in=term.installments.exclude(grant__isnull=True).values("grant_id"),
                remaining__gt=0, expires_at__gt=at)
            for entry in entries:
                left = entry.remaining
                entry.remaining, entry.expires_at = 0, at
                entry.save(update_fields=("remaining", "expires_at"))
                TokenEntry.objects.get_or_create(account=entry.account, kind="expiry",
                    reference=f"expiry:{entry.pk}",
                    defaults={"amount": -left, "purpose": "ended grant"})
