"""Resolve trusted billing-rule authority without granting billing entitlements."""
import json

from django.conf import settings
from django.utils import timezone

from django_core_micha.billing.effective import _active, _callable, _validate
from django_core_micha.billing.models import BillingRuleSnapshot


def resolve_group_authority(*, app, user):
    if (not app or app != getattr(settings, 'DCM_BILLING_APP', None)
            or not getattr(user, 'is_authenticated', False)
            or not getattr(user, 'is_active', False) or user.pk is None):
        return None
    try:
        rows = list(BillingRuleSnapshot.objects.filter(app=app, scope_type='group') |
                    BillingRuleSnapshot.objects.filter(app=app, scope_type='account', scope_key=str(user.pk)))
        for row in rows:
            _validate(row.app, row.scope_type, row.scope_key, row.revision, row.revoked, row.payload)
        account = next((r for r in rows if r.scope_type == 'account'), None)
        attest = _callable('DCM_BILLING_OPERATOR_ATTESTATION')
        operator = callable(attest) and attest(app, user) is True
        now = timezone.now()
        if operator:
            group = 'operator'
        elif _active(account, now):
            group = account.payload['group']
        elif account and (account.revoked or account.payload.get('group') == 'privileged'):
            group = 'user'
        else:
            return None
        rule = next((r for r in rows if r.scope_type == 'group' and r.scope_key == group), None)
        if rule is None:
            return None
        relevant = [rule]
        if account is not None and not operator:
            relevant.append(account)
        if group == 'privileged' and not _active(rule, now):
            group = 'user'
            rule = next((r for r in rows if r.scope_type == 'group' and r.scope_key == group), None)
            relevant.append(rule)
        if not _active(rule, now):
            return None
        if operator and any(rule.payload.get(key) is None for key in ('monthly_chf', 'request_chf')):
            return None
        # Include all applicable rule records, including tombstones and fallback rules.
        evidence = sorted((r.scope_type, r.scope_key, r.revision, r.revoked, r.payload) for r in relevant)
        return group, json.dumps(evidence, sort_keys=True, separators=(',', ':'))
    except Exception:
        return None
