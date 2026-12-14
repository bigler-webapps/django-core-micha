"""Context-bound selection for managed group policies.

Callers must obtain the project and chat from authenticated server-side context.
Every lookup rebuilds the eligible set; a selection identifier grants no rights.
"""
from types import SimpleNamespace

from django.conf import settings
from django.utils.crypto import salted_hmac

from .policy import current_policy, refresh_policy
from .resolver import _family_policy_rows, source_available, source_eligible


def _selection_id(state, user, project, group, workload, row):
    import json
    values = [state.app_id, state.environment, str(user.pk), project, group, workload,
              state.revision, row['provider'], row['family'], row['source_id'],
              row['driver'], row['model'], row['masking_mode'], row['masking_contract'],
              row.get('grant_revision', '')]
    return salted_hmac('dcm.ai-policy.group-selection.v1',
                       json.dumps(values, separators=(',', ':'), ensure_ascii=True),
                       algorithm='sha256').hexdigest()


def group_entries(user, *, project, workload='chat', chat=None, rows=(), refresh=True):
    """Issue eligible private rows for a validated project and current actor.

    The row's opaque entry_id is public; source IDs, credentials and grant revisions
    remain private. A missing context, capability or billing attestation denies access.
    """
    from django_core_micha.assistant.hooks import can_access_scope
    from django_core_micha.assistant.masking_modes import masking_capability_report
    from django_core_micha.assistant.masking_contract import MODES, masking_contract
    from django_core_micha.billing.effective import resolve_effective_billing

    if (user is None or not getattr(user, 'is_authenticated', False) or user.pk is None
            or not isinstance(project, str)):
        return []
    try:
        if not can_access_scope(user, project):
            return []
        if chat is not None and (chat.scope != project or chat.owner_id != user.pk):
            return []
        if refresh:
            refresh_policy()
        state = current_policy()
        if not state or not state.access or state.app_id != getattr(settings, 'DCM_BILLING_APP', None):
            return []
        billing = resolve_effective_billing(app=state.app_id, user=user)
        group = billing.group if billing else None
        if group not in ('user', 'privileged', 'operator'):
            return []
        access = state.access[group]
        contract = masking_contract()
        scoped = SimpleNamespace(families=access['families'], revision=state.revision)
        candidates = [row for row in _family_policy_rows(list(rows), user, scoped, workload)
                      if row['driver'] != 'claude_cli']
        if group == 'operator' and workload == 'chat' and chat is not None:
            from django_core_micha.assistant.operator_route import operator_resolution
            from django_core_micha.assistant.subscription_route import check_subscription_evidence
            try:
                resolved, grant = operator_resolution(chat, user)
                if resolved and resolved.driver == 'claude_cli':
                    evidence = check_subscription_evidence(user, workload, chat)
                    candidates.append({**resolved.row, 'grant_revision': grant.revision + ':' + evidence})
            except Exception:
                pass  # A failed subscription grant does not authorize that route.
        result = []
        for row in candidates:
            route = row['driver']
            if route == 'claude_cli' and not row.get('grant_revision'):
                continue
            if route != 'claude_cli' and row['model'] not in access['allowed'].get(row['source_id'], ()):
                continue
            mapping = access['masking'].get(row['source_id'])
            if not mapping or mapping['route'] not in (route, 'claude_subscription' if route == 'claude_cli' else route):
                continue
            if contract == MODES:
                report = masking_capability_report('completion' if workload == 'extraction' else workload, route)
                if not report['ready'] or report['mode'] != mapping['mode']:
                    continue
            elif route == 'claude_cli' or mapping['mode'] != 'standard':
                continue
            if not source_eligible(user, row) or not source_available(row):
                continue
            from .policy import PROVIDER_FAMILIES
            route_label = {'claude_cli': 'Claude-Abo', 'anthropic_api': 'Anthropic API',
                           'openai_api': 'OpenAI API'}.get(route)
            if not route_label:
                continue
            row = {**row, 'masking_mode': mapping['mode'], 'masking_contract': contract, 'group': group,
                   'family_label': PROVIDER_FAMILIES[row['provider']][row['family']],
                   'route_label': route_label, 'policy_revision': state.revision}
            row['entry_id'] = _selection_id(state, user, project, group, workload, row)
            row['is_default'] = (row['source_id'], row['model']) == (
                access['standard']['source_id'], access['standard']['model_id'])
            result.append(row)
        # Never issue an ID for a policy superseded during the lookup.
        latest = current_policy()
        if not latest or latest.pk != state.pk or latest.revision != state.revision:
            return []
        return result
    except Exception:
        return []


def resolve_group_selection(user, *, project, entry, revision, effort=None,
                            workload='chat', chat=None, rows=(), refresh=True):
    """Revalidate an opaque ID and return its private eligible row."""
    if not isinstance(entry, str) or type(revision) is not int:
        raise ValueError('invalid_selection')
    matches = [row for row in group_entries(user, project=project, workload=workload,
               chat=chat, rows=rows, refresh=refresh)
               if row['entry_id'] == entry and row['policy_revision'] == revision]
    if len(matches) != 1 or (effort is not None and effort not in matches[0]['efforts']):
        raise ValueError('invalid_selection')
    return matches[0]
