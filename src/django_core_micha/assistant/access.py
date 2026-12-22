from .hooks import can_access_scope

def is_creator(user, chat):
    return chat.owner_id == getattr(user, "pk", None)

def can_view_chat(user, chat):
    """Every chat is private to its owner, and the owner must still reach its scope."""
    try:
        return bool(can_access_scope(user, chat.scope) and is_creator(user, chat))
    except Exception:
        return False
