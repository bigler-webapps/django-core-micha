"""Reverse only the credits belonging to a confirmed recurring team term."""
from django.db.models import Q

from .models import TeamPaidTerm, TeamPackage, TokenAccount, TokenEntry


def locked_payment_term(payment):
    return TeamPaidTerm.objects.select_for_update().filter(
        settlement_reference=payment.stripe_payment_intent_id,
        starts_at=payment.term_start, ends_at=payment.term_end,
        package__stripe_ref=payment.contract.stripe_object_id,
        checkout_attempt__user_id=payment.contract.user_id,
    ).first()


def reverse_team_term(term, payment, occurred):
    package = TeamPackage.objects.select_for_update().get(pk=term.package_id)
    account_ids = list(TokenAccount.objects.select_for_update().filter(
        team_package=package).values_list("pk", flat=True))
    entries = TokenEntry.objects.select_for_update().filter(
        pk__in=term.installments.exclude(grant__isnull=True).values("grant_id"),
        account_id__in=account_ids, kind="grant", remaining__gt=0)
    for entry in entries:
        left = int(entry.remaining)
        entry.remaining = 0
        entry.save(update_fields=("remaining",))
        TokenEntry.objects.get_or_create(account=entry.account, kind="expiry",
            reference=f"refund:{payment.pk}:{entry.pk}",
            defaults={"amount": -left, "purpose": "refund", "app": payment.contract.app})
    if term.ended_at is None or occurred < term.ended_at:
        term.ended_at = occurred
        term.save(update_fields=("ended_at",))
    later = TeamPaidTerm.objects.filter(package=package, starts_at__gte=term.ends_at).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=occurred)).exists()
    if not later and package.term_start == term.starts_at and package.ends_at > occurred:
        package.ends_at = occurred
        package.save(update_fields=("ends_at",))
    return later
