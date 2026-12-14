"""Context-bound selection for managed group policies.

Callers must obtain the project and chat from authenticated server-side context.
Every lookup rebuilds the eligible set; a selection identifier grants no rights.
"""
from types import SimpleNamespace

from django.conf import settings
from django.utils.crypto import salted_hmac

from .policy import current_policy, refresh_policy
from .resolver import _family_policy_rows, source_available, source_eligible, source_config


def subscription_capabilities():
    """Report local technical support independently of any user's grant."""
    from django_core_micha.assistant.masking_modes import masking_capability_report
    return {workload: masking_capability_report(workload, 'claude_cli')
            for workload in ('chat', 'completion')}


def _subscription_candidates(state, access, user, workload, evidence, rows):
    grant = access.get('claude_subscription')
    if not isinstance(grant, dict) or workload not in ('chat', 'completion'):
        return []
    grant = grant.get(workload)
    if not isinstance(grant, dict):
        return []
    report = subscription_capabilities()[workload]
    if not report['ready'] or report['mode'] != grant['mode']:
        return []
    models = grant['allowed'] if workload == 'chat' else [grant['model_id']]
    result = []
    for model in models:
        local = [row for row in rows if row.get('driver') == 'claude_cli'
                 and row.get('model') == model and row.get('source_id') == grant['source_id']]
        if len(local) != 1:
            continue
        template = local[0]
        config = source_config(grant['source_id']) or {}
        model_families = config.get('model_families', {})
        family = template.get('subscription_family')
        if family is None and isinstance(model_families, dict):
            family = model_families.get(model)
        if family is None:
            matches = {row['family'] for row in access['families']
                       if row['provider'] == 'claude' and row['model_id'] == model}
            family = next(iter(matches)) if len(matches) == 1 else None
        from .policy import PROVIDER_FAMILIES
        if not isinstance(family, str) or family not in PROVIDER_FAMILIES['claude']:
            continue
        if workload not in template.get('capabilities', [workload]):
            continue
        efforts = template.get('efforts') or ['medium']
        result.append({**template, 'provider': 'claude', 'family': family,
                       'capabilities': [workload], 'efforts': list(efforts), 'billing': 'managed',
                       'grant_revision': str(state.revision) + ':' + evidence,
                       '_subscription_mode': grant['mode'],
                       '_subscription_default': model == grant['model_id']})
    return result


def _selection_id(state, user, project, group, workload, row):
    import json
    values = [state.app_id, state.environment, str(user.pk), project, group, workload,
              state.revision, row['provider'], row['family'], row['source_id'],
              row['driver'], row['model'], row['masking_mode'], row['masking_contract'],
              row.get('grant_revision', '')]
    if row.get('_group_authority'):
        values.append(row['_group_authority'])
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
        group_only = (getattr(settings, 'DCM_AI_POLICY_GROUP_ONLY', False) is True
                      and workload in ('chat', 'completion'))
        authority = None
        if group_only:
            from .group_authority import resolve_group_authority
            authority = resolve_group_authority(app=state.app_id, user=user)
            if not authority:
                return []
        billing = resolve_effective_billing(app=state.app_id, user=user)
        if group_only:
            group, authority_evidence = authority
            if getattr(settings, 'DCM_BILLING_PLAN_FEATURES', None) and (not billing or billing.group != group):
                return []
        else:
            group = billing.group if billing else None
            authority_evidence = ''
        if group not in ('user', 'privileged', 'operator'):
            return []
        access = state.access[group]
        contract = masking_contract()
        if group_only and workload == 'completion' and contract != MODES:
            return []
        scoped = SimpleNamespace(families=access['families'], revision=state.revision)
        candidates = [row for row in _family_policy_rows(list(rows), user, scoped, workload)
                      if row['driver'] != 'claude_cli']
        subscription_preferred = False
        if group == 'operator' and not (group_only and not billing) and state.access.get('contract_version') == 2:
            grant = access.get('claude_subscription')
            grant = grant.get(workload) if isinstance(grant, dict) else None
            if isinstance(grant, dict):
                subscription_preferred = True
                from django_core_micha.assistant.subscription_route import check_subscription_evidence
                try:
                    evidence_chat = chat
                    provisional = workload == 'chat' and chat is None
                    if provisional:
                        from django_core_micha.assistant.models import AssistantChat
                        evidence_chat = AssistantChat(owner=user, scope=project)
                    evidence = check_subscription_evidence(
                        user, workload, evidence_chat if workload == 'chat' else None,
                        precreation=provisional)
                    candidates.extend(_subscription_candidates(state, access, user, workload, evidence, list(rows)))
                except Exception:
                    pass
        elif group == 'operator' and not (group_only and not billing) and workload == 'chat' and chat is not None:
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
            mapping = ({'route': 'claude_cli', 'mode': row['_subscription_mode']}
                       if '_subscription_mode' in row else access['masking'].get(row['source_id']))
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
                   '_group_authority': authority_evidence,
                   'family_label': PROVIDER_FAMILIES[row['provider']][row['family']],
                   'route_label': route_label, 'policy_revision': state.revision}
            row['entry_id'] = _selection_id(state, user, project, group, workload, row)
            row.pop('_group_authority', None)
            row['is_default'] = row.pop('_subscription_default', None)
            if row['is_default'] is None:
                row['is_default'] = not subscription_preferred and (row['source_id'], row['model']) == (
                    access['standard']['source_id'], access['standard']['model_id'])
            row.pop('_subscription_mode', None)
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
