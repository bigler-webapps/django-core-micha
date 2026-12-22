"""Taking credit tokens back, so that the ledger's sum stays the spendable balance.

A token of a refunded purchase is never spendable, and neither is one a reversed debit gave back from it: the
restored credit is a new entry, linked to its sources through the debit it reverses.
"""
from django.db.models import Q
from django.utils import timezone

from .models import AISettlementReversal, CentralPurchase, TokenDebitSource, TokenEntry


def _take(row, tokens, prefix, purpose, app):
    """Remove up to ``tokens`` of one credit entry, with one ledger row."""
    removed = min(row.remaining, tokens)
    if removed <= 0:
        return
    row.remaining -= removed
    row.save(update_fields=("remaining",))
    # Each removal lowers what is left, so the remainder keeps the references of one entry apart.
    reference = f"{prefix}:{row.pk}:{row.remaining}" if row.remaining else f"{prefix}:{row.pk}"
    TokenEntry.objects.get_or_create(account_id=row.account_id, kind="expiry", reference=reference,
        defaults={"amount": -removed, "purpose": purpose, "app": app})


def remove_credits(account, credits, prefix, purpose, app):
    """Empty the given credit entries of one account."""
    for row in credits.select_for_update().filter(account=account, remaining__gt=0):
        _take(row, row.remaining, prefix, purpose, app)


def remove_refunded(account, app):
    """Take out of a user's credits the refunded tokens no debit holds; the others stay spendable."""
    tokens = refunded_tokens(account)
    debited = {}
    for source_id, amount in TokenDebitSource.objects.filter(source_id__in=list(tokens)).values_list(
            "source_id", "amount"):
        debited[source_id] = debited.get(source_id, 0) + amount
    for row in TokenEntry.objects.select_for_update().filter(account=account, pk__in=list(tokens), remaining__gt=0):
        others_left = max(0, row.amount - tokens[row.pk] - debited.get(row.pk, 0))
        _take(row, row.remaining - others_left, "refund", "refunded purchase", app)


def refunded_tokens(account):
    """``{entry pk: tokens}``: how many tokens of each credit of a user came from a refunded purchase."""
    refunds = CentralPurchase.objects.filter(user_id=account.user_id, refunded_at__isnull=False)
    purchase_ids = list(refunds.values_list("purchase_id", flat=True))
    if not purchase_ids:
        return {}
    bought = Q()
    for purchase_id in purchase_ids:
        reference = f"purchase:{purchase_id}"
        bought |= Q(reference=reference) | Q(reference__startswith=f"{reference}:")
    found = dict(TokenEntry.objects.filter(bought, account=account, kind__in=("grant", "purchase"))
                 .values_list("pk", "amount"))
    while found:  # a restored credit can be spent and restored again
        more = {pk: tokens for pk, tokens in _restored(account, found).items() if tokens > found.get(pk, 0)}
        if not more:
            break
        found.update(more)
    return found


def _restored(account, sources):
    """``{entry pk: tokens}`` that reversals of debits gave back out of the refunded tokens of ``sources``.

    ``sources`` maps a credit to its refunded tokens. A credit restored by an AI settlement reversal can hold others
    too: debits take those first, oldest debit first. The refunded tokens so stay in the remainder, where a refund
    removes them, and a debit holds only what exceeds the others, whenever the refund arrived.
    """
    debits = TokenDebitSource.objects.filter(source_id__in=list(sources)).values("debit_id")
    taken = {}  # debit pk -> (debit reference, [(source pk, tokens taken)]), oldest debit first
    for debit_id, reference, source_id, amount in TokenDebitSource.objects.filter(
            debit_id__in=debits, debit__account=account).order_by("debit_id").values_list(
            "debit_id", "debit__reference", "source_id", "amount"):
        taken.setdefault(debit_id, (reference, []))[1].append((source_id, amount))
    others = {pk: amount - sources[pk] for pk, amount in
              TokenEntry.objects.filter(pk__in=list(sources)).values_list("pk", "amount")}
    by_reference, by_debit = {}, {}
    for debit_id, (reference, parts) in taken.items():
        shares = []
        for source_id, amount in parts:
            unaffected = min(amount, others.get(source_id, amount))  # all of it for a source without refunded tokens
            if source_id in others:
                others[source_id] -= unaffected
            shares.append((source_id, amount - unaffected))
        by_debit[debit_id] = (sum(share for _, share in shares), sum(amount for _, amount in parts))
        # the references ``services.reverse_debit`` writes
        if len(parts) == 1:
            by_reference[f"reversal:{reference}"] = shares[0][1]
        else:
            by_reference.update({f"reversal-part:{reference}:{source_id}": share for source_id, share in shares})
    found = {pk: min(amount, by_reference[reference]) for pk, reference, amount in TokenEntry.objects.filter(
        account=account, kind="adjustment", reference__in=list(by_reference)).values_list("pk", "reference", "amount")}
    for pk, amount, debit_id in AISettlementReversal.objects.filter(
            settlement__debit_entry_id__in=list(by_debit), restore_entry__isnull=False).values_list(
            "restore_entry_id", "restore_entry__amount", "settlement__debit_entry_id"):
        share, total = by_debit[debit_id]
        # A rounding token beyond what the debit took follows the debit when all of it came from these sources.
        found[pk] = amount if share == total else min(amount, share)
    return {pk: tokens for pk, tokens in found.items() if tokens}


def withhold_restored(account, rows, app):
    """Take back at once what a reversal records but must not make spendable; ``rows`` are its new credits."""
    if account.team_id:
        # A pool holds the tokens of one purchase only, and nobody may spend the pool of an ended team.
        team = account.team
        refunded = team.purchase.refunded_at is not None
        if refunded or team.dissolved_at:
            for row in rows:
                _take(row, row.remaining, "refund" if refunded else "ended",
                      "refunded purchase" if refunded else "ended team", app)
    else:
        tokens = refunded_tokens(account)
        for row in rows:
            _take(row, tokens.get(row.pk, 0), "refund", "refunded purchase", app)
    now = timezone.now()
    for row in rows:  # a portion whose source already expired is recorded, never spendable
        if row.expires_at and row.expires_at <= now:
            _take(row, row.remaining, "expiry", "expired grant", app)
