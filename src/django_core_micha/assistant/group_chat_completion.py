"""Resolve completion selections for a group-bound chat."""
from django_core_micha.ai_policy.group_selection import group_entries
from .catalogue import entries
from .group_chat_selection import _usable, verify_group_selection
from django_core_micha.ai_policy.policy import policy_enabled
from .models import AssistantChat


def completion_route(chat, turn, user):
    """Revalidate the chat binding and select only the same group, route and mode."""
    if not policy_enabled():
        return None
    current = AssistantChat.objects.filter(pk=chat.pk).first()
    if current is None:
        return None
    fields = ('selected_entry_id', 'selected_policy_revision', 'selected_source_id',
              'selected_driver', 'selected_model', 'selected_provider', 'selected_family', 'selected_effort')
    if chat.scope != current.scope or any(getattr(chat, field) != getattr(current, field) for field in fields):
        return None
    if (turn is None or turn.chat_id != current.pk or turn.selection_id != current.selected_entry_id
            or turn.policy_revision != current.selected_policy_revision
            or any(getattr(turn, field) != getattr(current, 'selected_' + field)
                   for field in ('source_id', 'driver', 'model', 'provider', 'family', 'effort'))):
        return None
    try:
        bound = verify_group_selection(user, project=current.scope, entry=turn.selection_id,
            revision=turn.policy_revision, effort=current.selected_effort, chat=current)
        if any(bound[key] != value for key, value in (
                ('source_id', current.selected_source_id), ('driver', current.selected_driver),
                ('model', current.selected_model), ('provider', current.selected_provider),
                ('family', current.selected_family))):
            return None
        candidates = group_entries(user, project=current.scope, workload='completion',
                                   chat=current, rows=entries())
        candidates = [row for row in candidates if row['policy_revision'] == turn.policy_revision
                      and row['group'] == bound['group'] and row['source_id'] == bound['source_id']
                      and row['driver'] == bound['driver'] and row['masking_mode'] == bound['masking_mode']
                      and row['masking_contract'] == bound['masking_contract'] and _usable(user, row)]
        defaults = [row for row in candidates if row.get('is_default')]
        if len(defaults) == 1:
            row = defaults[0]
        elif len(candidates) == 1:
            row = candidates[0]
        else:
            return None
        efforts = row['efforts']
        return {'project': current.scope, 'entry': row['entry_id'],
                'policy_revision': row['policy_revision'],
                'effort': 'low' if 'low' in efforts else efforts[0], 'row': row}
    except (ValueError, KeyError, TypeError, AssistantChat.DoesNotExist):
        return None


def completion_prompt(chat, turn, user, row, prompt, purpose):
    """Require an app-owned release declaration for derived Context text."""
    if row.get('masking_contract') == 'modes' and row.get('masking_mode') == 'context':
        from .disclosure import ProtectedPayload
        from .hooks import _hook
        try:
            declare = _hook('PROTECTED_DERIVED_TEXT')
            payload = declare(chat, user, turn, purpose, prompt) if declare else None
            if type(payload) is not ProtectedPayload or payload.value != prompt:
                raise ValueError
            return payload
        except Exception:
            raise ValueError('protected_content_unavailable') from None
    return prompt


def recheck_completion_route(chat, turn, user, expected):
    """Require the same chat binding and completion selection at dispatch."""
    current = completion_route(chat, turn, user)
    return bool(current and all(current[key] == expected[key] for key in
                                ('project', 'entry', 'policy_revision', 'effort')))
