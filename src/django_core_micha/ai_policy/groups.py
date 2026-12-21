"""Billing groups: a superuser is ``operator``, anyone else is ``user`` unless assigned ``privileged``."""

from django.contrib.auth import get_user_model

from .models import UserBillingGroup

ASSIGNABLE = ("user", "privileged")


class GroupError(ValueError):
    """A refused assignment; ``code`` is stable."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def group_for(user):
    if getattr(user, "is_superuser", False) and getattr(user, "is_active", False):
        return "operator"
    if getattr(user, "pk", None) is None:
        return "user"
    assigned = UserBillingGroup.objects.filter(user_id=user.pk).values_list("group", flat=True).first()
    return assigned if assigned in ASSIGNABLE else "user"


def all_groups():
    """``{user_id: group}`` for every user."""
    assigned = dict(UserBillingGroup.objects.values_list("user_id", "group"))
    return {pk: "operator" if is_superuser and is_active else assigned.get(pk, "user")
            for pk, is_superuser, is_active in get_user_model().objects.values_list(
                "pk", "is_superuser", "is_active")}


def set_group(user, group):
    if group not in ASSIGNABLE:
        raise GroupError("invalid_group")
    if user.is_superuser:
        raise GroupError("superuser_is_operator")
    UserBillingGroup.objects.update_or_create(user=user, defaults={"group": group})
    return group
