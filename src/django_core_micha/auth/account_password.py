"""What the core means by "this account has a password"."""


def has_password(user) -> bool:
    """True when the person can sign in with a password.

    An account opened with a provider has an unusable password; an invited
    account that has not accepted yet has an empty one, which Django counts as
    usable although nobody knows it.
    """
    return bool(user.password) and user.has_usable_password()
