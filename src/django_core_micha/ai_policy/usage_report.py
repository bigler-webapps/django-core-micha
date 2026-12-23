"""The AI costs of the app, reported to BCO (``PUT /api/app-config/ai-usage/``).

A state, not a queue: every report carries the full sums of the current and the previous month per paying
account, so the next report makes good a failed or lost one. It holds month, account numbers and amounts only.
"""

import logging
from collections import defaultdict
from datetime import timedelta

from django.conf import settings

from . import cap_ledger, guard_pricing
from .ai_guard import _billing_installed
from .app_config import bco_configured
from .models import AIGuardReservation
from .transport import EnrollmentTransport

log = logging.getLogger(__name__)

MAX_ACCOUNTS = 5000  # per report; BCO keeps the amounts of accounts a report does not list


def report_usage(*, transport=None):
    """Send both months; never raise: a failed month is logged and waits for the next report."""
    if not bco_configured():
        return
    current = cap_ledger.month_start()
    for month in ((current - timedelta(days=1)).replace(day=1), current):
        label = month.strftime("%Y-%m")
        try:
            accounts = _accounts(month)
            if accounts:
                transport = transport or EnrollmentTransport()
                for start in range(0, len(accounts), MAX_ACCOUNTS):
                    transport.put_ai_usage(label, accounts[start:start + MAX_ACCOUNTS])
        except Exception as error:
            # Never the message or a traceback: they can carry the URL, account numbers or amounts.
            log.warning("AI usage report for %s failed (status=%s, code=%s)", label,
                        getattr(error, "status", None), getattr(error, "code", None) or type(error).__name__)


def _accounts(month):
    """``[{account_ref, cost_usd, free_usd}]`` of the month's settled calls, at the price pinned on each call."""
    rows = AIGuardReservation.objects.filter(
        app=getattr(settings, "DCM_AI_POLICY_APP_ID", ""), month=month, status="settled",
    ).values_list("user_id", "mode", "pool_team_id", "price", "usage")
    costs, free, pools = defaultdict(int), defaultdict(int), defaultdict(int)
    for user_id, mode, team_id, price, usage in rows.iterator():
        micros = guard_pricing.cost(price, **usage)[0]
        if mode == "pool":
            pools[team_id] += micros
            continue
        costs[user_id] += micros
        if mode == "free":
            free[user_id] += micros
    # A team whose row is gone has no payer: its calls are left out, never counted for the member.
    for team_id, payer_id in _payers(pools):
        costs[payer_id] += pools[team_id]
    return [{"account_ref": str(pk), "cost_usd": _usd(costs[pk]), "free_usd": _usd(free.get(pk, 0))}
            for pk in sorted(costs, key=str)]


def _payers(team_ids):
    """``(team_id, payer_id)`` of the teams that still exist."""
    if not team_ids or not _billing_installed():
        return []
    from django_core_micha.billing.models import BillingTeam
    return BillingTeam.objects.filter(pk__in=list(team_ids)).values_list("pk", "payer_id")


def _usd(micros):
    """USD micros as a plain decimal string."""
    return f"{micros // cap_ledger.MICROS}.{micros % cap_ledger.MICROS:06d}"
