"""Read-only reconciliation and forward correction of AI metering."""
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .metering import TOKEN_PICO, _credits, _holds, _locked
from .models import AISettlement, AISettlementReversal, TokenEntry
from .services import debit_tokens


def audit_ai_metering(owner):
    """Compare immutable settlement facts with the account's current carry."""
    with transaction.atomic():
        account = _locked(owner)
        settlements = AISettlement.objects.filter(reservation__account=account) if account else AISettlement.objects.none()
        reversals = AISettlementReversal.objects.filter(settlement__reservation__account=account) if account else AISettlementReversal.objects.none()
        totals = settlements.aggregate(charged=Sum('charged_pico'), debited=Sum('tokens_debited'))
        reversed_totals = reversals.aggregate(charged=Sum('settlement__charged_pico'), restored=Sum('tokens_restored'))
        carry = account.fractional_carry_pico if account else 0
        repair_debits = repair_restores = 0
        if account:
            repairs = account.entries.filter(reference__startswith='ai-repair:')
            repair_debits = -(repairs.filter(kind='debit').aggregate(value=Sum('amount'))['value'] or 0)
            repair_restores = repairs.filter(kind='adjustment').aggregate(value=Sum('amount'))['value'] or 0
        debited = (totals['debited'] or 0) + repair_debits
        restored = (reversed_totals['restored'] or 0) + repair_restores
        charged = totals['charged'] or 0
        reversed_charged = reversed_totals['charged'] or 0
        problems, warnings = [], []
        if not 0 <= carry < TOKEN_PICO:
            problems.append('carry_out_of_range')
        if charged - reversed_charged != (debited - restored) * TOKEN_PICO + carry:
            problems.append('ledger_mismatch')
        if account and _holds(account) + carry > _credits(account, timezone.now()) * TOKEN_PICO:
            warnings.append('holds_over_capacity')
        return dict(ok=not problems, problems=problems, warnings=warnings, carry_pico=carry,
                    tokens_debited=debited, tokens_restored=restored, charged_pico=charged,
                    reversed_charged_pico=reversed_charged)


def repair_ai_carry(owner):
    """Reconcile carry and ledger against settlement facts atomically."""
    with transaction.atomic():
        account = _locked(owner)
        audit = audit_ai_metering(owner)
        expected = (audit['charged_pico'] - audit['reversed_charged_pico']
                    - (audit['tokens_debited'] - audit['tokens_restored']) * TOKEN_PICO)
        if not account or expected == account.fractional_carry_pico:
            return {'changed': False, 'carry_pico': audit['carry_pico'], 'tokens_corrected': 0}
        count, remainder = divmod(expected, TOKEN_PICO)
        if count:
            n = 1
            while account.entries.filter(reference=f'ai-repair:{n}').exists():
                n += 1
            reference = f'ai-repair:{n}'
            if count > 0:
                debit_tokens(owner, count, purpose='ai carry repair', reference=reference, _skip_hold_check=True)
            else:
                TokenEntry.objects.create(account=account, kind='adjustment', amount=-count,
                                          remaining=-count, reference=reference, purpose='ai carry repair')
        account.fractional_carry_pico = remainder
        account.save(update_fields=('fractional_carry_pico',))
        return {'changed': True, 'carry_pico': remainder, 'tokens_corrected': count}
